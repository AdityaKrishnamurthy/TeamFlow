#!/bin/sh
# Container entrypoint. Render's free plan has no pre-deploy step, so set
# RUN_MIGRATIONS_ON_START=1 there to apply migrations before serving.
# WEB_CONCURRENCY=1 keeps memory inside a 512 MB free instance.
set -e
if [ "${RUN_MIGRATIONS_ON_START:-0}" = "1" ]; then
  uv run --no-sync python -m alembic upgrade head
fi
exec uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"   --workers "${WEB_CONCURRENCY:-4}" --no-access-log
