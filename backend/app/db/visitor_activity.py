"""Private PostgreSQL schema for minimal public-page events (not the Data API)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, String, delete, text
from sqlalchemy.orm import declarative_base

VisitorBase = declarative_base()
RETENTION_DAYS = 14


class VisitorActivity(VisitorBase):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("page IN ('/', '/demo')", name="visitor_page_allowed"),
        CheckConstraint(
            "referral IN ('direct-or-unknown', 'internal', 'github.com', 'linkedin.com', "
            "'hh.uz', 'hh.ru', 'google.com', 'mail.google.com', 'other-site')",
            name="visitor_referral_allowed",
        ),
        {"schema": "ax_visitors_private"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    occurred_at = Column(DateTime(timezone=True), nullable=False, index=True)
    page = Column(String(5), nullable=False)
    # Fixed referral bucket; never a URL or arbitrary domain.
    referral = Column(String(32), nullable=False)


def maintain_visitor_storage(engine, *, enabled: bool) -> None:
    """Independent schema, inaccessible to PostgREST public/anon/auth roles.

    Run only in normal seeding/startup. Create only when enabled; purge expired
    rows on each subsequent startup, including after disabling the feature.
    """
    with engine.begin() as conn:
        exists = conn.scalar(text("SELECT to_regclass('ax_visitors_private.events')"))
        if not enabled and not exists:
            return
        if enabled:
            conn.execute(text("CREATE SCHEMA IF NOT EXISTS ax_visitors_private"))
            VisitorBase.metadata.create_all(conn)
        # Fixed identifiers only. Private schema also stays out of exposed schemas.
        conn.execute(text("REVOKE ALL ON SCHEMA ax_visitors_private FROM PUBLIC"))
        conn.execute(text("REVOKE ALL ON ALL TABLES IN SCHEMA ax_visitors_private FROM PUBLIC"))
        conn.execute(text("REVOKE ALL ON ALL SEQUENCES IN SCHEMA ax_visitors_private FROM PUBLIC"))
        for role in ("anon", "authenticated"):
            if conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname=:role"), {"role": role}):
                conn.execute(text(f"REVOKE ALL ON SCHEMA ax_visitors_private FROM {role}"))
                conn.execute(text(f"REVOKE ALL ON ALL TABLES IN SCHEMA ax_visitors_private FROM {role}"))
                conn.execute(text(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA ax_visitors_private FROM {role}"))
        conn.execute(delete(VisitorActivity).where(
            VisitorActivity.occurred_at < datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)))
