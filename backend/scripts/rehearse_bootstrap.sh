#!/usr/bin/env bash
# Rehearse the Render startup seed only against a newly generated socket DB.
set -euo pipefail
cd "$(dirname "$0")/.."
work="$(mktemp -d /tmp/ax-bootstrap.XXXXXX)"
pg="$(pg_config --bindir)"
# Do not honor inherited libpq targets, credentials, or connection options.
unset PGSERVICE PGSERVICEFILE PGHOSTADDR PGUSER PGPORT PGPASSWORD PGOPTIONS PGDATABASE PGHOST PGSSLMODE
export PGPASSFILE="$work/unused-pgpass"
python="${PYTHON:-python3}"
locker=""
cleanup() {
  if [[ -n "$locker" ]]; then kill "$locker" 2>/dev/null || true; fi
  "$pg/pg_ctl" -D "$work/data" -m immediate -w stop >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT
if ! test -f "$(pg_config --sharedir)/extension/vector.control"; then
  echo "pgvector must be installed for the selected PostgreSQL server." >&2
  exit 1
fi
"$pg/initdb" --auth=trust --no-locale --encoding=UTF8 -D "$work/data" >/dev/null
"$pg/pg_ctl" -D "$work/data" -l "$work/db.log" -o "-c listen_addresses= -k $work" -w start >/dev/null
"$pg/createdb" -h "$work" ax_bootstrap
seed() {
  # Only these synthetic settings reach the app. Disable dotenv as well.
  env -i PATH="$PATH" HOME="$work" PYTHON_DOTENV_DISABLED=1 \
    DATABASE_URL="postgresql+psycopg://localhost/ax_bootstrap?host=$work" \
    GEMINI_API_KEY="" DEMO_ACCOUNT_PASSWORD="" JWT_SECRET_KEY="local-bootstrap-fixture-only-session-key" \
    LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false \
    "$python" -m app.data.seed --without-embeddings
}
dump() {
  "$pg/pg_dump" -h "$work" --no-owner --no-privileges "$1" \
    | sed -E '/^\\(un)?restrict /d'
}
for pass in first second; do
  seed
  dump ax_bootstrap > "$work/$pass.sql"
done
cmp "$work/first.sql" "$work/second.sql"
"$pg/psql" -X -v ON_ERROR_STOP=1 -h "$work" -d ax_bootstrap <<'SQL'
DO $$
DECLARE
  missing_columns text;
  item record;
  row_count bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname='vector') THEN
    RAISE EXCEPTION 'vector extension missing';
  END IF;
  SELECT string_agg(wanted.tbl || '.' || wanted.col, ', ') INTO missing_columns
  FROM (VALUES ('runs','user_id'), ('runs','routed_to'), ('runs','archived'), ('runs','folder_id'),
                ('notifications','user_id'), ('notifications','target_role'), ('notifications','type'),
                ('run_feedback','admin_reply'), ('run_feedback','admin_reply_at'),
                ('run_steps','run_id'), ('policy_docs','embedding')) AS wanted(tbl,col)
  WHERE NOT EXISTS (
    SELECT 1 FROM information_schema.columns c
    WHERE c.table_schema='public' AND c.table_name=wanted.tbl AND c.column_name=wanted.col
  );
  IF missing_columns IS NOT NULL THEN RAISE EXCEPTION 'Missing columns: %', missing_columns; END IF;
  IF NOT ('REVIEWER' = ANY(enum_range(NULL::userrole)::text[]))
     OR NOT ('STOPPED' = ANY(enum_range(NULL::runstatus)::text[])) THEN
    RAISE EXCEPTION 'Expected workflow enum labels missing';
  END IF;
  FOR item IN SELECT * FROM (VALUES
     ('runs','user_id','users','n'), ('runs','folder_id','folders','n'),
     ('notifications','user_id','users','c'), ('run_steps','run_id','runs','c')
  ) AS wanted(tbl,col,target,delete_action) LOOP
    IF NOT EXISTS (
      SELECT 1 FROM pg_constraint c
      JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=c.conkey[1]
      WHERE c.contype='f' AND c.conrelid=to_regclass('public.' || item.tbl)
        AND c.confrelid=to_regclass('public.' || item.target)
        AND a.attname=item.col AND c.confdeltype::text=item.delete_action
    ) THEN RAISE EXCEPTION 'Missing or wrong foreign key: %.%', item.tbl, item.col; END IF;
  END LOOP;
  FOR item IN SELECT tablename FROM pg_tables WHERE schemaname='public' LOOP
    EXECUTE format('SELECT count(*) FROM public.%I', item.tablename) INTO row_count;
    IF row_count <> 0 THEN RAISE EXCEPTION 'Unexpected fixture writes in %: %', item.tablename, row_count; END IF;
  END LOOP;
