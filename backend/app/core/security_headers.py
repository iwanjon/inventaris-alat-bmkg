"""Header keamanan untuk setiap respons API dan file unggahan.

Header untuk halaman frontend diatur di web server (lihat deploy/nginx.conf.example).
"""
from starlette.datastructures import MutableHeaders

_ALWAYS = {
    "X-Content-Type-Options": "nosniff",       # browser tidak menebak jenis file
    "X-Frame-Options": "DENY",                 # tidak bisa ditempel di situs lain
    "Referrer-Policy": "strict-origin-when-cross-origin",
}
# Respons API berisi data, tidak perlu memuat apa pun. Halaman /docs tidak termasuk.
_API_POLICY = "default-src 'none'; frame-ancestors 'none'"


def security_headers(path: str, scheme: str) -> dict[str, str]:
    headers = dict(_ALWAYS)
    if path.startswith("/api/") or path == "/health":
        headers["Content-Security-Policy"] = _API_POLICY
    if scheme == "https":
        headers["Strict-Transport-Security"] = "max-age=31536000"
    return headers


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in security_headers(scope["path"], scope.get("scheme", "http")).items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)
