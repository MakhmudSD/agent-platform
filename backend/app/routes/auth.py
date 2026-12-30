from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, is_demo_admin
from app.core.security import SESSION_COOKIE_NAME, create_session_token, hash_password, verify_password
from app.core.config import get_settings, parse_allowed_origins
from app.db.models import User, UserRole
from app.db.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger(__name__)


class SignupRequest(BaseModel):
    email: EmailStr
    name: str
    password: str = Field(min_length=8)
    # No client-supplied role -- self-service signup always creates a
    # requester. Approver/admin accounts are provisioned out-of-band (seed
    # script or a future admin-only mutation), same reasoning as admin.py's
    # decision not to expose role mutation: letting a signup body pick its
    # own role is a privilege-escalation surface, not a convenience.


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


def _user_out(user: User) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role.value}


def _set_session_cookie(response: Response, user: User) -> None:
    token = create_session_token(user.id, user.role.value)
    settings = get_settings()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="none" if settings.cookie_secure else "lax",
        secure=settings.cookie_secure,
        max_age=settings.jwt_expire_minutes * 60,
        path="/",
    )


@router.post("/signup")
def signup(body: SignupRequest, response: Response, db: Session = Depends(get_db)):
    if db.query(User).filter_by(email=body.email).first() is not None:
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    user = User(email=body.email, name=body.name, password_hash=hash_password(body.password), role=UserRole.REQUESTER)
    db.add(user)
    db.commit()
    db.refresh(user)
    _set_session_cookie(response, user)
    return _user_out(user)


@router.post("/login")
def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    user = db.query(User).filter_by(email=body.email).first()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if is_demo_admin(user):
        # Same generic message as a wrong password: don't confirm the account.
        logger.warning("Blocked login to an admin account on the demo email domain")
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    _set_session_cookie(response, user)
    return _user_out(user)


@router.post("/logout")
def logout(response: Response):
    settings = get_settings()
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/",
        samesite="none" if settings.cookie_secure else "lax",
        secure=settings.cookie_secure,
    )
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return _user_out(user)

@router.get("/visitor-eligibility", status_code=204)
def visitor_eligibility(request: Request):
    """Auth-boundary check only: no account lookup, body, storage or telemetry.

    In the opt-in public UI, exclude any session cookie (even expired or malformed)
    before making the separate credential-free collector request. A failed probe
    suppresses collection. Never interpret its status as an authentication result.
    """
    settings = get_settings()
    origin = request.headers.get("origin")
    allowed = (
        (origin is None or origin in parse_allowed_origins(settings.allowed_origins))
        and settings.visitor_activity_enabled
        and not request.headers.get("cookie")
        and not request.headers.get("authorization")
        and request.headers.get("dnt") not in {"1", "yes"}
        and request.headers.get("sec-gpc") != "1"
    )
    return Response(status_code=204 if allowed else 403, headers={"Cache-Control": "no-store"})
