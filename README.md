# Dellivery NDR Rescue

An AI agent that rescues failed cash-on-delivery shipments (NDRs) over a WhatsApp-style chat, in English, Hinglish, Hindi and Tamil, and writes the outcome back to the Dellivery TMS without ever double-booking a re-attempt.

```
TMS NDR feed ──poll (paginated) / webhook──▶ Orchestrator ──▶ Conversation engine ──▶ Web chat (customer)
        ▲                                        │   rules-first NLU (4 languages)
        │                                        │   optional LLM fallback (masked text)
        └──── idempotent write-back ◀── ledger ◀─┘   confirm-before-write
                                                 │
                                    Timeline + Ops console (live list, takeover, metrics)
```

| Requirement | Where |
|---|---|
| M1 Discovery note | [docs/discovery.md](docs/discovery.md) |
| M2 TMS client: retries + backoff, rate limit, pagination, idempotent writes | [app/tms/client.py](app/tms/client.py), tests in [tests/test_tms_client.py](tests/test_tms_client.py) |
| M3 Conversation agent | [app/agent/](app/agent) (`nlu.py`, `engine.py`, `templates.py`, `dates.py`) |
| M4 Write-back + per-shipment timeline | [app/orchestrator.py](app/orchestrator.py) (`LedgerCtx`, `TimelineEvent`) |
| M5 Ops console | `/ops` ([app/static/ops.html](app/static/ops.html)), API under `/api/ops/*` |
| M6 Safety | [app/safety.py](app/safety.py): PII masking (logs + LLM), no-promise guard, STOP |
| G1 Eval harness + ₹ per rescue | [eval/run_eval.py](eval/run_eval.py) |
| G2 Per-brand config | [config/brands.yaml](config/brands.yaml) |
| Bonus | Hindi and Tamil script replies, pincode serviceability check |

## How the agent works

1. **Start.** For each NDR it opens with a message chosen by failure reason, in the customer's language (preferred language, else by city, then it follows whatever language and script the customer writes in).
2. **Understand.** Deterministic rules extract intent (re-attempt, address, prepaid, return, STOP, abuse, discount request, off-topic, human), the day (today, kal, parso, நாளை, weekdays, dates) and slot, and the address (line 1, landmark, 6-digit pincode). No customer data leaves the server.
3. **Validate.** Dates must be today to +3 days IST and not Sunday (a Sunday becomes a suggestion). Pincodes must be 6 digits and serviceable (`GET /v1/pincodes/{pin}`).
4. **Confirm.** The outcome is read back; nothing is written until the customer says yes.
5. **Write back.** Each write carries a deterministic `Idempotency-Key`, is recorded in a ledger, and on a 5xx or timeout the client reads the shipment back before retrying with the same key. A lost response can't cause a second reschedule.
6. **Close.** STOP → TMS opt-out, one confirmation, then silence forever (also for future NDRs of that phone). Abuse → polite close with the support number, no write. Discounts/refunds → never promised, re-attempt or return offered. No reply → one reminder, then the desk. Asks for a human or can't be understood three times → the desk.

The LLM is **optional** (`LLM_PROVIDER=none` by default). With a key it is only asked to classify messages the rules couldn't, and only sees strict-masked text.

## Run locally (do this before every deploy)

```bash
make dev      # or ./scripts/dev.sh : creates .venv and .env on first run, then serves http://localhost:8000 with auto-reload
make check    # or ./scripts/check.sh : same tests and evals as CI, offline, no keys needed
```

Put your TMS sandbox key in `.env` (`TMS_API_KEY=...`). Get one with
`curl -X POST https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants -H 'Content-Type: application/json' -d '{"name":"me"}'`.
Open http://localhost:8000/ops and press "New demo NDR" to chat as a customer. Code edits reload instantly.

**Workflow:** work on the `dev` branch. Railway deploys only from `main`, so nothing goes live until `dev` is merged into `main`
(after `make check` passes locally and CI is green).

## Guardrails, tests and evals

