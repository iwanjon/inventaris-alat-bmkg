import axios from "axios";

/**
 * Instance Axios yang sudah dikonfigurasi untuk seluruh API call.
 *
 * Interceptor request: otomatis menyisipkan header Authorization.
 *
 * Interceptor response: jika 401, coba refresh token dulu,
 * lalu retry request yang gagal. Jika refresh gagal → redirect login.
 */
const BASE_URL = import.meta.env.VITE_API_BASE_URL || "/api/v1";

const api = axios.create({
  baseURL: BASE_URL,
  headers: { "Content-Type": "application/json" },
});

/** Hapus token dan data pengguna dari sesi browser. */
export function clearSession() {
  sessionStorage.removeItem("access_token");
  sessionStorage.removeItem("refresh_token");
  sessionStorage.removeItem("user");
}

// Mengikuti VITE_APP_BASE_PATH, mis. "/inventaris-app/login"
const LOGIN_PATH = `${import.meta.env.BASE_URL}login`;

function redirectToLogin() {
  if (window.location.pathname !== LOGIN_PATH) {
    window.location.href = LOGIN_PATH;
  }
}

async function requestNewTokens() {
  const res = await axios.post(`${BASE_URL}/auth/refresh`, {
    refresh_token: sessionStorage.getItem("refresh_token"),
  });
  const { access_token, refresh_token, user } = res.data;
  sessionStorage.setItem("access_token", access_token);
  sessionStorage.setItem("refresh_token", refresh_token);
  sessionStorage.setItem("user", JSON.stringify(user));
  return res.data;
}

let refreshInProgress = null;

/**
 * Perbarui token. Setiap refresh token hanya bisa dipakai sekali, jadi semua
 * pemanggil yang bersamaan (timer dan request yang gagal) berbagi satu permintaan.
 * @returns {Promise<{access_token: string, refresh_token: string, user: object}>}
 */
export function refreshSession() {
  if (!refreshInProgress) {
    refreshInProgress = requestNewTokens().finally(() => {
      refreshInProgress = null;
    });
  }
  return refreshInProgress;
}

// ----- Request Interceptor -----
api.interceptors.request.use(
  (config) => {
    const token = sessionStorage.getItem("access_token");
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => Promise.reject(error)
);

// ----- Response Interceptor -----
api.interceptors.response.use(
  (res) => res,
  async (error) => {
    const originalRequest = error.config;

    // Error validasi (422) berupa daftar objek; jadikan teks agar aman ditampilkan
    const detail = error.response?.data?.detail;
    if (Array.isArray(detail)) {
      error.response.data.detail = detail.map((entry) => entry.msg).join("; ");
    }

    if (error.response?.status === 401 && !originalRequest._retry) {
      // Jangan refresh untuk endpoint auth sendiri (login, refresh)
      if (originalRequest.url?.includes("/auth/refresh") ||
          originalRequest.url?.includes("/auth/login")) {
        return Promise.reject(error);
      }

      originalRequest._retry = true;

      if (!sessionStorage.getItem("refresh_token")) {
        clearSession();
        redirectToLogin();
        return Promise.reject(error);
      }

      let tokens;
      try {
        tokens = await refreshSession();
      } catch (refreshError) {
        clearSession();
        redirectToLogin();
        return Promise.reject(refreshError);
      }

      originalRequest.headers.Authorization = `Bearer ${tokens.access_token}`;
      return api(originalRequest);
    }

    return Promise.reject(error);
  }
);

export default api;
