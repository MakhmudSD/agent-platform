"""Run *only* in an empty disposable PostgreSQL instance via check_visitor_storage.sh."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, select, text, func
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from app.db.visitor_activity import VisitorActivity, maintain_visitor_storage
from app.routes import visitor_activity as activity

url = make_url(os.environ["AX_VISITOR_TEST_DATABASE_URL"])
assert url.database == "ax_visitor_test" and str(url.query.get("host", "")).startswith("/tmp/ax-visitor-test.")
engine = create_engine(url)
now = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
with engine.begin() as conn:
    assert conn.scalar(text("SELECT to_regclass('ax_visitors_private.events')")) is None
    conn.execute(text("CREATE ROLE anon"))
    conn.execute(text("CREATE ROLE authenticated"))
maintain_visitor_storage(engine, enabled=False)
with engine.connect() as conn:
    assert conn.scalar(text("SELECT to_regclass('ax_visitors_private.events')")) is None
maintain_visitor_storage(engine, enabled=True)
maintain_visitor_storage(engine, enabled=True)
with engine.begin() as conn:
    for role in ("anon", "authenticated"):
        assert not conn.scalar(text("SELECT has_schema_privilege(:role,'ax_visitors_private','USAGE')"), {"role": role})
        assert not conn.scalar(text("SELECT has_table_privilege(:role,'ax_visitors_private.events','SELECT')"), {"role": role})
    conn.execute(VisitorActivity.__table__.insert(), [
        {"occurred_at": now - timedelta(days=15), "page":"/", "referral":"other-site"},
        *[{"occurred_at": now, "page":"/", "referral":"github.com"} for _ in range(activity.PER_MINUTE - 1)],
    ])
for bad in (
    {"page": "/help", "referral": "internal"},
    {"page": "/", "referral": "synthetic-private-host.test"},
):
    try:
        with engine.begin() as conn:
            conn.execute(VisitorActivity.__table__.insert(), {**bad, "occurred_at": now})
        raise AssertionError("Invalid value reached private event table")
    except IntegrityError:
        pass
event = activity.Event(page="/demo", referral="internal")
# A partially configured or accidentally exposed existing schema cannot collect.
with engine.begin() as conn:
    conn.execute(text("GRANT USAGE ON SCHEMA ax_visitors_private TO anon"))
with Session(engine) as db:
    try:
        activity.record(db, event, now)
        raise AssertionError("Unsafe schema was accepted")
    except SQLAlchemyError:
        db.rollback()
maintain_visitor_storage(engine, enabled=True)
def record_once(_):
    with Session(engine) as db:
        return activity.record(db, event, now)
with ThreadPoolExecutor(max_workers=4) as pool:
    assert sum(pool.map(record_once, range(4))) == 1
with Session(engine) as db:
    assert db.scalar(select(func.count()).select_from(VisitorActivity)) == activity.PER_MINUTE
    assert not db.scalar(select(func.count()).select_from(VisitorActivity).where(
        VisitorActivity.occurred_at < now - timedelta(days=14)))
    assert db.scalar(select(func.count()).select_from(VisitorActivity).where(VisitorActivity.page == "/demo")) == 1
# Fill earlier minute buckets on the same UTC day, then race the final daily slot.
with engine.begin() as conn:
    conn.execute(VisitorActivity.__table__.insert(), [
        {"occurred_at": now - timedelta(minutes=1 + i // activity.PER_MINUTE), "page": "/", "referral": "github.com"}
        for i in range(activity.DAILY_LIMIT - activity.PER_MINUTE - 1)
    ])
now += timedelta(minutes=1)
with ThreadPoolExecutor(max_workers=4) as pool:
    assert sum(pool.map(record_once, range(4))) == 1
with Session(engine) as db:
    assert db.scalar(select(func.count()).select_from(VisitorActivity)) == activity.DAILY_LIMIT
with engine.begin() as conn:
    conn.execute(VisitorActivity.__table__.insert(), {"occurred_at": now - timedelta(days=15), "page":"/", "referral":"other-site"})
maintain_visitor_storage(engine, enabled=False)
with Session(engine) as db:
    assert db.scalar(select(func.count()).select_from(VisitorActivity)) == activity.DAILY_LIMIT
engine.dispose()
print("PASS private schema disabled/enabled/idempotent, no anon/auth access, unsafe schema rejected, atomic cross-connection minute and daily caps, expired event cleanup")
