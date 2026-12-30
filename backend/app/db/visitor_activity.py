"""Private PostgreSQL schema for minimal public-page events (not the Data API)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, String, delete, text
from sqlalchemy.orm import declarative_base
from sqlalchemy.exc import SQLAlchemyError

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


def require_private_visitor_storage(db) -> None:
    """Fail closed if storage creation/grants were not proven at runtime.

    A seed privilege error no longer stops unrelated business initialization.
    If an old table exists but revocation failed, do not read or write it.
    """
    private = db.scalar(text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_namespace n
            JOIN pg_class t ON t.relnamespace = n.oid AND t.relname = 'events' AND t.relkind = 'r'
            WHERE n.nspname = 'ax_visitors_private'
            AND NOT EXISTS (
                SELECT 1 FROM aclexplode(n.nspacl) a WHERE a.grantee = 0
            )
            AND NOT EXISTS (
                SELECT 1 FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a
                WHERE c.relnamespace = n.oid AND a.grantee = 0
            )
            AND NOT EXISTS (
                SELECT 1 FROM pg_roles r
                WHERE r.rolname IN ('anon', 'authenticated')
                AND (has_schema_privilege(r.oid, n.oid, 'USAGE,CREATE')
                     OR has_table_privilege(r.oid, t.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                     OR EXISTS (
                         SELECT 1 FROM pg_class c WHERE c.relnamespace = n.oid AND c.relkind = 'S'
                         AND CASE WHEN c.relkind = 'S' THEN has_sequence_privilege(r.oid, c.oid, 'USAGE,SELECT,UPDATE') ELSE false END
                     ))
            )
        )
    """))
    if private is not True:
        raise SQLAlchemyError("Visitor storage unavailable")
