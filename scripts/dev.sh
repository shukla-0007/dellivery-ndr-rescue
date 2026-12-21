#!/usr/bin/env bash
# One command to run the app on http://localhost:8000 with SQLite and auto-reload.
# First run creates .venv and .env; put your sandbox key in .env (TMS_API_KEY=...).
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements-dev.txt
fi
[ -f .env ] || { cp .env.example .env; echo "Created .env - add TMS_API_KEY there, then re-run."; }

set -a; source .env; set +a
export DATABASE_URL="${DATABASE_URL:-sqlite:///./ndr.db}"
export EVAL_HOOKS_ENABLED="${EVAL_HOOKS_ENABLED:-true}"

echo "Chat + ops console: http://localhost:${PORT:-8000}/ops"
exec .venv/bin/uvicorn app.main:app --reload --port "${PORT:-8000}"
