# Discovery note: Dellivery NDR Rescue pilot

*Sources: client brief and kick-off call (Ritu, Karan, Fatima), 2,000 seeded NDRs, 300 sample chats, the TMS sandbox.*

**Today:** 18% of COD first attempts fail. Agents call from a spreadsheet and reach about **35%**, often too late; outcomes are typed back by hand and retries have double-booked. Each RTO costs INR 150 to 200; pilot brands run at **31% RTO**.

## 1. Users

| User | What they need |
|---|---|
| **COD customer** (Hinglish, Hindi, Tamil) | A polite message in their language that fixes it, and STOP. |
| **NDR desk** (40 agents, lead Fatima) | Every chat on one screen, takeover, a queue of the rest. |
| **Ops head** (Ritu) | Rescued %, RTO, time to resolve, cost (< INR 10). |
| **TMS team** (Karan) | 30 req/min, survives 500s, never double-books. |
| **Brands, Legal** | No refund or discount promises. No phones or addresses in AI logs. STOP is final. |

## 2. What we built

NDR feed (polling, webhook as fast path) → chat in the customer's language → outcome read back and confirmed → idempotent TMS write → timeline per shipment → ops console with takeover and metrics.

Outcomes: **re-attempt** (today to +3 days, no Sundays, three slots), **address update** (pincode checked), **switch to prepaid**, **return**, **STOP**, **polite close** on abuse, **hand-off to the desk** (no reply after one reminder, asks for a person, not understood, TMS down). Bonus: a keypad voice call after the unanswered reminder.

## 3. Success metrics

| Metric | Baseline | 4-week target | Measured from |
|---|---|---|---|
| RTO rate, pilot brands | 31% | **< 24%** | TMS status vs non-pilot brands |
| Re-attempt success | not tracked | **> 70%** | delivered ÷ re-attempts booked |
| Messaged within 30 min | ~35%, late | **100%** | NDR time → first message |
| Median time to resolve | days | **< 2 h** | first message → outcome |
| Cost per rescue | desk cost | **< INR 10** | (LLM + message fees) ÷ rescued |

## 4. Scope

**In:** ingestion, agent for the 5 NDR reasons in four languages, confirm before every write, idempotent write-back with a ledger, timeline, one reminder then hand-off, ops console, PII masking, no-promise guard, STOP, per-brand config, evals.
**Out:** the real WhatsApp API (needs Meta approval; the web chat has the same shape), payments, routing, refunds, real console auth (one shared password), real phone calls (a free Twilio trial can't play our menu; TwiML is ready).

## 5. Decisions

- **Rules first, LLM optional.** Deterministic understanding and reviewed templates cover the 300 samples, cost INR 0 and keep PII on our servers. A free-tier LLM is used only when the rules are unsure, sees masked text only, and never writes customer-facing text.
- **Confirm, then write once.** Every outcome is read back first. Writes carry an Idempotency-Key and a ledger entry; after a 5xx or timeout we read the shipment back before retrying with the same key, within 30 req/min.

## 6. Assumptions to confirm with the client

- **Support number.** 1800-123-4567 is a placeholder we made up. Each brand's real number goes in `config/brands.yaml`.
- **Slot hours.** The brief names the slots but not the hours. We assumed morning 9am-12pm, afternoon 12pm-4pm, evening 4pm-8pm, bookable until one hour before the slot ends.
- **One phone per sandbox.** The sandbox gives every NDR the same phone, so demo and eval chats scope STOP per shipment; production scopes it per phone.

## 7. Risks and mitigations

- **Double re-attempt** from retries or lost responses: deterministic key, ledger, read-back. Chaos tests with 90% lost responses give exactly one write.
- **Misunderstanding, false promises:** not understood three times goes to the desk; a guard checks every bot and desk reply.
