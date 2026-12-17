"""Attachment upload and authorized download (staff)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Request, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import or_, select

from supportai.auth.deps import AppSettings, DbSession, Limiter, StaffPrincipal, require
from supportai.core.errors import not_found
from supportai.core.permissions import Permission
from supportai.files.models import Attachment
from supportai.files.service import file_response, store_upload
from supportai.tickets.models import ActorType
from supportai.tickets.schemas import AttachmentOut

router = APIRouter(prefix="/files", tags=["Files"])
UPLOAD_DESCRIPTION = "Max 15 MB. Images, PDF, TXT, CSV, DOCX, XLSX."


@router.post("", status_code=status.HTTP_201_CREATED, summary="Upload an attachment")
async def upload(
    request: Request,
    file: Annotated[UploadFile, File(description=UPLOAD_DESCRIPTION)],
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    principal: StaffPrincipal = require(Permission.TICKETS_WRITE),
) -> AttachmentOut:
    """Store a file and return its id, to send with a ticket message."""
    await limiter.hit("upload_user", str(principal.user_id), limit=30, window_seconds=60)
    attachment = await store_upload(
        request,
        db,
        settings,
        file,
        org_id=principal.org_id,
        uploaded_by_type=ActorType.AGENT,
        uploaded_by_id=principal.membership_id,
    )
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
                (Attachment.uploaded_by_type == ActorType.AGENT)
                & (Attachment.uploaded_by_id == principal.membership_id),
            ),
        )
    )
    if attachment is None:
        raise not_found("File")
    return file_response(request, attachment)
