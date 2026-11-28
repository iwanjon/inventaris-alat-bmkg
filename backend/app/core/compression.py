"""Kompresi gzip untuk respons API. File unggahan (foto, PDF) sudah terkompresi."""
from starlette.middleware.gzip import GZipMiddleware

MINIMUM_SIZE = 1024
# 5: hampir sekecil tingkat 9 tetapi jauh lebih hemat CPU
LEVEL = 5


class ApiCompressionMiddleware:
    def __init__(self, app):
        self.app = app
        self.compressed = GZipMiddleware(app, minimum_size=MINIMUM_SIZE, compresslevel=LEVEL)

    async def __call__(self, scope, receive, send):
        is_api = scope["type"] == "http" and scope["path"].startswith("/api/")
        await (self.compressed if is_api else self.app)(scope, receive, send)
