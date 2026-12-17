"""Store uploads and serve downloads, shared by the staff app and the customer portal."""

from __future__ import annotations

import uuid

from fastapi import Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.core.config import Settings
from supportai.core.errors import AppError
from supportai.files.models import Attachment
from supportai.files.storage import LocalStorage, sha256_hex, validate_upload
from supportai.tickets.models import ActorType


def storage(request: Request) -> LocalStorage:
    return request.app.state.storage


async def store_upload(
    request: Request,
    db: AsyncSession,
    settings: Settings,
    file: UploadFile,
    *,
    org_id: uuid.UUID,
    uploaded_by_type: ActorType,
    uploaded_by_id: uuid.UUID,
) -> Attachment:
    max_bytes = settings.max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    filename, file_type = validate_upload(file.filename, data, settings)
    store = storage(request)
    key = store.new_key()
    await store.save(key, data)
    attachment = Attachment(
        org_id=org_id,
        filename=filename,
        content_type=file_type.content_type,
        size_bytes=len(data),
        sha256=sha256_hex(data),
        storage_key=key,
        uploaded_by_type=uploaded_by_type,
        uploaded_by_id=uploaded_by_id,
    )
    db.add(attachment)
    try:
        await db.commit()
    except Exception:
        await store.delete(key)
        raise
    return attachment


def file_response(request: Request, attachment: Attachment) -> FileResponse:
    path = storage(request).path_for(attachment.storage_key)
    if not path.is_file():
        raise AppError(410, "file.missing", "This file is no longer available.")
    return FileResponse(
        path,
        media_type=attachment.content_type,
        filename=attachment.filename,
        content_disposition_type="attachment",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, no-store",
        },
    )
