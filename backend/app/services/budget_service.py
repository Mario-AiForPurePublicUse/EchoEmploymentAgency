"""Spending: prices, budgets, and an atomic hold on money before anything paid is dispatched.

Nothing paid happens in this release (no provider is connected and nothing may be bought). This is the control that has to exist before it could: work that costs money is refused
unless a price is known and approved, a budget covers it, and the money is reserved first.

Money is whole numbers of "micro" units (millionths of the currency unit), never floating point, so a sum is exact and a rounding error cannot hide a small overspend.
A price is micro-units per million tokens; the cost of n tokens is n x price / 1,000,000, always rounded UP, so an estimate is never lower than the truth.

- Prices are versioned records (provider, model, unit, currency, rate, the date it takes effect, where it was read, when a person last verified it). A new price is a new
  record; old ones stay, so a past cost can be explained. A price counts only after a person approves it, and only while that verification is recent (PRICE_MAX_AGE_DAYS).
  Unknown, unapproved or stale: the paid work is refused, with the reason.
- Budgets are limits at four levels: one employee, one task, one product, the whole organization, each in one currency, for all time, per day or per month. Work needs at least one
  budget that covers it, and every budget that applies must have room. There is no "unlimited by default".
- `reserve` runs in one write transaction (BEGIN IMMEDIATE), so two jobs that start at the same moment, in different processes, cannot both pass a check that only one of them fits.
  It holds the most the work could cost: every input token estimated high, every output token the model could produce, every tool call.
- `settle` records what the work actually cost, from the usage the provider reported. If it cost more than was held, the overrun is recorded as it is (never hidden or clamped) and
  counts against the budgets. `release` gives back a hold when nothing was dispatched.
- Cost kinds are never mixed up: reserved (the hold), estimated (Echo's own figure, because the provider reported nothing, or the outcome is unknown, so the hold counts in full),
  reported (computed from usage the provider reported), invoiced (a person entered what the provider's invoice says).
- A hold whose work ended without a result is reconciled: never dispatched, it is released; dispatched with an unknown outcome, it stays counted in full until a person reconciles.
Residual risk, stated plainly: a provider can bill differently from its published price, usage can be reported late, and prices change without notice. Estimates are conservative and
the pricing check expires, but only an invoice settles what was really charged.
"""
import json
import math
import sqlite3
from datetime import datetime, timezone

from app.core import policy
from app.core.errors import Failure, Forbidden, Invalid, NotFound
from app.core.util import now
from app.services import activity_service, org_service

PRICE_MAX_AGE_DAYS = 90
LOCAL_PROVIDERS = ("mock", "llama.cpp", "ollama", "openai-compatible", "mobile-bridge")       # run on computers the owner controls: no per-token charge
SCOPES = ("employee", "task", "product", "organization")
PERIODS = ("total", "day", "month")


def is_paid(provider: str) -> bool:
    """Anything that is not known to be local is treated as paid. A new kind of provider has to be listed as local on purpose."""
    return bool(provider) and provider not in LOCAL_PROVIDERS


def cost(tokens: int, price_micro_per_million: int) -> int:
    return math.ceil(max(0, tokens) * price_micro_per_million / 1_000_000)


def _human(con: sqlite3.Connection, actor: str, what: str) -> None:
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden(f"Only a person can {what}. An employee cannot set or approve its own spending limits or prices.")


def _write(con: sqlite3.Connection) -> None:
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")


# --- prices ----------------------------------------------------------------------------------------------------------

