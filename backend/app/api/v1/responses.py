"""Helper pembentuk respons yang dipakai bersama oleh seluruh endpoint."""
from typing import Any

from fastapi.responses import Response


def success(message: str, data: Any) -> dict:
    """Bungkus data dalam format respons sukses standar."""
    return {"status": "success", "message": message, "data": data}


def paginated(message: str, data: list, *, page: int, size: int, total: int) -> dict:
    """Respons sukses untuk daftar berhalaman, lengkap dengan `meta`.

    `total_pages` minimal 1, termasuk saat data kosong.
    """
    total_pages = max(1, (total + size - 1) // size)
    return {
        **success(message, data),
        "meta": {"page": page, "size": size, "total": total, "total_pages": total_pages},
    }


def pdf_attachment(content: bytes, filename: str) -> Response:
    """Respons unduhan file PDF."""
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
