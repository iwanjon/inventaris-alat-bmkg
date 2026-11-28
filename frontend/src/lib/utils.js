import { clsx } from "clsx";
import { twMerge } from "tailwind-merge";

/**
 * Menggabungkan class Tailwind dengan aman.
 * Menghilangkan konflik dan duplikasi class Tailwind.
 * @param  {...string} inputs - Class-class yang mau digabung
 * @returns {string} Class hasil merge
 */
export function cn(...inputs) {
  return twMerge(clsx(inputs));
}

/**
 * Pesan kesalahan dari server (field `detail`), atau `fallback` jika tidak ada.
 * @param {object} err - Error dari axios
 * @param {string} fallback - Pesan bila server tidak menjelaskan
 * @returns {string}
 */
export function getErrorMessage(err, fallback) {
  const data = err?.response?.data;
  const detail = data?.detail;
  if (typeof detail === "string" && detail) return detail;
  return detail?.message || data?.message || fallback;
}