def add_price(con: sqlite3.Connection, actor: str, *, provider: str, model: str, currency: str, input_micro: int, output_micro: int, effective_from: str, source: str,
              cached_input_micro: int = 0, tool_micro: int = 0, unit: str = "per_million_tokens") -> dict:
    """Record a price. It is not used until a person approves it."""
    _human(con, actor, "record a price")
    if not provider or not model or not source.strip() or not currency.strip():
        raise Invalid("A price needs a provider, a model, a currency and the source it was read from.")
    if unit != "per_million_tokens":
        raise Invalid("Only a price per million tokens is supported.")
    for label, v in (("input", input_micro), ("output", output_micro), ("cached input", cached_input_micro), ("tool", tool_micro)):
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise Invalid(f"The {label} price is a whole number of micro-units, zero or more.")
    try:
        datetime.fromisoformat(effective_from.replace("Z", "+00:00"))
    except ValueError as err:
        raise Invalid("The date the price takes effect is not a valid date.") from err
    cur = con.execute("""INSERT INTO pricing(provider,model,unit,currency,input_micro,output_micro,cached_input_micro,tool_micro,effective_from,source,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                      (provider, model, unit, currency.upper(), input_micro, output_micro, cached_input_micro, tool_micro, effective_from, source.strip(), now()))
    activity_service.record(con, actor, "price_recorded", "pricing", cur.lastrowid, f"{org_service.get_person(con, actor)['name']} recorded a price for {provider} {model} ({currency.upper()}); it is not in use until approved.")
    return get_price(con, cur.lastrowid)


def approve_price(con: sqlite3.Connection, actor: str, pid: int) -> dict:
    """A person says they checked this price against its source just now."""
    _human(con, actor, "approve a price")
    if not con.execute("UPDATE pricing SET approved_by=?, verified_at=? WHERE id=?", (actor, now(), pid)).rowcount:
        raise NotFound("There is no such price record.")
    activity_service.record_decision(con, actor, "pricing", "pricing", pid, "approved", "")
    return get_price(con, pid)


def get_price(con: sqlite3.Connection, pid: int) -> dict:
    row = con.execute("SELECT * FROM pricing WHERE id=?", (pid,)).fetchone()
    if row is None:
        raise NotFound("There is no such price record.")
    return dict(row)


def price_for(con: sqlite3.Connection, provider: str, model: str, currency: str | None = None) -> dict:
    """The price in force now: the newest approved record already in effect, whose verification is recent. Raises Failure(budget, ...) saying exactly which of those is missing."""
    rows = con.execute("SELECT * FROM pricing WHERE provider=? AND model=? AND effective_from<=? ORDER BY effective_from DESC, id DESC", (provider, model, now())).fetchall()
    rows = [r for r in rows if not currency or r["currency"] == currency.upper()]
    if not rows:
        raise Failure("budget", "pricing_unknown", f"There is no price on record for {provider} {model}, so paid work with it is refused.", 409)
    for r in rows:
        if r["approved_by"]:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(r["verified_at"].replace("Z", "+00:00"))).days
            if age > PRICE_MAX_AGE_DAYS:
                raise Failure("budget", "pricing_stale", f"The price for {provider} {model} was last verified {age} days ago (the limit is {PRICE_MAX_AGE_DAYS}). Check it and approve it again.", 409)
            return dict(r)
    raise Failure("budget", "pricing_unapproved", f"The price recorded for {provider} {model} has not been approved by a person, so paid work with it is refused.", 409)


# --- budgets ---------------------------------------------------------------------------------------------------------

def set_budget(con: sqlite3.Connection, actor: str, *, scope: str, scope_id: str, currency: str, limit_micro: int, period: str = "total") -> dict:
    _human(con, actor, "set a budget")
    if scope not in SCOPES or period not in PERIODS:
        raise Invalid(f"A budget is for one of: {', '.join(SCOPES)}, over: {', '.join(PERIODS)}.")
    if scope == "organization":
        scope_id = ""
    elif not str(scope_id).strip():
        raise Invalid(f"A {scope} budget says which {scope} it is for.")
    if not isinstance(limit_micro, int) or isinstance(limit_micro, bool) or limit_micro < 0:
        raise Invalid("A limit is a whole number of micro-units, zero or more.")
    con.execute("UPDATE budgets SET active=0 WHERE scope=? AND scope_id=? AND currency=? AND period=? AND active=1", (scope, str(scope_id), currency.upper(), period))      # a new limit replaces the old one
    cur = con.execute("INSERT INTO budgets(scope,scope_id,currency,limit_micro,period,created_by,created_at) VALUES(?,?,?,?,?,?,?)", (scope, str(scope_id), currency.upper(), limit_micro, period, actor, now()))
    activity_service.record(con, actor, "budget_set", "budget", cur.lastrowid, f"{org_service.get_person(con, actor)['name']} set a {period} {scope} budget{(' for ' + str(scope_id)) if scope_id else ''}: {limit_micro / 1_000_000:.2f} {currency.upper()}.")
    return dict(con.execute("SELECT * FROM budgets WHERE id=?", (cur.lastrowid,)).fetchone())


def _since(period: str) -> str:
    n = datetime.now(timezone.utc)
    return {"total": "0000-01-01T00:00:00Z", "day": n.strftime("%Y-%m-%dT00:00:00Z"), "month": n.strftime("%Y-%m-01T00:00:00Z")}[period]


_FIELD = {"employee": "employee_id", "task": "task_id", "product": "product_id"}


def used(con: sqlite3.Connection, b: sqlite3.Row) -> int:
    """What a budget has spent or is holding: settled work counts at its settled cost, open holds at their held amount, released holds not at all."""
    where, args = "currency=? AND created_at>=? AND state IN ('reserved','settled')", [b["currency"], _since(b["period"])]
    if b["scope"] != "organization":
        where, args = where + f" AND {_FIELD[b['scope']]}=?", args + [b["scope_id"]]
    row = con.execute(f"SELECT COALESCE(SUM(CASE WHEN state='settled' THEN settled_micro ELSE reserved_micro END),0) FROM budget_reservations WHERE {where}", args).fetchone()
    return row[0]


def _applicable(con: sqlite3.Connection, currency: str, employee_id: str, task_id: int | None, product_id: str | None) -> list[sqlite3.Row]:
    out = []
    for b in con.execute("SELECT * FROM budgets WHERE active=1 AND currency=?", (currency,)):
        if (b["scope"] == "organization" or (b["scope"] == "employee" and b["scope_id"] == employee_id) or (b["scope"] == "task" and task_id is not None and b["scope_id"] == str(task_id)) or
                (b["scope"] == "product" and product_id and b["scope_id"] == product_id)):
            out.append(b)
    return out


# --- reserving, settling, releasing ------------------------------------------------------------------------------------

def reserve(con: sqlite3.Connection, *, employee_id: str, provider: str, model: str, input_tokens: int, max_output_tokens: int, tool_calls: int = 0, currency: str = "USD",
            job_id: int | None = None, task_id: int | None = None, product_id: str | None = None) -> dict:
    """Hold the most this work could cost, or refuse. Atomic across processes. Returns the reservation; pass its id to `settle` or `release`."""
    if not is_paid(provider):
        raise Invalid(f"{provider} runs on a computer the owner controls and is not charged per token, so there is nothing to reserve. Paid work is never started by switching a local employee to a paid provider.")
    _write(con)
    price = price_for(con, provider, model, currency)
    held = cost(input_tokens, price["input_micro"]) + cost(max_output_tokens, price["output_micro"]) + max(0, tool_calls) * price["tool_micro"]
    budgets = _applicable(con, price["currency"], employee_id, task_id, product_id)
    if not budgets:
        raise Failure("budget", "no_budget", f"No {price['currency']} budget covers this work (employee, task, product or organization), so paid work is refused. A person sets one first.", 409)
    for b in budgets:
        spent = used(con, b)
        if spent + held > b["limit_micro"]:
            raise Failure("budget", "budget_exceeded", f"The {b['period']} {b['scope']} budget{(' for ' + b['scope_id']) if b['scope_id'] else ''} has {max(0, b['limit_micro'] - spent) / 1e6:.6f} {b['currency']} left "
                          f"and this work could cost {held / 1e6:.6f}.", 402)
    cur = con.execute("""INSERT INTO budget_reservations(job_id,employee_id,product_id,task_id,provider,model,currency,reserved_micro,budget_ids,pricing_id,created_at)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (job_id, employee_id, product_id, task_id, provider, model, price["currency"], held, json.dumps([b["id"] for b in budgets]), price["id"], now()))
    con.commit()                                       # the hold is final before the paid call is made: a crash after this leaves the money held, never spent unseen
    return reservation(con, cur.lastrowid)


