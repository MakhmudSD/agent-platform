"""Bounded, opt-in public landing/demo telemetry; no identities or raw IPs."""
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic
import json

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, ValidationError
from typing import Literal
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings, parse_allowed_origins
from app.core.deps import require_role
from app.db.visitor_activity import RETENTION_DAYS, VisitorActivity, require_private_visitor_storage
from app.db.session import get_db

router = APIRouter(tags=["visitor activity"])
DAILY_LIMIT = 500
PER_MINUTE = 20
ATTEMPTS_PER_MINUTE = 120
READ_LIMIT = 100
BODY_LIMIT = 512
# Serialize the daily quota across replicas (recorder is a PostgreSQL-only route).
ADVISORY_LOCK_ID = 175844098

Page = Literal["/", "/demo"]
Referral = Literal[
    "direct-or-unknown", "internal", "github.com", "linkedin.com",
    "hh.uz", "hh.ru", "google.com", "mail.google.com", "other-site",
]


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    page: Page
    referral: Referral


class MinuteLimiter:
    """Fixed per-worker bucket; a separate ingress bucket bounds invalid work."""
    def __init__(self, limit=PER_MINUTE):
        self.limit = limit
        self.lock = Lock()
        self.minute = -1
        self.count = 0

    def allow(self) -> bool:
        with self.lock:
            minute = int(monotonic() // 60)
            if self.minute != minute:
                self.minute, self.count = minute, 0
            if self.count >= self.limit:
                return False
            self.count += 1
            return True


limiter = MinuteLimiter()
attempt_limiter = MinuteLimiter(ATTEMPTS_PER_MINUTE)


def utc_now():
    # Minute-level time; do not retain an exact request timestamp.
    return datetime.now(timezone.utc).replace(second=0, microsecond=0)


def record(db: Session, event: Event, now: datetime) -> bool:
    day_start = now.replace(hour=0, minute=0)
    require_private_visitor_storage(db)
    # Fixed transaction-level lock; no per-client state or raw network metadata.
    db.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": ADVISORY_LOCK_ID})
    db.execute(delete(VisitorActivity).where(
        VisitorActivity.occurred_at < now - timedelta(days=RETENTION_DAYS)))
    count = db.scalar(select(func.count()).select_from(VisitorActivity).where(
        VisitorActivity.occurred_at >= day_start,
        VisitorActivity.occurred_at < day_start + timedelta(days=1)))
    if count >= DAILY_LIMIT:
        db.commit()
        return False
    minute_count = db.scalar(select(func.count()).select_from(VisitorActivity).where(
        VisitorActivity.occurred_at == now))
    if minute_count >= PER_MINUTE:
        db.commit()
        return False
    db.add(VisitorActivity(occurred_at=now, page=event.page, referral=event.referral))
    db.commit()
    return True


def respond(code: int = 204) -> Response:
    return Response(status_code=code, headers={"Cache-Control": "no-store"})


@router.post("/visitor-activity", status_code=204)
async def collect(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    # Explicit origin allowlist: no missing/null origin and no wildcard.
    origin = request.headers.get("origin")
    allowed = parse_allowed_origins(settings.allowed_origins)
    if not origin or origin in {"null", "*"} or origin not in allowed:
        return respond(403)
    if not settings.visitor_activity_enabled:
        return respond()
    if (request.headers.get("dnt") in {"1", "yes"} or request.headers.get("sec-gpc") == "1"
            or request.headers.get("authorization") or request.headers.get("cookie")):
        return respond()
    if not attempt_limiter.allow():
        return respond(429)
    if request.headers.get("content-type", "").split(";")[0].lower() != "application/json":
        return respond(415)
    length = request.headers.get("content-length")
    if length:
        try:
            if int(length) < 0 or int(length) > BODY_LIMIT:
                return respond(413)
        except ValueError:
            return respond(400)
    payload = bytearray()
    async for chunk in request.stream():
        if len(chunk) + len(payload) > BODY_LIMIT:
            return respond(413)
        payload.extend(chunk)
    try:
        event = Event.model_validate(json.loads(payload))
    except (ValueError, ValidationError):
        # Do not include rejected content in error text or app logs.
        return respond(400)
    # Invalid bodies consume only the larger ingress budget, not an event slot.
    if not limiter.allow():
        return respond(429)
    # Never trust proxy, CDN, country or forwarded-IP request headers at Render's
    # public origin. We have no verified first-party metadata bridge in this deployment.
    try:
        accepted = await run_in_threadpool(record, db, event, utc_now())
    except Exception:
        # Telemetry failures must not affect business flows or expose DB data.
        try:
            await run_in_threadpool(db.rollback)
        except Exception:
            pass
        return respond(503)
    return respond(204 if accepted else 429)


@router.get("/admin/visitor-activity")
def list_activity(response: Response, db: Session = Depends(get_db),
                  _admin=Depends(require_role("admin"))):
    response.headers["Cache-Control"] = "no-store"
    enabled = get_settings().visitor_activity_enabled
    rows = []
    daily_count = 0
    if enabled:
        now = utc_now()
        day_start = now.replace(hour=0, minute=0)
        try:
            require_private_visitor_storage(db)
            daily_count = db.scalar(select(func.count()).select_from(VisitorActivity).where(
                VisitorActivity.occurred_at >= day_start,
                VisitorActivity.occurred_at < day_start + timedelta(days=1)))
            rows = db.scalars(select(VisitorActivity).where(
                VisitorActivity.occurred_at >= now - timedelta(days=RETENTION_DAYS)
            ).order_by(VisitorActivity.occurred_at.desc(), VisitorActivity.id.desc()).limit(READ_LIMIT)).all()
        except SQLAlchemyError:
            db.rollback()
            return respond(503)
    return {"enabled": enabled, "retention_days": RETENTION_DAYS, "limit": READ_LIMIT,
            "daily_count": daily_count, "daily_limit": DAILY_LIMIT,
            "events": [{"occurred_at": r.occurred_at, "page": r.page, "referral": r.referral,
                        "country": None, "network_prefix": None} for r in rows]}
