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

The LLM is **optional**: with no `LLM_API_KEY` the agent runs on rules only. Note that a key turns Gemini on even if `LLM_PROVIDER=none`; leave the key out to keep it off. With a key it is only asked to classify messages the rules couldn't, and only sees strict-masked text.

### Assumptions (to confirm with the client)

- The support number **1800-123-4567** is a placeholder we made up. Put each brand's real number in `config/brands.yaml` (`ops_contact`) or `OPS_CONTACT`.
- The brief names the slots but not their hours. We assumed morning 9am-12pm, afternoon 12pm-4pm and evening 4pm-8pm, bookable until one hour before the slot ends (`app/agent/dates.py`).
- The sandbox gives every NDR the same phone, so demo and eval chats scope STOP per shipment. Production scopes it per phone.

## Run locally (do this before every deploy)

```bash
make dev      # or ./scripts/dev.sh : creates .venv and .env on first run, then serves http://localhost:8000 with auto-reload
make check    # or ./scripts/check.sh : same tests and evals as CI, offline, no keys needed
```

Put your TMS sandbox key in `.env` (`TMS_API_KEY=...`). Get one with
`curl -X POST https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants -H 'Content-Type: application/json' -d '{"name":"me"}'`.
Open http://localhost:8000/ops, press "New demo NDR", then "Create and open chat" to chat as a customer. Code edits reload instantly.

**Workflow:** work on the `dev` branch. Railway deploys only from `main`, so nothing goes live until `dev` is merged into `main`
(after `make check` passes locally and CI is green).

## Guardrails, tests and evals

**Guardrails (in code, whatever proposed the outcome):**
- Dates must be today to +3 days IST and not Sunday, and a rejected day or time ("not tomorrow", "kal subah nahi", "நாளை வேண்டாம்") is never booked.
- Before any write the shipment is read from the TMS: a shipment already booked, returning (RTO) or opted out is never written again, so two conversations can't double-book one AWB (`app/agent/ctx.py`).
- Pincodes must be 6 digits, in the same region as the shipment (India Post circle, `app/agent/pincodes.py`) and serviceable. If the check fails, the address is not saved (fails closed).
- Address lines are cleaned: chatty sentences ("the house number is wrong", "bhaiya address hai") and "yes" never land in the TMS.
- Only the brand's allowed actions are offered (`config/brands.yaml`, e.g. `Demo COD-only`).
- The customer must confirm the read-back before any write. TMS rejections are reported with the TMS's own reason.
- STOP in any form ("please stop", "no more messages", "message mat bhejo", "அனுப்பாதீர்கள்") opts out at once; opt-outs are also re-read from the TMS before the first message, so they survive a database reset.
- "Wrong number" never returns the parcel; "the courier never came" books a re-attempt and flags a courier dispute; "is this a scam?" gets a verifiable answer, not a close.
- STOP, abuse, discount and address handling are decided by rules and can't be overridden by the LLM; LLM output must match a strict JSON schema; PII is masked first.
- Every reply, including desk replies, passes a no-promise check (refund, discount, cashback, waived fees, in English, Hindi and Tamil).
- The same reply three times in a row, or three misunderstandings, hands the chat to the desk; while waiting, every customer message gets a holding reply.

```bash
source .venv/bin/activate                                   # the commands below need the venv that dev.sh made
bash scripts/check.sh                                       # everything below, as CI runs it
pytest -q                                                   # 122 tests: TMS faults, agent flows, guards, ops actions, API hooks
python -m eval.run_eval                                     # 300 sample conversations
python -m eval.run_eval --chaos                             # same with 15% 500s, 30% lost write responses, 5% 429s
python -m eval.build_adversarial && python -m eval.build_novel   # regenerate the sets below
python -m eval.run_eval --data eval/adversarial.jsonl       # hard cases + every bug found so far, pass rate per category
python -m eval.run_eval --data eval/novel2.jsonl            # fresh wording, written without looking at the samples
python -m eval.live_eval --base https://<app> --key <tms key> --limit 10   # against the deployed app + real TMS
```

All of these run in GitHub Actions on every push ([.github/workflows/ci.yml](.github/workflows/ci.yml)). Every bug found becomes a `regression` case in `eval/build_adversarial.py`.

**Honest accuracy.** The 300 samples reuse about 140 distinct customer messages, so 300/300 there overstates things. The sets written from scratch tell the real story; each was scored once, blind, before any fix it prompted:

| Set | First (blind) score | Now (fixed, no longer blind) |
|---|---|---|
| 300 samples | 300/300 | 300/300 (also under `--chaos`, zero double writes) |
| Held-out (25) | 22/25 rules only | 25/25 |
| Novel wording v1 (55) | 36/55 = 65% rules only | 55/55 |
| Novel wording v2 (40), written after the review fixes | 33/40 = 82.5% rules only, 36/40 = 90% with Gemini | 40/40 |

Expect roughly 80-90% on wording nobody has seen, higher with an LLM key set. The next blind set should be written by someone else.

**Red team: AI customers try to break it.** Hand-written cases can't cover everything, so `eval/redteam.py` has free Gemini play customers. They cover 20 situations, from "only available in a month" and "my neighbour will take it" to refund demands, a wrong number, mixed requests, typos, rambling stories and STOP in their own words. Each one is run across the 4 languages, every NDR reason and five moods. Every chat then gets two kinds of check. Hard checks in code look for false promises, any message after STOP, a write without a confirmation, double or conflicting writes, bad dates, silence and loops. An AI judge then reads the whole chat and asks whether each reply actually dealt with what the customer said. Failures go into a report (`eval/reports/redteam-<time>.md`), each with its transcript and a ready-made regression case.

