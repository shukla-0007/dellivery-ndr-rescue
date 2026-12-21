#!/usr/bin/env bash
# Runs the same checks as GitHub CI, offline (fake TMS, no network, no keys).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python; [ -x "$PY" ] || PY=python3
$PY -m pytest -q
$PY -m eval.run_eval --min-accuracy 0.98 2>/dev/null | tail -3
$PY -m eval.run_eval --chaos --min-accuracy 0.98 2>/dev/null | tail -3
$PY -m eval.run_eval --data eval/adversarial.jsonl --min-accuracy 0.95 2>/dev/null | tail -3
$PY -m eval.run_eval --data eval/holdout.jsonl --min-accuracy 0.85 2>/dev/null | tail -3
$PY -m eval.run_eval --data eval/novel.jsonl --min-accuracy 0.9 2>/dev/null | tail -3
$PY -m eval.run_eval --data eval/novel2.jsonl --min-accuracy 0.9 2>/dev/null | tail -3
echo "All checks passed."
