from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status

from supportai.auth import service
from supportai.auth.deps import (
    AppSettings,
    CurrentPrincipal,
    DbSession,
    Limiter,
    Meta,
    require_csrf_header,
)
from supportai.auth.models import User
from supportai.auth.schemas import (
    AcceptInvitationRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    InvitationInfo,
    LoginRequest,
    MeResponse,
    RegisterRequest,
    ResetPasswordRequest,
    SessionResponse,
    SwitchOrgRequest,
    UpdateMeRequest,
)
from supportai.core.config import Settings
from supportai.core.rate_limit import limit_by_ip

router = APIRouter(prefix="/auth", tags=["Auth"])

REFRESH_COOKIE = "supportai_refresh"
COOKIE_PATH = "/api/v1/auth"


def _set_refresh_cookie(response: Response, settings: Settings, issued: service.IssuedSession):
    response.set_cookie(
        REFRESH_COOKIE,
        issued.refresh_token,
        max_age=settings.refresh_token_ttl_days * 86400,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="strict",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="strict",
    )


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_by_ip("register", limit=5, window_seconds=3600))],
    summary="Create an account and a new workspace (the caller becomes its owner)",
)
async def register(
    body: RegisterRequest, response: Response, db: DbSession, settings: AppSettings, meta: Meta
) -> SessionResponse:
    issued = await service.register(
        db,
        settings,
        name=body.name,
        email=body.email,
        password=body.password,
        organization_name=body.organization_name,
        meta=meta,
    )
    _set_refresh_cookie(response, settings, issued)
    return issued.response


@router.post("/login", summary="Sign in with email and password")
async def login(
    body: LoginRequest,
    response: Response,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    meta: Meta,
) -> SessionResponse:
    issued = await service.login(
        db,
        settings,
        limiter,
        email=body.email,
        password=body.password,
        org_id=body.org_id,
        meta=meta,
    )
    _set_refresh_cookie(response, settings, issued)
    return issued.response


@router.post(
    "/refresh",
    dependencies=[
        Depends(require_csrf_header),
        Depends(limit_by_ip("refresh", limit=60, window_seconds=60)),
    ],
    summary="Rotate the refresh cookie and get a new access token",
)
async def refresh(
    request: Request, response: Response, db: DbSession, settings: AppSettings, meta: Meta
) -> SessionResponse:
    issued = await service.refresh(
        db, settings, raw_token=request.cookies.get(REFRESH_COOKIE), meta=meta
    )
    _set_refresh_cookie(response, settings, issued)
    return issued.response


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_header)],
    summary="End this session (revokes its refresh token family)",
)
async def logout(request: Request, db: DbSession, settings: AppSettings, meta: Meta) -> Response:
    await service.logout(db, raw_token=request.cookies.get(REFRESH_COOKIE), meta=meta)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_refresh_cookie(response, settings)
    return response


@router.post("/switch-org", summary="Switch the session to another workspace you belong to")
async def switch_org(
    body: SwitchOrgRequest,
    response: Response,
    principal: CurrentPrincipal,
    db: DbSession,
    settings: AppSettings,
    meta: Meta,
) -> SessionResponse:
    issued = await service.switch_org(
        db,
        settings,
        user_id=principal.user_id,
        current_family=principal.session_id,
        target_org=body.org_id,
        meta=meta,
    )
    _set_refresh_cookie(response, settings, issued)
    return issued.response


@router.get("/me", summary="Current user, workspace, role and permissions")
async def get_me(principal: CurrentPrincipal, db: DbSession) -> MeResponse:
    return await service.me(db, user_id=principal.user_id, org_id=principal.org_id)


@router.patch("/me", summary="Update your profile")
async def update_me(
    body: UpdateMeRequest, principal: CurrentPrincipal, db: DbSession
) -> MeResponse:
    user = await db.get(User, principal.user_id)
    assert user is not None
    user.name = body.name
    await db.commit()
    return await service.me(db, user_id=principal.user_id, org_id=principal.org_id)


@router.post(
    "/password/forgot",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Email a password reset link (same response whether or not the account exists)",
)
async def forgot_password(
    body: ForgotPasswordRequest, db: DbSession, settings: AppSettings, limiter: Limiter, meta: Meta
) -> dict[str, str]:
    await service.forgot_password(db, settings, limiter, email=body.email, meta=meta)
    return {"detail": "If an account exists for this email, a reset link has been sent."}


@router.post(
    "/password/reset",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Set a new password with a reset token (signs out all sessions)",
)
async def reset_password(
    body: ResetPasswordRequest, db: DbSession, limiter: Limiter, meta: Meta
) -> Response:
    await service.reset_password(
        db, limiter, raw_token=body.token, password=body.password, meta=meta
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/password/change",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change your password (signs out your other sessions)",
)
async def change_password(
    body: ChangePasswordRequest, principal: CurrentPrincipal, db: DbSession, meta: Meta
) -> Response:
    await service.change_password(
        db,
        user_id=principal.user_id,
        org_id=principal.org_id,
        session_id=principal.session_id,
        current_password=body.current_password,
        new_password=body.new_password,
        meta=meta,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/invitations/{token}",
    dependencies=[Depends(limit_by_ip("invite_lookup", limit=30, window_seconds=600))],
    summary="Look up an invitation before accepting it",
)
async def get_invitation(token: str, db: DbSession) -> InvitationInfo:
    return await service.invitation_info(db, token)


@router.post("/invitations/accept", summary="Accept an invitation and sign in")
async def accept_invitation(
    body: AcceptInvitationRequest,
    response: Response,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    meta: Meta,
) -> SessionResponse:
    issued = await service.accept_invitation(
        db,
        settings,
        limiter,
        raw_token=body.token,
        password=body.password,
        name=body.name,
        meta=meta,
    )
    _set_refresh_cookie(response, settings, issued)
    return issued.response
