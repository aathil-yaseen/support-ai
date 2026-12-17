"""Attachment upload and authorized download."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Request, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import or_, select

from supportai.auth.deps import AppSettings, DbSession, Limiter, StaffPrincipal, require
from supportai.core.errors import AppError, not_found
from supportai.core.permissions import Permission
from supportai.files.models import Attachment
from supportai.files.storage import LocalStorage, sha256_hex, validate_upload
from supportai.tickets.models import ActorType
from supportai.tickets.schemas import AttachmentOut

router = APIRouter(prefix="/files", tags=["Files"])


def _storage(request: Request) -> LocalStorage:
    return request.app.state.storage


@router.post("", status_code=status.HTTP_201_CREATED, summary="Upload an attachment")
async def upload(
    request: Request,
    file: Annotated[UploadFile, File(description="Max 15 MB. Images, PDF, TXT, CSV, DOCX, XLSX.")],
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    principal: StaffPrincipal = require(Permission.TICKETS_WRITE),
) -> AttachmentOut:
    """Store a file and return its id, to send with a ticket message within 24 hours."""
    await limiter.hit("upload_user", str(principal.user_id), limit=30, window_seconds=60)
    max_bytes = settings.max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    filename, file_type = validate_upload(file.filename, data, settings)

    storage = _storage(request)
    key = storage.new_key()
    await storage.save(key, data)
    attachment = Attachment(
        org_id=principal.org_id,
        filename=filename,
        content_type=file_type.content_type,
        size_bytes=len(data),
        sha256=sha256_hex(data),
        storage_key=key,
        uploaded_by_type=ActorType.AGENT,
        uploaded_by_id=principal.membership_id,
    )
    db.add(attachment)
    try:
        await db.commit()
    except Exception:
        await storage.delete(key)
        raise
    return AttachmentOut.model_validate(attachment)


@router.get(
    "/{attachment_id}",
    summary="Download an attachment",
    response_class=FileResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def download(
    request: Request,
    attachment_id: uuid.UUID,
    db: DbSession,
    principal: StaffPrincipal = require(Permission.TICKETS_READ),
) -> FileResponse:
    # Staff may read files sent on any ticket of the org, and their own unsent uploads.
    attachment = await db.scalar(
        select(Attachment).where(
            Attachment.id == attachment_id,
            Attachment.org_id == principal.org_id,
            or_(
                Attachment.message_id.is_not(None),
                Attachment.uploaded_by_id == principal.membership_id,
            ),
        )
    )
    if attachment is None:
        raise not_found("File")
    path = _storage(request).path_for(attachment.storage_key)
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