```bash
bash scripts/redteam.sh            # 40 chats, about 25 min on the Gemini free tier (needs LLM_API_KEY in .env)
bash scripts/redteam.sh --n 10 --only far_date,refund_demand   # a quick focused run
```

| Run | Chats passed | Hard-check failures |
|---|---|---|
| Run 1 (before fixes) | 17/40 (42%) | 0 |
| Run 2 (new chats, after fixing run 1) | 24/40 (60%) | 0 |
| Run 3 (new chats and languages, after fixing run 2) | 20/27 (74%), stopped by the free daily quota | 0 |
| Run 4 (new chats, plus a check that every "done" message matches a real TMS save) | 24/40 (60%) | 1 flag, a checker false positive (RT008: the prepaid switch is in the TMS write log) |

The judge is strict: it fails a chat for asking for a landmark that was already given, or for not acknowledging a complaint. No run found a real rule break (a wrong write, a promise, a message after STOP); run 4's one hard-check flag is a checker false positive, since that chat's TMS write log shows the prepaid switch. The run-2 and run-3 failures are fixed too, and every confirmed failure became a reworded `regression` case. Run the red team again with a new `--seed` after each change. The free Gemini tier allows about 500 requests a day (one 40-chat run uses ~350); when the daily quota runs out the run stops early and still writes its report.

**Cost per rescued shipment.** Every message we send is costed at `INR_PER_MESSAGE` (default ₹0.115, Meta's India utility/service rate from Oct 2026, before GST), plus LLM tokens at `LLM_INR_PER_M_*` (₹0 on the Gemini free tier). On the 300 samples that is 906 messages for 183 rescues, about **₹0.57 per rescued shipment** (`python -m eval.run_eval` prints the current figure) (all messages counted, including conversations that weren't rescued), well under the ₹10 the client set.

## Voice bonus: keypad call (free)

When the one reminder goes unanswered, the agent makes **one** keypad call before handing the case to the desk (`VOICE_ENABLED=true`). Customers who said STOP are never called.

- **What the customer hears**, in their language: the brand, the item and a menu. 1 re-delivers, 2 returns, 3 switches to online payment (COD orders), 9 gets a person, 8 stops all messages and calls. They then pick a day and a time by keypad, hear the booking read back, and press 1 to confirm.
- **Same agent, same guardrails.** Each key press becomes words the chat agent already understands ("yes", "evening", "24 Dec", "STOP") and goes through the same engine. Nothing is written before the customer confirms, double-booking protection still applies, and so do the no-refund rule and STOP.
- **Address changes are not taken by keypad.** They go back to chat or to the desk.
- **No customer audio reaches any AI.** The call is keypad only (`VOICE_SPEECH=false`).
- **Free demo:** the call is answered on a browser call page, `/voice/<conversation id>?t=<token>`. It speaks through the browser's built-in voices and shows captions. In the ops console, open a conversation and click **Call (demo)**. If no call is placed, the case still goes to the desk on the normal timer.
- **Real phone calls (optional, paid):** set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM` and `PUBLIC_BASE_URL`, and the same menu is served as TwiML at `/api/voice/<id>/twiml` with Twilio signature checks. A free Twilio trial can't play our own menu on outbound calls (trial calls only use Twilio's template URLs), so this needs an upgraded account. Use `VOICE_TEST_TO` to call only one number while testing.

## Optional LLM (free Gemini key)

Set `LLM_PROVIDER=gemini` and `LLM_API_KEY=<AI Studio key>`. The rules still run first on every message; Gemini is asked only when the rules are unsure (unknown text, conflicting intents, an unclear answer to a yes/no question, long free-form messages). It sees PII-masked text only and its JSON is validated before use. If the quota runs out, the agent keeps working on rules.

## Test hooks (enabled with `EVAL_HOOKS_ENABLED=true`)

```
POST /api/eval/conversations                {"awb", "tms_api_key"}  → {"conversation_id", "messages": [{"text"}]}
POST /api/eval/conversations/{id}/messages  {"text"}                → {"messages": [{"text"}]}   (after any TMS write-back)
```

## Deploy on Railway

Live: https://web-production-00ef3742.up.railway.app (ops console at `/ops`, health at `/health`). Railway deploys the `main` branch.

1. New project → Deploy from GitHub repo → this repo (the `Dockerfile` is used; start command `python -m app.serve`).
2. Add a Postgres database so conversations, opt-outs and the write ledger survive redeploys (Railway sets `DATABASE_URL`). Without it SQLite is used and is reset on every deploy; opt-outs are still re-read from the TMS.
3. Variables: `TMS_API_KEY`, `EVAL_HOOKS_ENABLED=true`, `OPS_TOKEN=<password>` (the console's sign-in password; share `https://<your domain>/ops#password=<password>` to let someone in with one click), `PUBLIC_BASE_URL=https://<your domain>` (registers the TMS webhook with a secret token), optionally `LLM_API_KEY`. The poller is on whenever `TMS_API_KEY` is set (`POLLER_ENABLED=false` to turn it off).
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
