# Discovery note: Dellivery NDR Rescue pilot

*Forward deployed engineer, 5-day placement. Sources: client brief (Ritu Malhotra, Head of Last-Mile Ops), kick-off call (Ritu, Karan from TMS, Fatima from the NDR desk), 2,000 seeded NDRs, 300 sample conversations, the TMS sandbox.*

## 1. Users

| User | What they need from us |
|---|---|
| **COD customer** (north India: Hinglish in Roman script; UP/Bihar older customers: Hindi script; Tamil Nadu: Tamil) | A quick, polite message in their language that fixes the delivery without a phone call. A way to say STOP. |
| **NDR desk agent** (40 people, Gurugram, lead: Fatima) | One screen with every conversation, filters, the ability to jump into any chat, and a queue of the cases the bot couldn't close. |
| **Ops head** (Ritu) | Rescued %, RTO trend, time to resolve, and cost per rescued shipment (finance's line is INR 10). |
| **TMS team** (Karan) | A client that respects 30 req/min, survives 500s, never double-books a re-attempt. |
| **Brands** | No promises of refunds, discounts or free delivery made in their name. |
| **Legal** | No phone numbers or addresses in third-party AI prompts or logs. STOP is final. |

## 2. Today's process

1. Courier fails a COD delivery and marks an NDR in the TMS (18% of COD first attempts).
2. NDRs land in a spreadsheet. Desk agents call customers by hand.
3. They reach about **35%**, usually after the courier has already marked the shipment for return.
4. Outcomes are typed back into the TMS manually. Some re-attempts get double-booked by retries (a vendor did this last quarter).
5. Every RTO costs the brand INR 150 to 200 in two-way freight. Pilot brands run at **31% RTO**.

## 3. What we are building (the pilot)

NDR feed (poll, webhook as fast path) → orchestrator → WhatsApp-style chat in the customer's language → structured outcome, read back and confirmed → idempotent TMS write-back → per-shipment timeline → ops console with takeover and metrics.

Outcomes the agent can reach: **re-attempt** (date today to +3 days IST, no Sundays, morning/afternoon/evening), **address update** (house number, landmark, 6-digit pincode checked against the serviceability endpoint), **switch to prepaid** (TMS sends the link), **RTO confirmed** (refused / not ordered, after confirmation), **opt-out** (STOP), **polite close** (abuse), **hand-off to desk** (no reply after one reminder, asks for a human, can't be understood, TMS down).

## 4. Success metrics

| Metric | Baseline | 4-week target | How we measure |
|---|---|---|---|
| RTO rate, pilot brands | 31% | **< 24%** | TMS shipment status over all pilot NDRs (control: non-pilot brands same weeks) |
| Re-attempt success | not tracked | **> 70%** | Delivered on the re-attempt we booked / re-attempts booked |
| Contact rate within 30 min | ~35% reached, late | **100% messaged ≤ 30 min** | NDR attempted_at → first message (timeline) |
| Median time to resolve | days | **< 2 h** | first message → outcome written (timeline) |
| Rescued % | n/a | track | conversations ending in re-attempt / address / prepaid ÷ contacted |
| Cost per rescued shipment | desk cost | **< INR 10** | (LLM tokens + message fees) ÷ rescued. Rules-first agent: INR 0 LLM cost today. |
| Wrong write-backs | n/a | **0 double bookings** | ledger + TMS timeline audit (duplicate REATTEMPT_SCHEDULED per AWB) |

## 5. Scope and non-scope

**In scope (5 days):** NDR ingestion (polling with pagination, webhook), conversation agent for the 5 failure reasons in English, Hinglish, Hindi and Tamil script, confirmation before every write, idempotent write-back with a ledger, per-shipment timeline, one reminder then hand-off, ops console (live list, filters, conversation view, takeover, metrics), PII masking, no-promise guard, STOP, per-brand config, eval harness on the 300 samples.

**Not in scope:** real WhatsApp Business API (needs Meta approval and template messages; we ship a web chat with the same shape), payments (the TMS sends the link), courier routing, refunds/returns processing, a production auth system for the console (single shared password), real phone calls (a free Twilio trial can't play our own menu, so the voice bonus is a keypad call answered on a browser call page; the same menu is ready as Twilio TwiML for a paid account).

## 6. Key decisions and trade-offs

- **Rules first, LLM optional.** Templated deterministic NLU and replies cover all 300 samples (100% outcome accuracy in `eval/`), cost INR 0, and keep PII on our servers. An LLM (Gemini/Groq/Claude) is a switchable fallback only for messages the rules can't classify, and only sees masked text. Trade-off: less natural phrasing; mitigated by reviewed templates per language.
- **Confirm before write.** One extra turn per conversation, in exchange for no wrong re-attempts.
- **Ledger + Idempotency-Key + read-back.** A write's outcome is never guessed: on a 5xx or timeout we read the shipment back before retrying with the same key.
- **No silent date fixing.** A Sunday or out-of-window date becomes a suggestion the customer must confirm.

## 7. Risks

| Risk | Mitigation |
|---|---|
| Double re-attempt from retries / lost responses | Deterministic Idempotency-Key, write ledger, read-back verification, chaos tests (90% lost responses → exactly one write) |
| TMS rate limit (30/min) and 500s | Per-key sliding-window limiter, Retry-After, exponential backoff with jitter, pincode cache |
| Wrong outcome from misunderstanding (e.g. "stop wasting my time" ≠ STOP) | Read-back confirmation; abuse checked before opt-out phrases; unknown ×3 → desk |
| PII leak to AI vendors / logs | Masking filter on all logs; LLM sees strict-masked text only; addresses parsed by rules |
| False promises (discounts) | Output guard on every reply, templates reviewed; LLM never writes customer-facing text |
| Customer says "not ordered" but a family member ordered | Agent mentions it once, then returns the order if they insist (Ritu: "don't fight") |
| Spam / opt-out breach | STOP calls the TMS opt-out, blocks the phone for future NDRs, one reminder max |
| Webhook drops events | Polling is the source of truth; webhook is deduped against it |
