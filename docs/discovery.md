# Dellivery | NDR rescue pilot discovery
**Prepared for Ritu Malhotra, Last-Mile Operations · 23 December 2026**

## Situation and stakeholders
18% of COD shipments fail the first attempt. A 40-person desk calls from a spreadsheet, reaching only ~35% of customers, often after the courier marks return. RTO costs ₹150–200 each; brands are leaving. The bottleneck is not just communication: customers need corrected delivery instructions to reach the courier reliably.

| Stakeholder | Need / acceptance |
|---|---|
| Ritu, ops head | Reduce RTO and manual effort; show verified recovery, exceptions and transparent costs. |
| Fatima, desk lead | One multilingual queue with transcript, chronological audit, takeover, no duplicate customer contact. |
| Karan, TMS engineer | Poll despite webhook loss; ≤30 requests/min/key; identical idempotency key on retries, no double booking. |
| Customer | Convenient native-language chat, clear confirmation, serviceable address, respectful refusal and STOP. |
| Brand / finance | No discounts/refunds/free-delivery promises; action and cost visibility; justify >₹10 per rescue. |
| Courier | Exactly one valid re-attempt instruction, no conflicting bookings. |

## Pilot workflow
Poll the open NDR feed every two minutes, paginate 50 per page, deduplicate on tenant + NDR. Open reason-specific web chat (outreach event), detect language, collect missing facts, validate against policy and TMS, ask for explicit confirmation. Persist intent + durable action key before dispatch. Retry/reconcile uncertain writes with the same key. Show verified results and exceptions in the desk; one reminder then escalate unanswered cases. Customer STOP suppresses all future contact for that tenant/customer and triggers TMS opt-out.

**Scope:** English/Hinglish/Hindi/Tamil; schedule today through +3 days except Sunday (IST); morning/afternoon/evening; corrected address/landmark/pincode; COD→prepaid request (TMS sends link); confirmed return; opt-out; human takeover; audit and metrics. Pilot web chat, not actual WhatsApp integration. Configurable brand action restrictions. Shared single-worker application with encrypted operational records.

**Non-scope:** final delivery tracking without confirmed delivery events, refunds/discounts, processing money, courier assignment, real WhatsApp consent/delivery receipts, voice calling, nationwide high-availability production, historical reconciliation across unrelated TMS tenants. Changes after an already verified action go to operations; do not silently book a second attempt.

## Success and first-week monitoring
| Metric | Definition / target |
|---|---|
| First outreach | NDR attempted_at → first message; target ≤30 min for fresh events (historical sandbox backlog excluded from SLA claim). |
| RTO rate | Verified returned shipments / eligible pilot shipments; 31% baseline → <24% after four weeks (requires delivery outcomes). |
| Re-attempt success | Delivered on re-attempt / actual re-attempted shipments; >70% in four weeks (not equivalent to scheduled). |
| Resolution time | NDR ingestion → verified resolution; median <2 hours; monitor also attempted_at-to-resolution. |
| Reply / recovery | Replied / contacted; verified re-attempt/address/prepaid actions / ingested NDRs. |
| Costs | Actual variable costs / verified recovery actions; finance review >₹10. |

Week 1: start with one or two consenting pilot brands and 100–200 fresh NDRs; compare matched manual cohort by reason, city and attempt number. Daily review wrong outcomes, duplicate TMS timeline events (target zero), pincode rejects, opt-outs, escalations, rate-limit utilization, retry age, first outreach SLA and median resolution. Inspect a sample of native-script conversations with desk leads. Pause automatic writes immediately on duplicate booking or systemic validation errors; keep human queue operational. Increase volume only after audit and desk approval.

## Risks and assumptions
Flaky server/lost responses → persisted stable key and replay; never report success before verifying. Webhook loss → authoritative polling. Backlog and 30/min → progressive pages, bounded retry, measure latency. Unclear language/intent → ask or escalate rather than guess. Invalid dates/pincodes → ask valid alternative, preserve collected details. PII → local-only NLU; encrypted message/action data, no raw logs, no customer details in public repo. Opt-out → durable suppression and write retry. Human takeover → lock by customer and stop reminders/AI. Real rollout requires channel delivery receipts, data retention approval, role-based ops authentication, audited consent and final-delivery feed.