END $$;
SQL
echo "PASS: identical schema/data dump after second fresh bootstrap, required metadata verified and zero fixture rows."

# Model a pre-notification-migration release without loading any real backup.
psql_fixture() { "$pg/psql" -X -v ON_ERROR_STOP=1 -h "$work" -d "$1"; }
# Compare semantics without pg_dump's physical column ordering. A legacy
# ALTER may append columns in a different order than CREATE TABLE.
schema_contract() {
  "$pg/psql" -X -At -v ON_ERROR_STOP=1 -h "$work" -d ax_bootstrap <<'SQL'
WITH objects AS (
  SELECT jsonb_build_array('column', c.table_name, c.column_name,
      c.udt_schema, c.udt_name, c.is_nullable, c.column_default,
      c.character_maximum_length, c.numeric_precision, c.numeric_scale,
      c.datetime_precision, c.is_identity, c.is_generated)::text AS signature
  FROM information_schema.columns c
  JOIN information_schema.tables t USING (table_schema, table_name)
  WHERE c.table_schema='public' AND t.table_type='BASE TABLE'
  UNION ALL
  SELECT jsonb_build_array('constraint', r.relname, con.contype,
      pg_get_constraintdef(con.oid, false), con.convalidated)::text
  FROM pg_constraint con JOIN pg_class r ON r.oid=con.conrelid
  JOIN pg_namespace n ON n.oid=r.relnamespace WHERE n.nspname='public'
  UNION ALL
  SELECT jsonb_build_array('index', tablename, indexdef)::text
  FROM pg_indexes WHERE schemaname='public'
  UNION ALL
  SELECT jsonb_build_array('enum-label', ty.typname, e.enumlabel)::text
  FROM pg_enum e JOIN pg_type ty ON ty.oid=e.enumtypid
  JOIN pg_namespace n ON n.oid=ty.typnamespace WHERE n.nspname='public'
)
SELECT signature FROM objects ORDER BY signature COLLATE "C";
SQL
}
schema_contract > "$work/fresh-contract.txt"
psql_fixture ax_bootstrap <<'SQL'
-- Recreate the pre-50e1d72 enum while users is still empty.
ALTER TYPE userrole RENAME TO fixture_current_userrole;
CREATE TYPE userrole AS ENUM ('REQUESTER','APPROVER','ADMIN');
ALTER TABLE users ALTER COLUMN role TYPE userrole USING role::text::userrole;
DROP TYPE fixture_current_userrole;
ALTER TABLE notifications DROP COLUMN user_id, DROP COLUMN target_role, DROP COLUMN type;
INSERT INTO users (id, email, name, password_hash, role)
VALUES ('10000000-0000-0000-0000-000000000001', 'fixture@example.invalid', 'Fixture only', 'not-a-credential', 'REQUESTER');
INSERT INTO runs (id, workflow_type, status, requester_name, user_id, draft, archived)
VALUES ('20000000-0000-0000-0000-000000000001', 'employee_request', 'FINALIZED', 'Fixture only',
        '10000000-0000-0000-0000-000000000001', '{}', false);
INSERT INTO notifications (id, run_id, message, read)
SELECT ('30000000-0000-0000-0000-00000000000' || n)::uuid,
       '20000000-0000-0000-0000-000000000001', message, false
FROM (VALUES (1, 'Awaiting approval: fixture'), (2, 'Awaiting review: fixture'),
             (3, 'Fixture was approved.'), (4, 'Fixture was rejected.'), (5, 'Unknown')) AS t(n, message);