def reservation(con: sqlite3.Connection, rid: int) -> dict:
    row = con.execute("SELECT * FROM budget_reservations WHERE id=?", (rid,)).fetchone()
    if row is None:
        raise NotFound("There is no such reservation.")
    return dict(row)


def settle(con: sqlite3.Connection, rid: int, *, input_tokens: int, output_tokens: int, cached_input_tokens: int = 0, tool_calls: int = 0, kind: str = "reported") -> dict:
    """What the work really cost, from the usage that was reported. Cached input tokens are priced at the cached rate. An overrun is recorded as it is."""
    if kind not in ("estimated", "reported"):
        raise Invalid("Settled usage is estimated or reported. Only a person records an invoiced amount.")
    _write(con)
    r = reservation(con, rid)
    if r["state"] != "reserved":
        raise Failure("budget", "not_open", f"Reservation {rid} is already {r['state']}.", 409)
    price = get_price(con, r["pricing_id"])
    actual = cost(max(0, input_tokens - cached_input_tokens), price["input_micro"]) + cost(cached_input_tokens, price["cached_input_micro"] or price["input_micro"]) + \
        cost(output_tokens, price["output_micro"]) + max(0, tool_calls) * price["tool_micro"]
    note = f"cost {actual} micro-units against a hold of {r['reserved_micro']}" + (f"; OVERRAN the hold by {actual - r['reserved_micro']}" if actual > r["reserved_micro"] else "")
    con.execute("UPDATE budget_reservations SET state='settled', settled_micro=?, cost_kind=?, settled_at=?, note=? WHERE id=?", (actual, kind, now(), note, rid))
    if actual > r["reserved_micro"]:
        activity_service.record(con, "system", "budget_overrun", "reservation", rid, f"A paid call cost more than the hold: {note}.")
    return reservation(con, rid)


