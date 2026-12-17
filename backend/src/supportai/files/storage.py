"""File storage and upload validation.

Files are stored under random keys outside any web root; the original filename is kept only
for display. Uploads are accepted only when the extension and the file's actual content
(magic bytes / structure) agree on an allow-listed type.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import re
import secrets
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path

from supportai.core.config import Settings
from supportai.core.errors import AppError


@dataclass(frozen=True, slots=True)
class FileType:
    content_type: str
    extensions: tuple[str, ...]
    inline: bool = False  # images may be shown inline in the app


ALLOWED_TYPES: dict[str, FileType] = {
    "png": FileType("image/png", ("png",), inline=True),
    "jpeg": FileType("image/jpeg", ("jpg", "jpeg"), inline=True),
    "gif": FileType("image/gif", ("gif",), inline=True),
    "webp": FileType("image/webp", ("webp",), inline=True),
    "pdf": FileType("application/pdf", ("pdf",)),
    "txt": FileType("text/plain", ("txt", "log")),
    "csv": FileType("text/csv", ("csv",)),
    "docx": FileType(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ("docx",)
    ),
    "xlsx": FileType(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ("xlsx",)
    ),
}


def _ooxml_kind(data: bytes) -> str | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
    except zipfile.BadZipFile:
        return None
    if "[Content_Types].xml" not in names:
        return None
    if any(n.startswith("word/") for n in names):
        return "docx"
    if any(n.startswith("xl/") for n in names):
        return "xlsx"
    return None


def _is_text(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def sniff(data: bytes) -> str | None:
    """Detect the type from content alone. Returns a key of ALLOWED_TYPES or None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        return _ooxml_kind(data)
    if _is_text(data):
        return "text"
    return None


def safe_filename(name: str | None) -> str:
    """A display-safe filename: no paths, control characters or leading dots."""
    name = unicodedata.normalize("NFKC", name or "")
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[\x00-\x1f\x7f\"<>|:*?]", "", name).strip().lstrip(".")
    return name[:200] or "file"


def validate_upload(filename: str | None, data: bytes, settings: Settings) -> tuple[str, FileType]:
    """Return (safe filename, file type) or raise 413/415."""
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise AppError(413, "file.too_large", f"Files can be at most {settings.max_upload_mb} MB.")
    if not data:
        raise AppError(422, "file.empty", "The file is empty.")
    name = safe_filename(filename)
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    detected = sniff(data)
    if detected == "text":
        detected = "csv" if extension == "csv" else "txt"
    file_type = ALLOWED_TYPES.get(detected or "")
    if file_type is None or extension not in file_type.extensions:
        raise AppError(
            415,
            "file.unsupported_type",
            "Unsupported file type. Allowed: images (PNG, JPG, GIF, WebP), PDF, TXT, CSV, "
            "DOCX and XLSX, with a matching file extension.",
        )
    return name, file_type


class LocalStorage:
    """Stores files on local disk under random keys."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,100}", key):
            raise ValueError("invalid storage key")
        return self.root / key[:2] / key

    @staticmethod
    def new_key() -> str:
        return secrets.token_urlsafe(32)

    async def save(self, key: str, data: bytes) -> None:
        path = self._path(key)

        def write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        await asyncio.to_thread(write)

    def path_for(self, key: str) -> Path:
        return self._path(key)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, True)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
