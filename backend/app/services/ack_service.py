"""Automatic acknowledgments: a fixed, per-product thank-you with the ticket's reference number, sent once, without a model.

It is deterministic. The text comes from the product's template for the request category, and only a template the owner wrote (or the one AiNanBan
starts with) is ever used. A request with no template gets no acknowledgment. Nothing promises that a feature will be built.

Each product has a mode, set by the owner:
- off: the acknowledgment is prepared and kept, not sent (the default);
- simulated: it is recorded as sent without contacting anyone, so the whole flow can be seen and tested;
- live: it is sent from the support mailbox. Live needs the owner's approval (a person's decision on an "enable automatic acknowledgments" request), and the
  mailbox must be connected.
Once per ticket, ever (the table allows one row per ticket). Never to an automated sender, never to a support address, and at most three a day to one address,
so two auto-responders cannot answer each other forever. A failure keeps its stage and the provider's own answer; a send that was interrupted is
marked failed with a note that it may have gone out, and is not retried by itself.
"""
import json
import re
import sqlite3

from app.connectors import mail
from app.core import config, policy
from app.core.errors import Forbidden, Invalid, NotFound
from app.core.util import now, ticket_key
from app.services import activity_service, approval_service, org_service, product_service

AUTOMATED_SENDER = re.compile(r"^(no[-_.]?reply|do[-_.]?not[-_.]?reply|mailer-daemon|postmaster|bounce|noreply|notifications?|auto)", re.I)
AUTOMATED_SUBJECT = re.compile(r"^\s*(auto(matic)? ?reply|auto-reply|out of office|undeliverable|delivery status|returned mail)", re.I)
PER_ADDRESS_PER_DAY = 3
MODES = ("off", "simulated", "live")


def mode(product: dict) -> str:
    return product["settings"].get("ack_mode", "off") if product["settings"].get("ack_mode") in MODES else "off"


PROMISE = re.compile(r"\b(will be (built|added|released|implemented|fixed|resolved|shipped|ready)|we(?:'ll| will) (add|build|release|implement|fix|ship|resolve|look into|get back)|coming soon|in the next (release|version|update)|"
                     r"on our roadmap|scheduled for|guarantee[ds]?|promise[ds]?|by (?:the end of|next|monday|tuesday|wednesday|thursday|friday)|within \d+ (?:hours?|days?|weeks?)|eta\b)", re.I)

STATE_LABEL = {"prepared": "Prepared, not sent", "queued": "Queued", "attempted": "A send was started", "sent": "Accepted by the mail provider (not necessarily delivered)",
               "failed": "Failed; it can be tried again", "uncertain": "Outcome unknown: it may or may not have gone out, and it is not tried again by itself", "delivered": "Delivered"}


