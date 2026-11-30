# Spending: prices, budgets and holds

Version 4.1.0. Code: `backend/app/services/budget_service.py`, `inference_service.py`; tables `pricing`, `budgets`, `budget_reservations`; routes `/api/admin/pricing`, `/budgets`, `/costs`, `/reservations/{id}/invoice`. Tests: `tests/integration/test_budgets.py`.

Nothing paid happens in this release: no paid provider is connected. This is the control that has to exist before any could be.

## Rules

- **Money is whole numbers of micro-units** (millionths of the currency unit). A price is micro-units per million tokens; the cost of n tokens is n x price / 1,000,000, rounded **up**, so an estimate is never lower than the truth.
- **A price is a versioned record**: provider, model, unit, currency, rate for input, output, cached input and tool calls, the date it takes effect, where it was read, when a person last verified it. A change is a new record. A price counts only once a person approves it, and only while that approval is at most 90 days old. Unknown, unapproved and stale prices each refuse paid work with their own reason.
- **Budgets** exist for one employee, one task, one product or the whole organization, in one currency, over all time, a day or a month. A piece of paid work needs at least one budget that covers it and every budget that applies must have room. There is no "unlimited by default".
- **`reserve` holds the most the work could cost** (input tokens estimated high, every output token the model could produce, every tool call) inside one write transaction, so two jobs in different processes cannot both pass a check that only one fits. It commits before the paid call is made: a crash afterwards leaves money held, never spent unseen.
- **`settle` records the real cost** from reported usage, pricing cached tokens at their own rate. An overrun is recorded as it is (never clamped) and counts against the budgets. `release` gives a hold back only when nothing was dispatched. A call that may have been sent and has an unknown outcome is settled in full as an estimate until a person reconciles it.
- **Cost kinds are never mixed**: reserved (the hold), estimated (Echo's own figure), reported (computed from usage the provider reported), invoiced (a person entered what the invoice says).
- **Reconciliation** (run by the emergency stop and by the background worker): a hold whose job ended before it ran is released; one whose job ended after it ran without reporting stays counted in full.
- **A local employee is never charged and is never sent to a paid provider**: `inference_service.invoke` calls only the employee's own provider; a local kind is never reserved; no code path substitutes one for another.

## Residual risk

A provider may bill differently from its published price, report usage late, or change a price without notice. Estimates are conservative and prices expire, but only an invoice settles what was really charged. The first real integration will need its usage fields mapped and its price and budget set by a person.
