"""Customer portal API: /portal/{org_slug}/...

Customers see only their own tickets and only public messages; internal notes, assignees,
tags and SLA data never leave the staff API.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    File,
    Path,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy import and_, or_, select, tuple_

from supportai.auth.deps import AppSettings, DbSession, Limiter, Meta, require_csrf_header
from supportai.auth.service import forgot_password
from supportai.core.config import Settings
from supportai.core.errors import not_found
from supportai.core.schemas import Page, decode_cursor, encode_cursor
from supportai.files.models import Attachment
from supportai.files.router import UPLOAD_DESCRIPTION
from supportai.files.service import file_response, store_upload
from supportai.knowledge import suggestions as knowledge_suggestions
from supportai.knowledge.schemas import SuggestionOut, SuggestRequest
from supportai.portal import auth
from supportai.portal.deps import CurrentCustomer, CurrentPortal, CustomerPrincipal
from supportai.portal.schemas import (
    PortalCustomer,
    PortalForgotRequest,
    PortalInfo,
    PortalLoginRequest,
    PortalRegisterRequest,
    PortalSession,
    PortalVerifyRequest,
)
from supportai.realtime.hub import Subscriber
from supportai.realtime.router import RealtimeTicket, get_realtime
from supportai.tickets import service as tickets
from supportai.tickets.effects import Fx
from supportai.tickets.models import (
    ActorType,
    Ticket,
    TicketChannel,
    TicketMessage,
    TicketStatus,
    Visibility,
)
from supportai.tickets.schemas import (
    AttachmentOut,
    CsatOut,
    CsatRequest,
    MessageOut,
    PortalCreateTicketRequest,
    PortalReplyRequest,
    PortalTicketOut,
)

router = APIRouter(prefix="/portal/{org_slug}", tags=["Customer portal"])

PORTAL_COOKIE = "supportai_portal"
PORTAL_COOKIE_PATH = "/api/v1/portal"
TicketNumber = Annotated[int, Path(ge=1, le=2_000_000_000)]


def _set_cookie(response: Response, settings: Settings, issued: auth.IssuedPortalSession) -> None:
    response.set_cookie(
        PORTAL_COOKIE,
        issued.refresh_token,
        max_age=settings.refresh_token_ttl_days * 86400,
        path=PORTAL_COOKIE_PATH,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="strict",
    )


# ---------------------------------------------------------------- account


@router.get("", summary="Public information about a support portal")
async def portal_info(org: CurrentPortal, settings: AppSettings) -> PortalInfo:
    return PortalInfo(name=org.name, slug=org.slug, chat_enabled=settings.ai_configured)


@router.post(
    "/auth/register",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Create a customer account (a confirmation email follows)",
)
async def register(
    body: PortalRegisterRequest,
    org: CurrentPortal,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    meta: Meta,
) -> None:
    await auth.register(
        db,
        settings,
        limiter,
        org,
        name=body.name,
        email=body.email,
        password=body.password,
        meta=meta,
    )


@router.post("/auth/verify", summary="Confirm the email address and sign in")
async def verify(
    body: PortalVerifyRequest,
    response: Response,
    org: CurrentPortal,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    meta: Meta,
) -> PortalSession:
    await limiter.hit("portal_verify_ip", meta.ip or "unknown", limit=20, window_seconds=3600)
    issued = await auth.verify(db, settings, org, raw_token=body.token, meta=meta)
    _set_cookie(response, settings, issued)
    return issued.response


@router.post("/auth/login", summary="Sign in to the portal")
async def login(
    body: PortalLoginRequest,
    response: Response,
    org: CurrentPortal,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    meta: Meta,
) -> PortalSession:
    issued = await auth.login(
        db, settings, limiter, org, email=body.email, password=body.password, meta=meta
    )
    _set_cookie(response, settings, issued)
    return issued.response


@router.post(
    "/auth/refresh",
    summary="Renew the portal session (cookie)",
    dependencies=[Depends(require_csrf_header)],
)
async def refresh(
    response: Response,
    org: CurrentPortal,
    db: DbSession,
    settings: AppSettings,
    meta: Meta,
    supportai_portal: Annotated[str | None, Cookie()] = None,
) -> PortalSession:
    issued = await auth.refresh(db, settings, org, raw_token=supportai_portal, meta=meta)
    _set_cookie(response, settings, issued)
    return issued.response


@router.post(
    "/auth/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Sign out of the portal",
    dependencies=[Depends(require_csrf_header)],
)
async def logout(
    response: Response,
    org: CurrentPortal,
    db: DbSession,
    supportai_portal: Annotated[str | None, Cookie()] = None,
) -> None:
    await auth.logout(db, raw_token=supportai_portal)
    response.delete_cookie(PORTAL_COOKIE, path=PORTAL_COOKIE_PATH, httponly=True, samesite="strict")


@router.post(
    "/auth/password/forgot",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Email a password reset link that returns to this portal",
)
async def forgot(
    body: PortalForgotRequest,
    org: CurrentPortal,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    meta: Meta,
) -> None:
    await forgot_password(
        db,
        settings,
        limiter,
        email=body.email,
        meta=meta,
        reset_path=f"/portal/{org.slug}/reset-password",
    )


@router.get("/me", summary="The signed-in customer")
async def me(principal: CurrentCustomer) -> PortalCustomer:
    return PortalCustomer.model_validate(principal.customer)


@router.post("/realtime/ticket", summary="Get a single-use ticket for the live-updates socket")
async def realtime_ticket(request: Request, principal: CurrentCustomer) -> RealtimeTicket:
    raw = await get_realtime(request).issue_ticket(
        Subscriber(
            kind="customer",
            org_id=str(principal.org_id),
            user_id=str(principal.user_id),
            customer_id=str(principal.customer.id),
        )
    )
    return RealtimeTicket(ticket=raw, expires_in=30)


# ---------------------------------------------------------------- tickets


async def _own_ticket(db: DbSession, principal: CustomerPrincipal, number: int) -> Ticket:
    ticket = await db.scalar(
        select(Ticket).where(
            Ticket.org_id == principal.org_id,
            Ticket.number == number,
            Ticket.customer_id == principal.customer.id,
        )
    )
    if ticket is None:
        raise not_found("Request")
    return ticket


async def _views(db: DbSession, rows: list[Ticket]) -> list[PortalTicketOut]:
    ratings = await tickets.csat_by_ticket(db, [t.id for t in rows])
    return [
        PortalTicketOut(
            id=t.id,
            number=t.number,
            subject=t.subject,
            status=t.status,
            created_at=t.created_at,
            updated_at=t.updated_at,
            resolved_at=t.resolved_at,
            csat=ratings.get(t.id),
            can_rate=t.status in (TicketStatus.RESOLVED, TicketStatus.CLOSED)
            and t.id not in ratings,
            can_reply=t.status != TicketStatus.CLOSED,
        )
        for t in rows
    ]


@router.get("/tickets", summary="Your requests")
async def list_my_tickets(
    principal: CurrentCustomer,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> Page[PortalTicketOut]:
    stmt = select(Ticket).where(
        Ticket.org_id == principal.org_id, Ticket.customer_id == principal.customer.id
    )
    if cursor:
        at, row_id = decode_cursor(cursor)
        stmt = stmt.where(tuple_(Ticket.updated_at, Ticket.id) < tuple_(at, row_id))
    rows = list(
        (
            await db.scalars(
                stmt.order_by(Ticket.updated_at.desc(), Ticket.id.desc()).limit(limit + 1)
            )
        ).all()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    return Page[PortalTicketOut](
        items=await _views(db, rows),
        next_cursor=encode_cursor(rows[-1].updated_at, rows[-1].id) if more else None,
    )


@router.post("/tickets", status_code=status.HTTP_201_CREATED, summary="Open a new request")
async def create_my_ticket(
    body: PortalCreateTicketRequest,
    principal: CurrentCustomer,
    db: DbSession,
    limiter: Limiter,
    fx: Fx,
) -> PortalTicketOut:
    await limiter.hit("portal_ticket", str(principal.customer.id), limit=10, window_seconds=3600)
    ticket = await tickets.open_ticket(
        db,
        org_id=principal.org_id,
        customer=principal.customer,
        subject=body.subject,
        body=body.body,
        channel=TicketChannel.PORTAL,
        actor=tickets.Actor.customer(principal.customer.id),
        fx=fx,
        attachment_ids=body.attachment_ids,
    )
    if body.suggestion_session:
        await knowledge_suggestions.mark_ticket(
            db, principal.org_id, principal.customer.id, body.suggestion_session, ticket.id
        )
    return (await _views(db, [ticket]))[0]


@router.post("/suggestions", summary="Help articles that may answer a new request")
async def suggest_articles(
    body: SuggestRequest,
    principal: CurrentCustomer,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
) -> list[SuggestionOut]:
    """Public knowledge only. Shown while the customer writes a request, before sending it."""
    await limiter.hit("portal_suggest", str(principal.customer.id), limit=30, window_seconds=60)
    return await knowledge_suggestions.suggest(
        db,
        settings,
        org_id=principal.org_id,
        customer_id=principal.customer.id,
        query=body.query,
        session_key=body.session_key,
    )


@router.post(
    "/suggestions/{session_key}/resolved",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Tell us a suggestion answered your question",
)
async def suggestion_resolved(
    session_key: uuid.UUID, principal: CurrentCustomer, db: DbSession
) -> None:
    if not await knowledge_suggestions.mark_resolved(
        db, principal.org_id, principal.customer.id, session_key
    ):
        raise not_found("Suggestions")


@router.get("/tickets/{number}", summary="One of your requests")
async def get_my_ticket(
    number: TicketNumber, principal: CurrentCustomer, db: DbSession
) -> PortalTicketOut:
    return (await _views(db, [await _own_ticket(db, principal, number)]))[0]


@router.get("/tickets/{number}/messages", summary="The conversation (public messages only)")
async def my_ticket_messages(
    number: TicketNumber, principal: CurrentCustomer, db: DbSession
) -> list[MessageOut]:
    ticket = await _own_ticket(db, principal, number)
    return await tickets.list_messages(db, principal.org_id, ticket.id, include_internal=False)


@router.post(
    "/tickets/{number}/messages",
    status_code=status.HTTP_201_CREATED,
    summary="Reply (reopens a resolved request)",
)
async def reply_to_my_ticket(
    number: TicketNumber,
    body: PortalReplyRequest,
    principal: CurrentCustomer,
    db: DbSession,
    limiter: Limiter,
    fx: Fx,
) -> MessageOut:
    await limiter.hit("portal_reply", str(principal.customer.id), limit=30, window_seconds=60)
    ticket = await _own_ticket(db, principal, number)
    message = await tickets.add_customer_message(
        db, principal.customer, ticket, body.body, body.attachment_ids, fx
    )
    return await tickets.message_view(db, principal.org_id, message)


@router.post(
    "/tickets/{number}/csat",
    status_code=status.HTTP_201_CREATED,
    summary="Rate how a resolved request was handled",
)
async def rate_my_ticket(
    number: TicketNumber,
    body: CsatRequest,
    principal: CurrentCustomer,
    db: DbSession,
    fx: Fx,
) -> CsatOut:
    ticket = await _own_ticket(db, principal, number)
    rating = await tickets.rate_ticket(db, principal.customer, ticket, body.score, body.comment, fx)
    return CsatOut.model_validate(rating)


# ---------------------------------------------------------------- files


@router.post("/files", status_code=status.HTTP_201_CREATED, summary="Upload an attachment")
async def upload(
    request: Request,
    file: Annotated[UploadFile, File(description=UPLOAD_DESCRIPTION)],
    principal: CurrentCustomer,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
) -> AttachmentOut:
    await limiter.hit("portal_upload", str(principal.customer.id), limit=30, window_seconds=60)
    attachment = await store_upload(
        request,
        db,
        settings,
        file,
        org_id=principal.org_id,
        uploaded_by_type=ActorType.CUSTOMER,
        uploaded_by_id=principal.customer.id,
    )
    return AttachmentOut.model_validate(attachment)


@router.get(
    "/files/{attachment_id}",
    summary="Download an attachment",
    response_class=FileResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def download(
    request: Request, attachment_id: uuid.UUID, principal: CurrentCustomer, db: DbSession
) -> FileResponse:
    """Files on public messages of your own requests, and your own unsent uploads."""
    on_own_public_message = (
        select(TicketMessage.id)
        .join(Ticket, Ticket.id == TicketMessage.ticket_id)
        .where(
            TicketMessage.id == Attachment.message_id,
            TicketMessage.visibility == Visibility.PUBLIC,
            Ticket.customer_id == principal.customer.id,
        )
    )
    attachment = await db.scalar(
        select(Attachment).where(
            Attachment.id == attachment_id,
            Attachment.org_id == principal.org_id,
            or_(
                on_own_public_message.exists(),
                and_(
                    Attachment.message_id.is_(None),
                    Attachment.uploaded_by_type == ActorType.CUSTOMER,
                    Attachment.uploaded_by_id == principal.customer.id,
                ),
            ),
        )
    )
    if attachment is None:
        raise not_found("File")
    return file_response(request, attachment)