def _view(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["key"] = ticket_key(d["ticket_id"])
    d["state_label"] = STATE_LABEL[d["state"]]
    return d


def get(con: sqlite3.Connection, ticket_id: int) -> dict | None:
    row = con.execute("SELECT * FROM acknowledgments WHERE ticket_id=?", (ticket_id,)).fetchone()
    return _view(row) if row else None


def list_for_product(con: sqlite3.Connection, pid: str, limit: int = 50) -> list[dict]:
    return [_view(r) for r in con.execute("SELECT * FROM acknowledgments WHERE product_id=? ORDER BY id DESC LIMIT ?", (pid, limit))]


# --- templates ------------------------------------------------------------------------------------------------------

def templates(con: sqlite3.Connection, pid: str) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM ack_templates WHERE product_id=? ORDER BY category", (pid,))]


def set_template(con: sqlite3.Connection, actor: str, pid: str, category: str, subject: str, body: str, enabled: bool = True) -> list[dict]:
    product_service.get(con, pid)
    if category not in policy.TICKET_CATEGORIES:
        raise Invalid(f"Category must be one of: {', '.join(policy.TICKET_CATEGORIES)}.")
    if not subject.strip() or not body.strip() or len(body) > 4000:
        raise Invalid("A template needs a subject and a body of up to 4,000 characters.")
    if PROMISE.search(f"{subject}\n{body}"):
        raise Invalid("An acknowledgment must not promise a feature, a fix, a release or a date. Say it was received and will be reviewed.")
    con.execute("""INSERT INTO ack_templates(product_id,category,subject,body,enabled) VALUES(?,?,?,?,?)
                   ON CONFLICT(product_id,category) DO UPDATE SET subject=excluded.subject, body=excluded.body, enabled=excluded.enabled""", (pid, category, subject.strip()[:200], body.strip(), 1 if enabled else 0))
    activity_service.record(con, actor, "ack_template", "product", pid, f"{org_service.get_person(con, actor)['name']} saved the {policy.TICKET_CATEGORIES[category]} acknowledgment template.")
    return templates(con, pid)


def _render(text: str, reference: str, product: dict) -> str:
    return text.replace("{reference}", reference).replace("{product}", product["name"])


# --- the owner's decisions ----------------------------------------------------------------------------------------------

def set_mode(con: sqlite3.Connection, actor: str, pid: str, new: str) -> dict:
    """off and simulated are changed freely. live needs a person's approved request, used once: see request_live and enable_live."""
    p = product_service.get(con, pid)
    if new not in MODES:
        raise Invalid("Choose off, simulated or live.")
    if new == "live":
        raise Forbidden("Live acknowledgments need the owner's approval. Request it, and enable it once a person has approved it.")
    settings = {**p["settings"], "ack_mode": new}
    con.execute("UPDATE products SET settings=?, auto_ack=0 WHERE id=?", (json.dumps(settings), pid))
    activity_service.record(con, actor, "ack_mode", "product", pid, f"Acknowledgments for {p['name']} are now {new}.")
    return product_service.get(con, pid)


def request_live(con: sqlite3.Connection, actor: str, pid: str) -> dict:
    p = product_service.get(con, pid)
    return approval_service.request(con, "enable_auto_acknowledgments", f"Send automatic acknowledgments for {p['name']} from {config.support_address()}",
                                    "Customers who write in will get a fixed thank-you with their reference number, once, without anyone reading it first.", actor, binding={"product": pid})


def enable_live(con: sqlite3.Connection, actor: str, pid: str, approval_id: int) -> dict:
    p = product_service.get(con, pid)
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden("Only a person turns on live acknowledgments.")
    approval_service.consume(con, approval_id, "enable_auto_acknowledgments", binding={"product": pid})
    settings = {**p["settings"], "ack_mode": "live"}
    con.execute("UPDATE products SET settings=?, auto_ack=1 WHERE id=?", (json.dumps(settings), pid))
    activity_service.record(con, actor, "ack_mode", "product", pid, f"{org_service.get_person(con, actor)['name']} turned on live acknowledgments for {p['name']}.")
    return product_service.get(con, pid)


# --- one ticket ---------------------------------------------------------------------------------------------------------

def _skip_reason(con: sqlite3.Connection, ticket: sqlite3.Row, message: dict) -> str:
    to = (ticket["requester"] or "").strip().lower()
    if ticket["review_reason"]:
        return "the message was held for review, so nobody is told anything about it"
    if "@" not in to:
        return "the requester has no email address"
    if message.get("authenticated") is False:
        return "the sender's address could not be verified (the From address can be forged)"
    if AUTOMATED_SENDER.match(to.split("@")[0]) or message.get("auto") or AUTOMATED_SUBJECT.match(message.get("subject", "")):
        return "the sender is automated"
    own = {config.support_address(), *(r["address"] for r in con.execute("SELECT address FROM product_routes"))}
    if to in own:
        return "the sender is one of our own addresses"
    sent = con.execute("SELECT COUNT(*) FROM acknowledgments a JOIN tickets t ON t.id=a.ticket_id WHERE lower(t.requester)=? AND a.created_at>=?", (to, now(-24 * 60))).fetchone()[0]
    if sent >= PER_ADDRESS_PER_DAY:
        return f"{to} already received {PER_ADDRESS_PER_DAY} acknowledgments in the last day"
    return ""


def prepare(con: sqlite3.Connection, tid: int, message: dict | None = None, connector=None) -> dict | None:
    """Make the acknowledgment for a ticket that has just been created, and hand it on according to the product's mode. None when none applies."""
    t = con.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
    if t is None or not t["product_id"] or get(con, tid):
        return None
    p = product_service.get(con, t["product_id"])
    tpl = con.execute("SELECT * FROM ack_templates WHERE product_id=? AND category=? AND enabled=1", (p["id"], t["category"])).fetchone()
    if tpl is None:
        return None
    why = _skip_reason(con, t, message or {})
    if why:
        activity_service.record(con, "system", "ack_skipped", "ticket", tid, f"No acknowledgment was prepared for {ticket_key(tid)}: {why}.")
        return None
    ref = ticket_key(tid)
    cur = con.execute("INSERT INTO acknowledgments(ticket_id,product_id,to_address,subject,body,state,mode,created_at) VALUES(?,?,?,?,?,'prepared',?,?)",
                      (tid, p["id"], t["requester"].lower(), _render(tpl["subject"], ref, p), _render(tpl["body"], ref, p), "live" if mode(p) == "live" else "simulated", now()))
    activity_service.record(con, "system", "ack_prepared", "ticket", tid, f"An acknowledgment for {ref} was prepared ({mode(p)}).")
    if mode(p) == "simulated":
        return deliver(con, cur.lastrowid, connector)
    return _view(con.execute("SELECT * FROM acknowledgments WHERE id=?", (cur.lastrowid,)).fetchone())


def deliver(con: sqlite3.Connection, aid: int, connector=None) -> dict:
    """Send or simulate one acknowledgment. Only one send of it can begin. A simulated one is recorded as sent without contacting anyone."""
    a = con.execute("SELECT * FROM acknowledgments WHERE id=?", (aid,)).fetchone()
    if a is None:
        raise NotFound("There is no acknowledgment with that number.")
    if not con.execute("UPDATE acknowledgments SET state='attempted', claimed_at=?, attempts=attempts+1 WHERE id=? AND state IN ('prepared','queued','failed')", (now(), aid)).rowcount:
        return _view(a)                                                                # already attempted, sent or uncertain: nothing happens a second time
    if a["mode"] == "live" and not con.execute("SELECT auto_ack FROM products WHERE id=?", (a["product_id"],)).fetchone()["auto_ack"]:
        con.execute("UPDATE acknowledgments SET state=?, attempts=attempts-1 WHERE id=?", (a["state"], aid))       # live was turned off: it stays as it was and nothing is sent
        return _view(con.execute("SELECT * FROM acknowledgments WHERE id=?", (aid,)).fetchone())
    if a["mode"] == "simulated":
        con.execute("UPDATE acknowledgments SET state='sent', sent_at=?, provider_id='simulated' WHERE id=?", (now(), aid))
        activity_service.record(con, "system", "ack_sent", "ticket", a["ticket_id"], f"An acknowledgment for {ticket_key(a['ticket_id'])} was recorded as sent (simulated: nothing left Echo).")
        return _view(con.execute("SELECT * FROM acknowledgments WHERE id=?", (aid,)).fetchone())
    con.commit()                                                                       # the claim stands before anything goes out
    try:
        sent = (connector or mail.get_connector()).send({"to": a["to_address"], "subject": a["subject"], "body": a["body"]})
    except mail.MailError as err:
        from app.services import ticket_service
        maybe_sent = not ticket_service.retryable(str(err)) and (err.stage == "network" or err.status in (500, 502, 504) or (err.status is None and err.stage == "send"))
        con.execute("UPDATE acknowledgments SET state=?, error_stage=?, error_code=?, error_detail=? WHERE id=?",
                    ("uncertain" if maybe_sent else "failed", err.stage, f"HTTP {err.status}" if err.status else err.stage, str(err)[:1000], aid))       # uncertain: it may have gone out, so it is never retried by itself
        activity_service.record(con, "system", "ack_failed", "ticket", a["ticket_id"], f"The acknowledgment for {ticket_key(a['ticket_id'])} failed: {err}")
        return _view(con.execute("SELECT * FROM acknowledgments WHERE id=?", (aid,)).fetchone())
    con.execute("UPDATE acknowledgments SET state='sent', sent_at=?, provider_id=?, error_stage='', error_code='', error_detail='' WHERE id=?", (now(), sent.get("provider_id", ""), aid))
    activity_service.record(con, "system", "ack_sent", "ticket", a["ticket_id"], f"An acknowledgment for {ticket_key(a['ticket_id'])} was sent.")
    return _view(con.execute("SELECT * FROM acknowledgments WHERE id=?", (aid,)).fetchone())


def recover_stuck(con: sqlite3.Connection) -> int:
    """A live send that began and never finished may or may not have gone out: it is marked failed, not retried by itself."""
    n = 0
    for r in con.execute("SELECT id FROM acknowledgments WHERE state='attempted' AND mode='live' AND claimed_at<?", (now(-5),)).fetchall():
        con.execute("UPDATE acknowledgments SET state='uncertain', error_stage='interrupted', error_code='interrupted', error_detail=? WHERE id=?",
                    ("The send was interrupted before it finished. It may or may not have gone out: check the mailbox before sending again.", r["id"]))
        n += 1
    return n


def send_prepared(con: sqlite3.Connection, connector=None) -> int:
    """For the worker: send live acknowledgments that are prepared, and retry only a failure that surely did not send."""
    from app.services import ticket_service
    sent = 0
    for r in con.execute("""SELECT a.id, a.state, a.error_detail FROM acknowledgments a JOIN products p ON p.id=a.product_id
                            WHERE a.mode='live' AND p.auto_ack=1 AND a.state IN ('prepared','queued','failed') ORDER BY a.id""").fetchall():
        if r["state"] == "failed" and not ticket_service.retryable(r["error_detail"]):
            continue
        sent += deliver(con, r["id"], connector)["state"] == "sent"
    return sent