**Guardrails (in code, whatever proposed the outcome):** dates must be today to +3 days IST and not Sunday; a rejected day or time ("not tomorrow", "kal nahi", "कल नहीं", "நாளை வேண்டாம்") is never booked; pincodes must be 6 digits and serviceable; only the brand's allowed actions; the customer must confirm the read-back before any write; STOP, abuse and discount requests are decided by rules and can't be overridden by the LLM; LLM output must match a strict JSON schema; every reply passes a no-promise check; the same reply three times in a row hands the chat to the desk.

```bash
pytest -q                                                   # 43 tests: TMS faults, agent flows, negation, LLM schema, API hooks
python -m eval.run_eval                                     # 300 sample conversations
python -m eval.run_eval --chaos                             # same with 15% 500s, 30% lost write responses, 5% 429s
python -m eval.build_adversarial                            # regenerates the two sets below
python -m eval.run_eval --data eval/adversarial.jsonl       # 60 hard cases, pass rate per category
python -m eval.run_eval --data eval/holdout.jsonl           # 25 cases never used for tuning
python -m eval.live_eval --base https://<app> --key <tms key> --limit 10   # same, against the deployed app + real TMS
```

All of these run in GitHub Actions on every push ([.github/workflows/ci.yml](.github/workflows/ci.yml)). Every bug found becomes a `regression` case in `eval/build_adversarial.py`.

| Set | Rules only |
|---|---|
| 300 samples | 300/300 (also under `--chaos`, zero double writes) |
| Adversarial (60) | 60/60 after fixes |
| Held-out (25) | 22/25 on first run (88%); the 3 misses were fixed afterwards, so this set is no longer blind |

Cost per rescued shipment: **₹0** with rules only. With the Gemini free tier it is still ₹0 within the free quota.

## Optional LLM (free Gemini key)

Set `LLM_PROVIDER=gemini` and `LLM_API_KEY=<AI Studio key>`. The rules still run first on every message; Gemini is asked only when the rules are unsure (unknown text, conflicting intents, an unclear answer to a yes/no question, long free-form messages). It sees PII-masked text only and its JSON is validated before use. If the quota runs out, the agent keeps working on rules.

## Test hooks (enabled with `EVAL_HOOKS_ENABLED=true`)

```
POST /api/eval/conversations                {"awb", "tms_api_key"}  → {"conversation_id", "messages": [{"text"}]}
POST /api/eval/conversations/{id}/messages  {"text"}                → {"messages": [{"text"}]}   (after any TMS write-back)
```

## Deploy on Railway

1. New project → Deploy from GitHub repo → this repo (the `Dockerfile` is used).
2. Optional: add a Postgres database; Railway sets `DATABASE_URL`. Without it, SQLite is used (reset on redeploy).
3. Variables: `TMS_API_KEY`, `EVAL_HOOKS_ENABLED=true`, optionally `OPS_TOKEN`, `POLLER_ENABLED=true`.
4. Settings → Networking → Generate domain. Health check: `/health`.

## Configuration

See [.env.example](.env.example). Brand tone, allowed actions and languages live in [config/brands.yaml](config/brands.yaml).

## Repository layout

```
app/
  main.py            HTTP API: eval hooks, chat, ops console, webhook
  orchestrator.py    conversation lifecycle, ledger, timeline, reminders, poller
  tms/client.py      resilient TMS client      tms/fake.py  in-memory TMS with fault injection
  agent/             nlu.py · engine.py · templates.py · dates.py · ctx.py
  safety.py          PII masking, no-promise guard
  llm.py             optional LLM fallback (gemini | groq | anthropic)
  metrics.py         contacted, resolved, rescued %, time to resolve, cost per rescue
  static/            ops.html (console) · chat.html (customer chat)
config/brands.yaml   per-brand config
data/                pilot pack (brief, transcript, 2,000 NDRs, 300 conversations)
docs/                discovery.md · walkthrough.md
eval/run_eval.py     eval harness
tests/               pytest suite
```
