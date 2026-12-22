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
cleanup() {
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
for pass in first second; do
  # Only these synthetic settings reach the app. Disable dotenv as well.
  env -i PATH="$PATH" HOME="$work" PYTHON_DOTENV_DISABLED=1 \
    DATABASE_URL="postgresql+psycopg://localhost/ax_bootstrap?host=$work" \
    GEMINI_API_KEY="" DEMO_ACCOUNT_PASSWORD="" JWT_SECRET_KEY="local-bootstrap-fixture-only-session-key" \
    LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false \
    "$python" -m app.data.seed --without-embeddings
  "$pg/pg_dump" -h "$work" --no-owner --no-privileges ax_bootstrap \
    | sed -E '/^\\(un)?restrict /d' > "$work/$pass.sql"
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
