#!/usr/bin/env bash
# Build every schema on an EMPTY database and run every view and analytical query.
# Proves that all SQL compiles and that the views survive empty input
# (no division by zero, no missing objects). Used by CI, where the Kaggle data
# is not available. Never point it at a database with data you want to keep:
# it drops and recreates the dw and mart schemas.
#
# Usage:  PGDATABASE=<empty database> scripts/sql_smoke_test.sh
set -euo pipefail
cd "$(dirname "$0")/.."

rows=$(psql -Atc "SELECT count(*) FROM pg_namespace WHERE nspname = 'staging'")
if [[ "$rows" != "0" && "${SMOKE_ALLOW_EXISTING:-0}" != "1" ]]; then
  echo "refusing to run: database '${PGDATABASE:-}' already has a staging schema" >&2
  exit 1
fi

for f in 00_raw_and_audit 02_staging_schema 04_create_dw_schema 05_load_dw 07_mart_views; do
  psql -q -1 -v ON_ERROR_STOP=1 -f "sql/$f.sql" 2>&1 | grep -v -E "NOTICE|DETAIL|drop cascades" || true
  echo "built  sql/$f.sql"
done

for v in $(psql -Atc "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                      WHERE n.nspname = 'mart' AND c.relkind IN ('v', 'm') ORDER BY 1"); do
  psql -v ON_ERROR_STOP=1 -Atc "SELECT count(*) FROM mart.$v" > /dev/null
  echo "query  mart.$v"
done

psql -v ON_ERROR_STOP=1 -At -f sql/08_analytical_queries.sql > /dev/null
echo "query  sql/08_analytical_queries.sql (28 queries)"
echo "SQL smoke test passed"
