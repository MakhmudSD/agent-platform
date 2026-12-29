#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
path="$(mktemp -d /tmp/ax-visitor-test.XXXXXX)"
pg="$(pg_config --bindir)"
cleanup() {
  "$pg/pg_ctl" -D "$path/data" -m immediate -w stop >/dev/null 2>&1 || true
  rm -rf "$path"
}
trap cleanup EXIT
"$pg/initdb" --auth=trust --no-locale --encoding=UTF8 -D "$path/data" >/dev/null
"$pg/pg_ctl" -D "$path/data" -l "$path/db.log" -o "-c listen_addresses= -k $path" -w start >/dev/null
"$pg/createdb" -h "$path" ax_visitor_test
export AX_VISITOR_TEST_DATABASE_URL="postgresql+psycopg://localhost/ax_visitor_test?host=$path"
export DATABASE_URL="$AX_VISITOR_TEST_DATABASE_URL"
export JWT_SECRET_KEY="local-visitor-only-synthetic-session-key"
export GEMINI_API_KEY="" LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false COOKIE_SECURE=false PYTHONPATH=.
"${PYTHON:-python3}" scripts/check_visitor_storage.py
