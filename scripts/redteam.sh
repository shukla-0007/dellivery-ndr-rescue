#!/usr/bin/env bash
# Red team: simulated customers (free Gemini) chat with the agent; a judge scores every chat.
#   bash scripts/redteam.sh            # 40 chats, about 25 minutes on the free tier
#   bash scripts/redteam.sh --n 10     # quick run
# Report: eval/reports/redteam-<time>.md
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] && set -a && . ./.env && set +a
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" -m eval.redteam "$@"