SQL
dump ax_bootstrap > "$work/before.sql"
seed
dump ax_bootstrap > "$work/after.sql"
schema_contract > "$work/legacy-contract.txt"
diff -u "$work/fresh-contract.txt" "$work/legacy-contract.txt"
echo "PASS: upgraded schema matches fresh semantic contract, including notification FK deletion rules."
seed
dump ax_bootstrap > "$work/repeat.sql"
cmp "$work/after.sql" "$work/repeat.sql"
psql_fixture ax_bootstrap <<'SQL'
DO $$
BEGIN
  IF NOT ('REVIEWER' = ANY(enum_range(NULL::userrole)::text[])) THEN
    RAISE EXCEPTION 'Legacy reviewer enum was not migrated';
  END IF;
  IF (SELECT count(*) FROM notifications) <> 5
     OR (SELECT count(*) FROM notifications WHERE
       (message LIKE 'Awaiting approval:%' AND type='needs_approval' AND target_role='approver' AND user_id IS NULL)
       OR (message LIKE 'Awaiting review:%' AND type='needs_review' AND target_role='reviewer' AND user_id IS NULL)
       OR (message LIKE '%was approved.' AND type='approved' AND user_id='10000000-0000-0000-0000-000000000001')
       OR (message LIKE '%was rejected.' AND type='rejected' AND user_id='10000000-0000-0000-0000-000000000001')
       OR (message='Unknown' AND type IS NULL AND target_role IS NULL AND user_id IS NULL)) <> 5 THEN
    RAISE EXCEPTION 'Unexpected synthetic legacy notification backfill';
  END IF;
END $$;
SQL
"$pg/createdb" -h "$work" ax_rollback
psql_fixture ax_rollback < "$work/before.sql" >/dev/null
dump ax_rollback > "$work/restored.sql"
cmp "$work/before.sql" "$work/restored.sql"
echo "PASS: representative legacy notification upgrade, repeatability and exact pre-upgrade snapshot restore."
# Hold a lock long enough to distinguish timeout from waiting for release.
"$pg/psql" -X -v ON_ERROR_STOP=1 -h "$work" -d ax_bootstrap \
  -c "BEGIN; LOCK TABLE runs IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep(30);" > "$work/locker.log" 2>&1 &
locker=$!
lock_ready=0
for attempt in {1..50}; do
  if [[ "$("$pg/psql" -X -At -h "$work" -d ax_bootstrap -c     "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE relation='runs'::regclass AND mode='AccessExclusiveLock' AND granted)")" == t ]]; then
    lock_ready=1
    break
  fi
  sleep 0.1
done
if [[ "$lock_ready" != 1 ]]; then
  echo "ERROR: synthetic runs lock was not established" >&2
  exit 1
fi
elapsed_start=$SECONDS
if seed > "$work/locked-seed.log" 2>&1; then
  echo "ERROR: bootstrap succeeded despite held runs lock" >&2
  exit 1
fi
grep -F "canceling statement due to lock timeout" "$work/locked-seed.log" >/dev/null
grep -F "ALTER TABLE runs ADD COLUMN IF NOT EXISTS user_id" "$work/locked-seed.log" >/dev/null
if (( SECONDS - elapsed_start >= 20 )); then
  echo "ERROR: bootstrap exceeded the bounded lock-test budget" >&2
  exit 1
fi
# Cancel the synthetic session's sleep to let psql disconnect, then prove recovery.
"$pg/psql" -X -At -h "$work" -d ax_bootstrap -c   "SELECT pg_cancel_backend(pid) FROM pg_locks WHERE relation='runs'::regclass AND mode='AccessExclusiveLock' AND granted" >/dev/null
wait "$locker" || true
locker=""
seed
dump ax_bootstrap > "$work/recovered.sql"
cmp "$work/after.sql" "$work/recovered.sql"
echo "PASS: held runs lock gives bounded failure, followed by an unchanged successful retry."

psql_fixture ax_bootstrap <<'SQL'
ALTER TYPE userrole ADD VALUE 'FIXTURE_UNEXPECTED_ROLE';
SQL
if seed > "$work/drift.log" 2>&1; then
  echo "ERROR: bootstrap accepted unexpected userrole enum drift" >&2
  exit 1
fi
grep -F "userrole enum drift: missing=[], unexpected=['FIXTURE_UNEXPECTED_ROLE']" "$work/drift.log" >/dev/null
echo "PASS: bootstrap fails visibly on unexpected userrole enum drift."