def settle_unknown(con: sqlite3.Connection, rid: int, why: str) -> dict:
    """The call may have been dispatched and its outcome is not known: the whole hold counts as spent, as an estimate, until a person reconciles it."""
    _write(con)
    r = reservation(con, rid)
    if r["state"] != "reserved":
        return r
    con.execute("UPDATE budget_reservations SET state='settled', settled_micro=reserved_micro, cost_kind='estimated', settled_at=?, note=? WHERE id=?",
                (now(), f"Outcome unknown, counted in full until reconciled: {why}"[:500], rid))
    return reservation(con, rid)


def release(con: sqlite3.Connection, rid: int, note: str) -> dict:
    """Nothing was dispatched: the hold is given back."""
    _write(con)
    r = reservation(con, rid)
    if r["state"] != "reserved":
        return r
    con.execute("UPDATE budget_reservations SET state='released', settled_at=?, note=? WHERE id=?", (now(), note[:500], rid))
    return reservation(con, rid)


def record_invoice(con: sqlite3.Connection, actor: str, rid: int, amount_micro: int, note: str) -> dict:
    """A person enters what the provider's invoice says this call cost. It replaces the estimate or report, and is the only figure called invoiced."""
    _human(con, actor, "record an invoiced amount")
    r = reservation(con, rid)
    if r["state"] == "released" or not isinstance(amount_micro, int) or amount_micro < 0 or not note.strip():
        raise Invalid("Give the invoiced amount (micro-units, zero or more) and where it comes from. A released hold was never spent.")
    con.execute("UPDATE budget_reservations SET state='settled', settled_micro=?, cost_kind='invoiced', settled_at=?, note=? WHERE id=?", (amount_micro, now(), f"Invoiced: {note}"[:500], rid))
    activity_service.record_decision(con, actor, "invoice", "reservation", rid, f"{amount_micro}", note)
    return reservation(con, rid)


def reconcile(con: sqlite3.Connection) -> dict:
    """Settle the holds whose work has ended without reporting. Work that never started gives its hold back; work that may have been dispatched stays counted in full (estimated).
    The emergency stop and a worker that died both end up here."""
    _write(con)
    released, held_in_full = 0, 0
    for r in con.execute("""SELECT b.id, b.job_id, j.state, j.attempts FROM budget_reservations b JOIN jobs j ON j.id=b.job_id WHERE b.state='reserved'
                            AND j.state IN ('cancelled','failed','dead','uncertain','succeeded')""").fetchall():
        if r["state"] in ("cancelled", "failed", "dead") and r["attempts"] == 0:
            release(con, r["id"], f"The job ended ({r['state']}) before it ran, so nothing was dispatched.")
            released += 1
        else:
            settle_unknown(con, r["id"], f"the job ended {r['state']} after {r['attempts']} attempt(s) without reporting its cost")
            held_in_full += 1
    return {"released": released, "held_in_full": held_in_full}


def summary(con: sqlite3.Connection) -> dict:
    """What the Costs screen shows. Every figure says its kind; none is a total of different kinds."""
    kinds = {k: 0 for k in ("reserved", "estimated", "reported", "invoiced")}
    for r in con.execute("SELECT state, cost_kind, reserved_micro, settled_micro, currency FROM budget_reservations WHERE state<>'released'"):
        kinds["reserved" if r["state"] == "reserved" else r["cost_kind"]] += r["reserved_micro"] if r["state"] == "reserved" else (r["settled_micro"] or 0)
    budgets = [{**dict(b), "used_micro": used(con, b)} for b in con.execute("SELECT * FROM budgets WHERE active=1 ORDER BY scope, scope_id")]
    prices = [dict(p) for p in con.execute("SELECT * FROM pricing ORDER BY provider, model, effective_from DESC")]
    unpriced = sorted({(r["provider"], r["model"]) for r in con.execute("SELECT DISTINCT e.provider AS provider, p.model_id AS model FROM employees e JOIN people p ON p.id=e.person_id WHERE e.provider<>''")
                       if is_paid(r["provider"]) and not any(x["provider"] == r["provider"] and x["model"] == r["model"] and x["approved_by"] for x in prices)})
    return {"kinds_micro": kinds, "budgets": budgets, "prices": prices, "open_reservations": con.execute("SELECT COUNT(*) FROM budget_reservations WHERE state='reserved'").fetchone()[0],
            "paid_employees_without_an_approved_price": [{"provider": p, "model": m} for p, m in unpriced], "note": "No real spending has happened: every provider in use is local or a test double."
            if not con.execute("SELECT 1 FROM budget_reservations WHERE state<>'released' LIMIT 1").fetchone() else ""}
