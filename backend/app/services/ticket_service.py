"""Customer support: one ticket system for email and for the AiNanban API.

A support request can arrive by email (the support mailbox) or through the AiNanban API. Both land in the same tickets,
and neither can create a duplicate: every message is stored under its own ID (the email Message-ID, or api:<assistant>:<request id>)
and an ID is never stored twice. A reply on an existing email thread joins its ticket, found by the [SUP-0001] tag in the subject,
by the Message-ID it replies to, or by the provider's thread ID.

Everything that arrives from outside is untrusted text. It is stored and shown, never obeyed: nothing in this module reads an
instruction out of a message, and no reply is ever sent without a person approving it first.

Feature requests are tickets with a lifecycle (policy.FEATURE_STAGES). Moving into development needs a person's approval, and moving to
released needs a second, separate one. Nothing here runs git, commits, pushes or deploys: a release is recorded after people did it.
"""
import hashlib
import json
import re
import sqlite3
import uuid
from email.utils import parseaddr

from app.connectors import mail
from app.core import config, policy
from app.core.errors import Conflict, ExtError, Forbidden, Invalid, NotFound
from app.core.util import now, ticket_key
from app.services import activity_service, approval_service, assistant_service, audit_service, notification_service, org_service, product_service

TAG = re.compile(r"\[SUP-(\d{4,9})\]")        # at most 9 digits: anything longer is not one of our numbers, and a huge one must not reach the database
MAX_BODY = 20_000
WORDS = {
    "bug": ("bug", "crash", "crashes", "crashing", "error", "broken", "not working", "doesn't work", "does not work", "fails", "failed", "freezes", "stuck", "glitch", "wrong"),
    "feature_request": ("feature", "would be great", "would love", "please add", "can you add", "could you add", "it would be nice", "wish", "suggest", "support for", "ability to"),
    "feedback": ("feedback", "love", "great app", "thank", "thanks", "enjoy", "like the", "disappointed", "improve", "experience"),
}


def classify(subject: str, body: str) -> str:
    """A first guess at what a message is: bug, question, feedback or feature_request. It is a keyword rule, shown as a suggestion
    a person can change. When Claude Krish is connected to a model it will make this call instead."""
    text = f"{subject} {body}".lower()
    scores = {cat: sum(text.count(w) for w in words) for cat, words in WORDS.items()}
    best = max(scores, key=lambda c: scores[c])
    if scores[best] == 0:
        return "question"
    if scores["bug"] and scores["bug"] >= scores[best]:
        return "bug"
    return best


COMMON = {"please", "would", "could", "great", "like", "want", "that", "this", "with", "have", "from", "about", "there", "their", "which", "where", "when", "what", "just",
          "some", "also", "will", "your", "make", "more", "love", "nice", "feature", "add", "app", "thanks", "thank", "wish", "hello", "really", "being", "could"}


def _words(text: str) -> set[str]:
    """The words that say what a request is about: not the polite filler every request has."""
    return {w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 3 and w not in COMMON}


def _duplicates(con: sqlite3.Connection, text: str, skip: int = 0) -> list[dict]:
    mine, found = _words(text), []
    for r in con.execute("SELECT id, subject FROM tickets WHERE category='feature_request' AND id!=?", (skip,)):
        other = _words(r["subject"] + " " + (con.execute("SELECT body FROM ticket_messages WHERE ticket_id=? ORDER BY id LIMIT 1", (r["id"],)).fetchone() or {"body": ""})["body"])
        score = len(mine & other) / len(mine | other) if mine | other else 0
        if score >= 0.4:
            found.append({"ticket": ticket_key(r["id"]), "id": r["id"], "subject": r["subject"], "score": round(score, 2)})
    return sorted(found, key=lambda d: -d["score"])[:3]


# --- reading -----------------------------------------------------------------------------------------

def _message(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "direction": r["direction"], "channel": r["channel"], "message_id": r["message_id"], "in_reply_to": r["in_reply_to"], "sender": r["sender"], "recipient": r["recipient"], "subject": r["subject"],
            "body": r["body"], "at": r["at"], "state": r["state"], "approved_by": r["approved_by"], "sent_at": r["sent_at"], "error": r["error"], "drafted_by": r["drafted_by"]}


def _ticket(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "key": ticket_key(r["id"]), "source": r["source"], "category": r["category"], "category_label": policy.TICKET_CATEGORIES.get(r["category"], r["category"]),
            "subject": r["subject"], "status": r["status"], "status_label": policy.TICKET_STATUS[r["status"]], "priority": r["priority"], "requester": r["requester"],
            "assistant_id": r["assistant_id"], "feature_stage": r["feature_stage"], "feature_label": policy.FEATURE_LABEL.get(r["feature_stage"] or "", ""),
            "analysis": json.loads(r["analysis"]), "unread": bool(r["unread"]), "created_at": r["created_at"], "updated_at": r["updated_at"],
            "product_id": r["product_id"], "assigned_to": r["assigned_to"], "app_version": r["app_version"], "release_id": r["release_id"], "needs_review": r["product_id"] is None or bool(r["review_reason"]), "review_reason": r["review_reason"]}


def _raw(con: sqlite3.Connection, tid: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
    if row is None:
        raise NotFound("That support ticket does not exist.")
    return row


def get_ticket(con: sqlite3.Connection, tid: int, mark_read: bool = False) -> dict:
    row = _raw(con, tid)
    if mark_read and row["unread"]:
        con.execute("UPDATE tickets SET unread=0 WHERE id=?", (tid,))
    t = _ticket(row)
    t["unread"] = False if mark_read else t["unread"]
    t["messages"] = [_message(m) for m in con.execute("SELECT * FROM ticket_messages WHERE ticket_id=? ORDER BY id", (tid,))]
    t["approvals"] = [dict(a) for a in con.execute("SELECT id, action, status, approval_class, decided_by, consumed_at FROM approvals WHERE ticket_id=? ORDER BY id", (tid,))]
    return t


def list_tickets(con: sqlite3.Connection, *, view: str = "queue", category: str | None = None, limit: int = 200, product_id: str | None = None) -> list[dict]:
    """view: queue (unresolved), waiting, resolved, all, or review (no product could be identified, so a person decides). product_id shows one product's tickets."""
    where = {"queue": "status IN ('open','in_progress')", "waiting": "status='waiting_on_customer'", "resolved": "status IN ('resolved','closed')", "all": "1=1", "review": "(product_id IS NULL OR review_reason<>'') AND status NOT IN ('resolved','closed')"}
    if view not in where:
        raise Invalid("Choose queue, waiting, resolved, all or review.")
    rows = con.execute(f"SELECT * FROM tickets WHERE {where[view]} AND (? IS NULL OR category=?) AND (? IS NULL OR product_id=?) ORDER BY unread DESC, updated_at DESC LIMIT ?", (category, category, product_id, product_id, limit))
    out = []
    for r in rows:
        t = _ticket(r)
        last = con.execute("SELECT body FROM ticket_messages WHERE ticket_id=? ORDER BY id DESC LIMIT 1", (r["id"],)).fetchone()
        t["preview"] = (last["body"] if last else "")[:140]
        out.append(t)
    return out


def counts(con: sqlite3.Connection, product_id: str | None = None) -> dict:
    p = " AND product_id=?" if product_id else ""
    a = (product_id,) if product_id else ()
    q = lambda sql, extra="": con.execute(sql + extra, a).fetchone()[0]
    return {"queue": q("SELECT COUNT(*) FROM tickets WHERE status IN ('open','in_progress')", p), "unread": q("SELECT COUNT(*) FROM tickets WHERE unread=1", p),
            "waiting": q("SELECT COUNT(*) FROM tickets WHERE status='waiting_on_customer'", p),
            "features": q("SELECT COUNT(*) FROM tickets WHERE feature_stage IS NOT NULL AND feature_stage NOT IN ('released','rejected','duplicate','cancelled')", p),
            "review": con.execute("SELECT COUNT(*) FROM tickets WHERE (product_id IS NULL OR review_reason<>'') AND status NOT IN ('resolved','closed')").fetchone()[0] if not product_id else 0,
            "drafts": con.execute("SELECT COUNT(*) FROM ticket_messages m JOIN tickets t ON t.id=m.ticket_id WHERE m.state='draft'" + p.replace("product_id", "t.product_id"), a).fetchone()[0],
            "failed": con.execute("SELECT COUNT(*) FROM ticket_messages m JOIN tickets t ON t.id=m.ticket_id WHERE m.state='failed'" + p.replace("product_id", "t.product_id"), a).fetchone()[0]}


# --- writing -----------------------------------------------------------------------------------------

def _store(con: sqlite3.Connection, tid: int, direction: str, channel: str, message_id: str, body: str, *, sender="", recipient="", subject="", in_reply_to="", at=None, state="received") -> dict:
    cur = con.execute("INSERT INTO ticket_messages(ticket_id,direction,channel,message_id,in_reply_to,sender,recipient,subject,body,at,state) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (tid, direction, channel, message_id, in_reply_to, sender, recipient, subject[:300], body[:MAX_BODY], at or now(), state))
    con.execute("UPDATE tickets SET updated_at=? WHERE id=?", (now(), tid))
    return _message(con.execute("SELECT * FROM ticket_messages WHERE id=?", (cur.lastrowid,)).fetchone())


def _new_ticket(con: sqlite3.Connection, *, source: str, category: str, subject: str, requester: str, assistant_id: str | None = None, thread_key: str = "", body: str = "",
                product_id: str | None = None, review_reason: str = "") -> int:
    stage = "submitted" if category == "feature_request" else None
    analysis = {"duplicates": _duplicates(con, f"{subject} {body}") if stage else [], "feasibility": "", "privacy_security": "", "proposal": "", "prepared_by": "",
                "note": "No model is connected, so no analysis was prepared. A person writes it for now."} if stage else {}
    cur = con.execute("INSERT INTO tickets(source,category,subject,requester,assistant_id,thread_key,feature_stage,analysis,created_at,updated_at,product_id,review_reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      (source, category, subject[:200] or "(no subject)", requester, assistant_id, thread_key, stage, json.dumps(analysis), now(), now(), product_id, review_reason))
    _announce(con, cur.lastrowid, category, product_id, subject)
    return cur.lastrowid


def _announce(con: sqlite3.Connection, tid: int, category: str, product_id: str | None, subject: str) -> None:
    """Tell the people who work this product (or, with no product yet, the administrators) that a ticket arrived."""
    kind = {"bug": "bug", "feature_request": "feature_request"}.get(category, "ticket")
    who = product_service._audience(con, product_id) if product_id else notification_service.admins(con)
    where = f" for {product_service.get(con, product_id)['name']}" if product_id else " (no product identified: it is in the review queue)"
    notification_service.notify(con, who, kind, f"{ticket_key(tid)}{where}: {subject[:80]}", subject=("ticket", tid), product_id=product_id, urgency="high" if category == "bug" else "normal")


def _tell(con: sqlite3.Connection, tid: int, what: str, extra: dict | None = None) -> None:
    """Tell the assistant that owns this ticket where it stands. Only a ticket that came from, or was linked to, an assistant has one."""
    t = _ticket(_raw(con, tid))
    if t["assistant_id"]:
        assistant_service.emit(con, t["assistant_id"], what, t["key"], {"ticket": t["key"], "status": t["status"], "status_label": t["status_label"], "category": t["category"],
                                                                        "feature_stage": t["feature_stage"], "public_status": policy.FEATURE_PUBLIC.get(t["feature_stage"] or "", ""), **(extra or {})})


def _log(con: sqlite3.Connection, tid: int, actor: str, kind: str, summary: str, **fields) -> None:
    t = _raw(con, tid)
    if t["assistant_id"]:
        audit_service.record(con, t["assistant_id"], actor, kind, summary, request_id=ticket_key(tid), **fields)


def _claims(con: sqlite3.Connection, m: dict) -> list[int]:
    """Every ticket this message says it belongs to: a [SUP-n] in the subject, a reference to a stored message, the provider's thread. These are claims, not proof:
    all of them are text the sender wrote (the thread id is derived from those headers), so none of them alone joins a ticket."""
    found: list[int] = []
    tag = TAG.search(m["subject"] or "")
    if tag and con.execute("SELECT 1 FROM tickets WHERE id=?", (int(tag.group(1)),)).fetchone():
        found.append(int(tag.group(1)))
    for ref in [m.get("in_reply_to", ""), *m.get("references", [])]:
        row = ref and con.execute("SELECT ticket_id FROM ticket_messages WHERE message_id=?", (ref,)).fetchone()
        if row and row["ticket_id"] not in found:
            found.append(row["ticket_id"])
    if m.get("thread_id"):
        row = con.execute("SELECT id FROM tickets WHERE thread_key=?", (m["thread_id"],)).fetchone()
        if row and row["id"] not in found:
            found.append(row["id"])
    return found


def _continues(con: sqlite3.Connection, m: dict, product: str | None) -> tuple[int | None, str]:
    """Which ticket, if any, this message may join, or why it was held. A message joins a ticket only if ALL of these hold:
    it references a message that is stored on that ticket (a Message-ID only the people who received that mail know), it comes from the ticket's own customer,
    the provider did not flag the sender as unauthenticated, and it arrived at the mailbox of the ticket's product.
    Anything else that claims a ticket becomes a new ticket in the review queue, leaves the claimed ticket untouched, gets no acknowledgment, and says nothing to the sender."""
    claimed = _claims(con, m)
    if not claimed:
        return None, ""
    sender, why = m["from_addr"].lower(), []
    for tid in claimed:
        t = con.execute("SELECT requester, product_id, assistant_id FROM tickets WHERE id=?", (tid,)).fetchone()
        refs = {r for r in [m.get("in_reply_to", ""), *m.get("references", [])] if r}
        referenced = bool(refs) and any(con.execute("SELECT 1 FROM ticket_messages WHERE ticket_id=? AND message_id=?", (tid, r)).fetchone() for r in refs)
        problems = []
        if not referenced:
            problems.append("it does not reference a message of that ticket")
        if t["assistant_id"] or sender != t["requester"].lower():
            problems.append("the sender is not that ticket's customer")
        if m.get("authenticated") is False:
            problems.append("the provider could not verify the sender")
        if t["product_id"] != product:
            problems.append("it arrived at a different mailbox than that ticket's product")
        if not problems:
            return tid, ""
        why.append(f"{ticket_key(tid)}: {'; '.join(problems)}")
    return None, "It claims to continue " + " / ".join(why) + ". It was kept apart so it cannot change or read that ticket."


def resolve_review(con: sqlite3.Connection, tid: int, by: str, action: str, into: int | None = None) -> dict:
    """A person decides about a held message after looking at it: keep it as its own ticket, or add it to the ticket it claimed. Adding it is the person's decision, not the sender's."""
    t = _raw(con, tid)
    if org_service.get_person(con, by)["kind"] != "human":
        raise Forbidden("Only a person can decide about a held message.")
    if not t["review_reason"]:
        raise Invalid("That ticket is not being held for review.")
    if action == "keep":
        con.execute("UPDATE tickets SET review_reason='', updated_at=? WHERE id=?", (now(), tid))
    elif action == "merge":
        target = _raw(con, into or 0)
        if target["id"] == tid:
            raise Invalid("Choose another ticket to add it to.")
        con.execute("UPDATE ticket_messages SET ticket_id=? WHERE ticket_id=?", (target["id"], tid))
        con.execute("UPDATE tickets SET unread=1, updated_at=? WHERE id=?", (now(), target["id"]))
        con.execute("UPDATE tickets SET status='closed', review_reason='', updated_at=? WHERE id=?", (now(), tid))
    else:
        raise Invalid("Choose keep or merge.")
    activity_service.record_decision(con, by, "ticket_review", "ticket", tid, action, f"into {ticket_key(into)}" if action == "merge" else "")
    activity_service.record(con, by, "ticket_review", "ticket", tid, f"{org_service.get_person(con, by)['name']} {'kept' if action == 'keep' else 'added'} the held message {ticket_key(tid)}" + (f" to {ticket_key(into)}." if action == "merge" else " as its own ticket."))
    return get_ticket(con, tid)


def _attach(con: sqlite3.Connection, tid: int, m: dict) -> None:
    """The files that came with the email. Each is checked on its own (attachment_service); one that cannot even be handled is written down and does not lose the message."""
    from app.services import attachment_service
    for a in m.get("attachments") or []:
        con.execute("SAVEPOINT attachment")
        try:
            attachment_service.receive(con, tid, a.get("filename", ""), a.get("content_type", ""), a.get("data", b""))
            con.execute("RELEASE attachment")
        except Exception as err:
            con.execute("ROLLBACK TO attachment")
            con.execute("RELEASE attachment")
            activity_service.record(con, "system", "attachment_unreadable", "ticket", tid, f"An attachment could not be handled and was skipped: {type(err).__name__}: {err}")


def ingest_email(con: sqlite3.Connection, m: dict) -> tuple[dict | None, str]:
    """One incoming email. Returns (ticket, what happened): created | replied | duplicate | ignored."""
    if m["from_addr"] == config.support_address():
        return None, "ignored"                                    # our own outgoing mail copied into the inbox
    seen = con.execute("SELECT ticket_id FROM ticket_messages WHERE message_id=?", (m["message_id"],)).fetchone()
    if seen:
        return get_ticket(con, seen["ticket_id"]), "duplicate"
    product = product_service.product_for(con, to_address=m.get("mailbox") or "")          # from the mailbox Echo read it from, never from a header the sender wrote
    tid, held = _continues(con, m, product)
    if tid is not None:
        _store(con, tid, "in", "email", m["message_id"], m["body"], sender=m["from_addr"], recipient=m["to_addr"], subject=m["subject"], in_reply_to=m.get("in_reply_to", ""), at=m["at"])
        con.execute("UPDATE tickets SET unread=1, status=CASE WHEN status IN ('waiting_on_customer','resolved') THEN 'open' ELSE status END WHERE id=?", (tid,))
        activity_service.record(con, "system", "support_reply_detected", "ticket", tid, f"A reply arrived on {ticket_key(tid)}.")
        _log(con, tid, "customer", "support_communication", f"A reply by email arrived on {ticket_key(tid)}.", permission="mailbox", sources=["support mailbox"])
        _tell(con, tid, "ticket.update")
        _attach(con, tid, m)
        return get_ticket(con, tid), "replied"
    category = classify(m["subject"], m["body"])
    tid = _new_ticket(con, source="email", category=category, subject=m["subject"], requester=m["from_addr"], thread_key=m.get("thread_id", ""), body=m["body"], product_id=product,
                      review_reason=held)
    _store(con, tid, "in", "email", m["message_id"], m["body"], sender=m["from_addr"], recipient=m["to_addr"], subject=m["subject"], at=m["at"])
    activity_service.record(con, "system", "ticket_created", "ticket", tid, f"{ticket_key(tid)} was created from an email: {m['subject'][:80]} ({policy.TICKET_CATEGORIES[category]})." + ("" if product else " No product could be identified, so it is in the review queue.") + (f" Held for review: {held}" if held else ""))
    _attach(con, tid, m)
    from app.services import ack_service
    ack_service.prepare(con, tid, m)
    return get_ticket(con, tid), "created"


def create_from_assistant(con: sqlite3.Connection, assistant: dict, *, client_request_id: str, category: str | None, subject: str, body: str,
                          external_message_id: str = "", requester_ref: str = "") -> tuple[dict, bool]:
    """A ticket from the AiNanban API. Sending the same request ID again returns the same ticket. Returns (ticket, duplicate)."""
    if not subject.strip() or not body.strip():
        raise ExtError("invalid_request", "A ticket needs a subject and a message.", 422)
    if category is not None and category not in policy.TICKET_CATEGORIES:
        raise ExtError("invalid_request", f"category must be one of: {', '.join(policy.TICKET_CATEGORIES)}.", 422)
    explicit = category is not None
    category = category or classify(subject, body)
    if not explicit and category == "feature_request" and "features:write" not in assistant["scopes"]:
        category = "feedback"                              # only a guess, and this token may not submit features: a person can recategorize it
    scope = "features:write" if category == "feature_request" else "support:write"
    assistant_service.require(assistant, scope)
    message_id = f"api:{assistant['id']}:{client_request_id}"
    digest = hashlib.sha256(f"{subject}\n{body}".encode()).hexdigest()
    existing = con.execute("SELECT ticket_id, body, subject FROM ticket_messages WHERE message_id=?", (message_id,)).fetchone()
    if existing:
        if hashlib.sha256(f"{existing['subject']}\n{existing['body']}".encode()).hexdigest() != digest:
            raise ExtError("request_id_reused", "That request_id was already used for a different ticket. Use a new request_id for a new request.", 409)
        return get_ticket_for(con, assistant, existing["ticket_id"]), True
    linked = external_message_id and con.execute("""SELECT m.ticket_id FROM ticket_messages m JOIN tickets t ON t.id=m.ticket_id
        WHERE m.message_id=? AND lower(t.requester)=lower(?) AND (t.assistant_id IS NULL OR t.assistant_id=?)""", (external_message_id, requester_ref, assistant["id"])).fetchone()
    if linked:                                                      # the same issue already arrived by email, from this customer's address: join that ticket instead of making a second one
        tid = linked["ticket_id"]
        con.execute("UPDATE tickets SET assistant_id=COALESCE(assistant_id, ?), unread=1 WHERE id=?", (assistant["id"], tid))
        _store(con, tid, "in", "api", message_id, body, sender=requester_ref or assistant["id"], subject=subject)
        _log(con, tid, assistant["id"], "support_communication", f"{ticket_key(tid)} was linked to an email already received, so no second ticket was made.",
             permission=scope, explanation="The assistant named the email's Message-ID and the customer's address, and they match.", sources=["support mailbox", "assistant"])
        return get_ticket_for(con, assistant, tid), False
    tid = _new_ticket(con, source="api", category=category, subject=subject, requester=requester_ref or assistant["id"], assistant_id=assistant["id"], body=body,
                      product_id=product_service.product_for(con, assistant_id=assistant["id"]))
    _store(con, tid, "in", "api", message_id, body, sender=requester_ref or assistant["id"], subject=subject)
    activity_service.record(con, assistant["person_id"], "ticket_created", "ticket", tid, f"{ticket_key(tid)} was created by {assistant['id']}: {subject[:80]} ({policy.TICKET_CATEGORIES[category]}).")
    _log(con, tid, assistant["id"], "support_communication", f"{ticket_key(tid)} was created from the {assistant['id']} API ({policy.TICKET_CATEGORIES[category]}).", permission=scope, sources=["assistant"])
    _tell(con, tid, "ticket.update")
    return get_ticket_for(con, assistant, tid), False


def reply_from_assistant(con: sqlite3.Connection, assistant: dict, ticket_id: int, client_request_id: str, body: str) -> tuple[dict, bool]:
    assistant_service.require(assistant, "support:write")
    t = _owned(con, assistant, ticket_id)
    message_id = f"api:{assistant['id']}:{client_request_id}"
    seen = con.execute("SELECT ticket_id, body FROM ticket_messages WHERE message_id=?", (message_id,)).fetchone()
    if seen:
        if seen["ticket_id"] != t["id"] or seen["body"] != body[:MAX_BODY]:
            raise ExtError("request_id_reused", "That request_id was already used for something else. Use a new request_id for a new request.", 409)
        return get_ticket_for(con, assistant, t["id"]), True
    if not body.strip():
        raise ExtError("invalid_request", "A reply needs a message.", 422)
    _store(con, t["id"], "in", "api", message_id, body, sender=assistant["id"], subject=t["subject"])
    con.execute("UPDATE tickets SET unread=1, status=CASE WHEN status IN ('waiting_on_customer','resolved') THEN 'open' ELSE status END WHERE id=?", (t["id"],))
    _log(con, t["id"], assistant["id"], "support_communication", f"A reply arrived on {t['key']} from {assistant['id']}.", permission="support:write")
    return get_ticket_for(con, assistant, t["id"]), False


def _owned(con: sqlite3.Connection, assistant: dict, ticket_id: int) -> dict:
    """A ticket this assistant may see. Anyone else's is reported as not found, never as forbidden, so its existence is not revealed."""
    row = con.execute("SELECT * FROM tickets WHERE id=? AND assistant_id=?", (ticket_id, assistant["id"])).fetchone()
    if row is None:
        raise ExtError("not_found", "There is no such ticket for this assistant.", 404)
    return _ticket(row)


def get_ticket_for(con: sqlite3.Connection, assistant: dict, ticket_id: int) -> dict:
    """What the assistant is shown: its own side of the conversation and the replies actually sent. No drafts and no internal notes."""
    t = _owned(con, assistant, ticket_id)
    rows = con.execute("SELECT * FROM ticket_messages WHERE ticket_id=? AND ((direction='in') OR (direction='out' AND state='sent')) ORDER BY id", (ticket_id,))
    return {"id": t["key"], "category": t["category"], "subject": t["subject"], "status": t["status"], "status_label": t["status_label"], "feature_stage": t["feature_stage"],
            "public_status": policy.FEATURE_PUBLIC.get(t["feature_stage"] or "", ""), "created_at": t["created_at"], "updated_at": t["updated_at"],
            "messages": [{"from": "you" if m["direction"] == "in" else "support", "at": m["at"], "body": m["body"]} for m in rows]}


def list_for(con: sqlite3.Connection, assistant: dict, status: str | None = None) -> list[dict]:
    rows = con.execute("SELECT id FROM tickets WHERE assistant_id=? AND (? IS NULL OR status=?) ORDER BY updated_at DESC", (assistant["id"], status, status))
    return [get_ticket_for(con, assistant, r["id"]) for r in rows]


# --- the person's side: status, categories, replies ----------------------------------------------------

def set_status(con: sqlite3.Connection, tid: int, status: str, by: str) -> dict:
    if status not in policy.TICKET_STATUS:
        raise Invalid(f"Status must be one of: {', '.join(policy.TICKET_STATUS)}.")
    row = _raw(con, tid)
    if row["status"] != status:
        con.execute("UPDATE tickets SET status=?, updated_at=? WHERE id=?", (status, now(), tid))
        activity_service.record(con, by, "ticket_status", "ticket", tid, f"{org_service.get_person(con, by)['name']} set {ticket_key(tid)} to {policy.TICKET_STATUS[status]}.")
        _log(con, tid, by, "support_communication", f"{ticket_key(tid)} is now {policy.TICKET_STATUS[status]}.", permission="support")
        _tell(con, tid, "ticket.update")
    return get_ticket(con, tid)


def set_category(con: sqlite3.Connection, tid: int, category: str, by: str) -> dict:
    if category not in policy.TICKET_CATEGORIES:
        raise Invalid(f"Category must be one of: {', '.join(policy.TICKET_CATEGORIES)}.")
    row = _raw(con, tid)
    if row["category"] == category:
        return get_ticket(con, tid)
    if row["feature_stage"] and category != "feature_request":
        raise Invalid("A feature request that has started its lifecycle cannot become another kind of ticket.")
    stage = "submitted" if category == "feature_request" and not row["feature_stage"] else row["feature_stage"]
    first = con.execute("SELECT body FROM ticket_messages WHERE ticket_id=? ORDER BY id LIMIT 1", (tid,)).fetchone()
    analysis = row["analysis"]
    if stage and not row["feature_stage"]:
        analysis = json.dumps({"duplicates": _duplicates(con, f"{row['subject']} {first['body'] if first else ''}", tid), "feasibility": "", "privacy_security": "", "proposal": "", "prepared_by": "",
                               "note": "No model is connected, so no analysis was prepared. A person writes it for now."})
    con.execute("UPDATE tickets SET category=?, feature_stage=?, analysis=?, updated_at=? WHERE id=?", (category, stage, analysis, now(), tid))
    activity_service.record(con, by, "ticket_category", "ticket", tid, f"{org_service.get_person(con, by)['name']} recategorized {ticket_key(tid)} as {policy.TICKET_CATEGORIES[category]}.")
    return get_ticket(con, tid)


def draft_reply(con: sqlite3.Connection, tid: int, body: str, by: str) -> dict:
    """A reply is first a draft. Nothing is sent until a person approves it.
    A person may draft. An AI employee may draft only if it is Active, has the draft_reply tool on its own list, and may open the ticket's product: otherwise it is refused and the refusal
    is recorded. An employee's draft says so (drafted_by), is not a reply until a person approves it, and cannot be approved by the employee or any other employee. Nothing in Echo writes
    in an employee's name any other way: no model is connected, so no employee words exist unless a worker produced them and this function was called for it."""
    t = _ticket(_raw(con, tid))
    if not body.strip():
        raise Invalid("A reply cannot be empty.")
    if org_service.get_person(con, by)["kind"] == "agent":
        from app.services import harness_service
        harness_service.authorize(con, by, "draft_reply")
        if t["product_id"] and not product_service.can_access(con, by, t["product_id"]):
            raise Forbidden(f"{org_service.get_person(con, by)['name']} does not have access to that product, so cannot draft in its tickets.")
    last = con.execute("SELECT message_id, in_reply_to FROM ticket_messages WHERE ticket_id=? AND direction='in' ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
    channel = "email" if t["source"] == "email" else "api"
    plain = re.sub(r"^(re:\s*)+", "", TAG.sub("", t["subject"]), flags=re.I).strip()
    subject = f"Re: {plain} [{t['key']}]"
    message_id = f"<echo-{uuid.uuid4().hex}@{config.support_address().split('@')[-1]}>" if channel == "email" else f"echo:{uuid.uuid4().hex}"
    m = _store(con, tid, "out", channel, message_id, body, sender=config.support_address() if channel == "email" else "support", recipient=t["requester"],
               subject=subject, in_reply_to=last["message_id"] if last else "", state="draft")
    con.execute("UPDATE ticket_messages SET drafted_by=? WHERE id=?", (by, m["id"]))
    m["drafted_by"] = by
    activity_service.record(con, by, "support_draft", "ticket", tid, f"{org_service.get_person(con, by)['name']} drafted a reply on {t['key']}.")
    _log(con, tid, by, "support_communication", f"A reply was drafted on {t['key']}. It has not been sent.", permission="support")
    return m


def discard_draft(con: sqlite3.Connection, message_id: int, by: str) -> dict:
    m = con.execute("SELECT * FROM ticket_messages WHERE id=? AND direction='out'", (message_id,)).fetchone()
    if m is None or m["state"] not in ("draft", "failed"):
        raise Invalid("Only a draft, or a reply that failed to send, can be discarded.")
    con.execute("UPDATE ticket_messages SET state='discarded' WHERE id=?", (message_id,))
    return _message(con.execute("SELECT * FROM ticket_messages WHERE id=?", (message_id,)).fetchone())


def approve_reply(con: sqlite3.Connection, message_id: int, by: str, connector=None) -> dict:
    """A person approves a drafted reply. This is the authorization to send it outside Echo. It is recorded as an approval, decided once."""
    m = con.execute("SELECT * FROM ticket_messages WHERE id=? AND direction='out'", (message_id,)).fetchone()
    if m is None:
        raise NotFound("That reply does not exist.")
    if org_service.get_person(con, by)["kind"] != "human":
        raise Forbidden("Only a person can approve a reply to a customer. An employee cannot approve its own draft or anyone else's.")          # before anything changes
    if not con.execute("UPDATE ticket_messages SET state='approved', approved_by=? WHERE id=? AND state='draft'", (by, message_id)).rowcount:
        raise Conflict("This reply was already decided. Nothing was changed.")           # the draft is claimed in one step, so two clicks at once approve it once
    t = _ticket(_raw(con, m["ticket_id"]))
    approval = approval_service.request(con, "send_external_message", f"Reply on {t['key']}: {m['subject'][:80]}", m["body"][:500], by, ticket_id=None, notify=False)       # decided at once: nothing waits
    approval_service.decide(con, approval["id"], "approve", "Approved to send.", by)
    con.execute("UPDATE ticket_messages SET approval_id=? WHERE id=?", (approval["id"], message_id))
    _log(con, t["id"], by, "approval_decided", f"A reply on {t['key']} was approved to send.", permission="send_external_message", explanation="A person approved the text as written.")
    return deliver(con, message_id, connector)


def deliver(con: sqlite3.Connection, message_id: int, connector=None) -> dict:
    """Send an approved reply: by email through the connector, or to the assistant through its outbox. A failure keeps its stage and cause."""
    m = con.execute("SELECT * FROM ticket_messages WHERE id=?", (message_id,)).fetchone()
    if m["state"] not in ("approved", "failed") or not m["approval_id"]:
        raise Invalid("Only an approved reply can be sent." if m["state"] != "sending" else "This reply is already being sent.")
    if not con.execute("UPDATE ticket_messages SET state='sending', claimed_at=? WHERE id=? AND state IN ('approved','failed')", (now(), message_id)).rowcount:
        raise Conflict("This reply is already being sent or was just sent. Nothing was changed.")     # only one send of a reply can begin
    t = _ticket(_raw(con, m["ticket_id"]))
    stamp = now()
    if m["channel"] == "email":
        con.commit()                                       # the claim stands before anything goes out, and no write lock is held while the network is used
    try:
        if m["channel"] == "email":
            connector = connector or mail.get_connector()
            first = con.execute("SELECT message_id FROM ticket_messages WHERE ticket_id=? AND channel='email' AND direction='in' ORDER BY id", (t["id"],)).fetchall()
            connector.send({"to": m["recipient"], "subject": m["subject"], "body": m["body"], "in_reply_to": m["in_reply_to"], "references": [r["message_id"] for r in first], "thread_id": _thread(con, t["id"])})
        else:
            assistant_service.emit(con, t["assistant_id"], "ticket.response", t["key"], {"ticket": t["key"], "body": m["body"], "at": stamp})
        approval_service.consume(con, m["approval_id"], "send_external_message")
    except mail.MailError as err:
        con.execute("UPDATE ticket_messages SET state='failed', error=? WHERE id=?", (str(err), message_id))
        if str(err) != m["error"]:                         # a failure that repeats on every cycle is written down once
            _log(con, t["id"], "system", "error", f"A reply on {t['key']} could not be sent: {err}",
                 explanation="Nothing was lost. The worker retries a temporary failure; otherwise a person presses Try Again.")
        return _message(con.execute("SELECT * FROM ticket_messages WHERE id=?", (message_id,)).fetchone())
    con.execute("UPDATE ticket_messages SET state='sent', sent_at=?, error='' WHERE id=?", (stamp, message_id))
    con.execute("UPDATE tickets SET status='waiting_on_customer', updated_at=? WHERE id=? AND status IN ('open','in_progress')", (stamp, t["id"]))
    activity_service.record(con, m["approved_by"] or "system", "support_sent", "ticket", t["id"], f"A reply on {t['key']} was sent.")
    _log(con, t["id"], m["approved_by"] or "system", "support_communication", f"A reply on {t['key']} was sent ({m['channel']}).", permission="send_external_message",
         explanation="It had been approved by a person.", sources=["approved draft"])
    _tell(con, t["id"], "ticket.update")
    return _message(con.execute("SELECT * FROM ticket_messages WHERE id=?", (message_id,)).fetchone())


def _thread(con: sqlite3.Connection, tid: int) -> str:
    return _raw(con, tid)["thread_key"]


def retry_failed(con: sqlite3.Connection, message_id: int, connector=None) -> dict:
    m = con.execute("SELECT state FROM ticket_messages WHERE id=?", (message_id,)).fetchone()
    if m is None or m["state"] != "failed":
        raise Invalid("Only a reply that failed to send can be retried.")
    return deliver(con, message_id, connector)


FAILURE = re.compile(r"^\[(\w+)(?: · HTTP (\d+))?\]")


def retryable(error: str) -> bool:
    """A failure where the reply surely did not go out and that may pass by itself: a mailbox not connected yet, or a provider that says it is too busy
    (HTTP 429, 503). A timeout or a dropped connection is not retried by itself, because the reply may have been sent; neither are a wrong mailbox or
    refused credentials. Those wait for a person to check and press Try Again."""
    m = FAILURE.match(error or "")
    return bool(m) and (m.group(1) == "not_configured" or int(m.group(2) or 0) in (429, 503))


def recover_stuck(con: sqlite3.Connection) -> int:
    """A send that began and never finished (the program stopped in the middle) may or may not have gone out. It is marked failed, and not retried by itself."""
    cutoff, n = now(-5), 0
    for r in con.execute("SELECT id, ticket_id FROM ticket_messages WHERE state='sending' AND claimed_at < ?", (cutoff,)).fetchall():
        con.execute("UPDATE ticket_messages SET state='failed', error=? WHERE id=?", ("[interrupted] The send was interrupted before it finished. It may or may not have gone out: check the mailbox, then press Try Again if it did not.", r["id"]))
        _log(con, r["ticket_id"], "system", "error", f"A reply on {ticket_key(r['ticket_id'])} was interrupted while sending.", explanation="It may or may not have gone out. A person checks before sending again.")
        n += 1
    return n


def send_approved(con: sqlite3.Connection, connector=None, email: bool = True) -> int:
    """For the background worker: send every approved reply that is waiting, and retry the ones that failed for a temporary reason.
    `email` is False when the mailbox is not connected, so email replies simply wait. Returns how many went out."""
    sent = 0
    for r in con.execute("SELECT id, channel, state, error FROM ticket_messages WHERE direction='out' AND state IN ('approved','failed') ORDER BY id").fetchall():
        if r["channel"] == "email" and not email:
            continue
        if r["state"] == "failed" and not retryable(r["error"]):
            continue
        sent += deliver(con, r["id"], connector)["state"] == "sent"
    return sent


# --- feature requests: the lifecycle and its two human gates ----------------------------------------------

def set_analysis(con: sqlite3.Connection, tid: int, by: str, **fields) -> dict:
    t = _raw(con, tid)
    if not t["feature_stage"]:
        raise Invalid("Only a feature request has an analysis.")
    if t["feature_stage"] not in ("submitted", "under_review", "under_analysis"):
        raise Invalid("The analysis can only be changed before it goes to a person for approval.")
    analysis = json.loads(t["analysis"])
    for key in ("feasibility", "privacy_security", "proposal"):
        if key in fields and fields[key] is not None:
            analysis[key] = str(fields[key]).strip()[:4000]
    analysis["prepared_by"] = org_service.get_person(con, by)["name"]
    con.execute("UPDATE tickets SET analysis=?, updated_at=? WHERE id=?", (json.dumps(analysis), now(), tid))
    activity_service.record(con, by, "feature_analysis", "ticket", tid, f"{analysis['prepared_by']} updated the analysis of {ticket_key(tid)}.")
    return get_ticket(con, tid)


def _gate(con: sqlite3.Connection, tid: int, action: str):
    return con.execute("SELECT * FROM approvals WHERE ticket_id=? AND action=? ORDER BY id DESC LIMIT 1", (tid, action)).fetchone()


def _human(con: sqlite3.Connection, pid: str | None) -> bool:
    row = pid and con.execute("SELECT kind FROM people WHERE id=?", (pid,)).fetchone()
    return bool(row) and row["kind"] == "human"


def _set_stage(con: sqlite3.Connection, tid: int, stage: str, by: str, note: str = "") -> None:
    before = _raw(con, tid)["feature_stage"]
    con.execute("UPDATE tickets SET feature_stage=?, updated_at=? WHERE id=?", (stage, now(), tid))
    activity_service.record(con, by, "feature_stage", "ticket", tid, f"{ticket_key(tid)} moved from {policy.FEATURE_LABEL[before]} to {policy.FEATURE_LABEL[stage]}." + (f" {note}" if note else ""))
    _log(con, tid, by, "support_communication", f"Feature request {ticket_key(tid)} moved to {policy.FEATURE_LABEL[stage]}.", permission="support")       # an internal note never goes to the assistant
    _tell(con, tid, "feature.status")


def advance(con: sqlite3.Connection, tid: int, to: str, by: str, note: str = "", release_id: int | None = None) -> dict:
    """Move a feature request to its next stage. Approval and rejection are not moves: they come only from a person's decision on the approval."""
    t = _raw(con, tid)
    cur = t["feature_stage"]
    if not cur:
        raise Invalid("Only a feature request has a lifecycle.")
    if to in ("approved", "rejected"):
        raise Invalid("Approving or rejecting a feature is a person's decision on its approval request, not a move. Decide it from the approvals.")
    if to not in policy.FEATURE_NEXT.get(cur, ()):
        raise Invalid(f"A feature cannot go from {policy.FEATURE_LABEL[cur]} to {policy.FEATURE_LABEL.get(to, to)}." + (f" From {policy.FEATURE_LABEL[cur]} it can go to: {', '.join(policy.FEATURE_LABEL[s] for s in policy.FEATURE_NEXT[cur])}." if cur in policy.FEATURE_NEXT else " It is finished."))
    if to in policy.FEATURE_SIDE:                                # blocked, duplicate, deferred or cancelled: set first, then any waiting gate is closed so it cannot move the feature again
        _set_stage(con, tid, to, by, note)
        for gate in con.execute("SELECT id FROM approvals WHERE ticket_id=? AND status='pending'", (tid,)).fetchall():
            approval_service.decide(con, gate["id"], "decline", f"The feature request was marked {policy.FEATURE_LABEL[to]}.", by)
        return get_ticket(con, tid)
    analysis = json.loads(t["analysis"])
    if to == "awaiting_human_approval":
        missing = [label for key, label in (("feasibility", "feasibility"), ("privacy_security", "privacy and security"), ("proposal", "development proposal")) if not analysis.get(key, "").strip()]
        if missing:
            raise Invalid(f"The analysis is not finished. Still needed: {', '.join(missing)}.")
        approval_service.request(con, "start_feature_development", f"Develop {ticket_key(tid)}: {t['subject'][:80]}", analysis["proposal"][:500], by, ticket_id=tid)
    if to == "development" and cur == "approved":              # returning from testing to fix something carries on work that was already approved
        gate = _gate(con, tid, "start_feature_development")
        if not gate or gate["status"] != "approved" or not _human(con, gate["decided_by"]) or gate["consumed_at"]:
            raise Forbidden("Development cannot start. It needs a person's approval of this feature, used once.")
        approval_service.consume(con, gate["id"], "start_feature_development")
    if to == "awaiting_release_approval":
        approval_service.request(con, "release_to_production", f"Release {ticket_key(tid)}: {t['subject'][:80]}", "Tested. Waiting for a separate human approval to release.", by, ticket_id=tid)
    if to == "released":
        gate = _gate(con, tid, "release_to_production")
        if not gate or gate["status"] != "approved" or not _human(con, gate["decided_by"]) or gate["consumed_at"]:
            raise Forbidden("This cannot be marked released. It needs a separate person's approval to release, used once.")
        release = con.execute("SELECT * FROM product_releases WHERE id=?", (release_id,)).fetchone() if release_id else None
        if release is None or release["product_id"] != t["product_id"] or release["distribution"] != "distributed" or not release["evidence"].strip():
            raise Invalid("A feature is marked released only against a release of its own product that was recorded as distributed, with evidence. Record that release first, then choose it here.")
        con.execute("UPDATE tickets SET release_id=? WHERE id=?", (release_id, tid))
        approval_service.consume(con, gate["id"], "release_to_production")
    if cur == "awaiting_release_approval" and to == "testing":
        pending = _gate(con, tid, "release_to_production")
        if pending and pending["status"] == "pending":
            approval_service.decide(con, pending["id"], "decline", "Returned to testing.", by)
            return get_ticket(con, tid)             # declining the release gate already moved it back to testing
    _set_stage(con, tid, to, by, note)
    return get_ticket(con, tid)


def on_approval_decided(con: sqlite3.Connection, approval: dict) -> None:
    """A person decided a feature gate. Approving development approves the feature; declining rejects it. Approving release makes it ready to be marked released."""
    tid = approval["ticket_id"]
    t = _raw(con, tid)
    if not t["feature_stage"] or not _human(con, approval["decided_by"]):
        raise Forbidden("Only a person can decide this.")
    approved = approval["status"] == "approved"
    if approval["action"] == "start_feature_development" and t["feature_stage"] == "awaiting_human_approval":
        _set_stage(con, tid, "approved" if approved else "rejected", approval["decided_by"], approval["note"])
    elif approval["action"] == "release_to_production" and t["feature_stage"] == "awaiting_release_approval":
        if approved:
            _log(con, tid, approval["decided_by"], "approval_decided", f"Release of {ticket_key(tid)} was approved. It can now be marked released.", permission="release_to_production")
            _tell(con, tid, "feature.status", {"release_approved": True})
        else:
            _set_stage(con, tid, "testing", approval["decided_by"], approval["note"] or "Release was not approved.")


# --- routing, ownership and priority -------------------------------------------------------------------------------------

def set_product(con: sqlite3.Connection, tid: int, product_id: str, by: str) -> dict:
    """A person puts a ticket from the review queue into a product. A ticket that has a product is not moved by anything a message says."""
    _raw(con, tid)
    if org_service.get_person(con, by)["kind"] != "human":
        raise Forbidden("Only a person decides which product a ticket belongs to.")
    p = product_service.get(con, product_id)
    con.execute("UPDATE tickets SET product_id=?, updated_at=? WHERE id=?", (product_id, now(), tid))
    activity_service.record(con, by, "ticket_product", "ticket", tid, f"{org_service.get_person(con, by)['name']} put {ticket_key(tid)} into {p['name']}.")
    return get_ticket(con, tid)


def assign(con: sqlite3.Connection, tid: int, person: str | None, by: str) -> dict:
    """Give a ticket an owner. They must be able to see the ticket's product, and an AI employee must be allowed to be in conversations."""
    t = _raw(con, tid)
    if person:
        from app.services import employee_service
        org_service.get_person(con, person)
        employee_service.require_present(con, person)
        if t["product_id"] and not product_service.can_access(con, person, t["product_id"]):
            raise Forbidden(f"{org_service.get_person(con, person)['name']} does not have access to that product, so the ticket cannot be assigned to them.")
        if not t["product_id"]:
            raise Invalid("Put the ticket into a product first.")
    con.execute("UPDATE tickets SET assigned_to=?, updated_at=? WHERE id=?", (person, now(), tid))
    activity_service.record(con, by, "ticket_assigned", "ticket", tid, f"{ticket_key(tid)} was assigned to {org_service.get_person(con, person)['name'] if person else 'no one'}.")
    if person and org_service.get_person(con, person)["kind"] == "human":
        notification_service.notify(con, [person], "ticket", f"{ticket_key(tid)} was assigned to you", t["subject"][:100], subject=("ticket", tid), product_id=t["product_id"], dedupe=f"assigned:ticket:{tid}:{person}")
    return get_ticket(con, tid)


def set_priority(con: sqlite3.Connection, tid: int, priority: str, by: str) -> dict:
    if priority not in policy.PRIORITIES:
        raise Invalid("Priority is low, normal, high or critical.")
    _raw(con, tid)
    con.execute("UPDATE tickets SET priority=?, updated_at=? WHERE id=?", (priority, now(), tid))
    activity_service.record(con, by, "ticket_priority", "ticket", tid, f"{ticket_key(tid)} priority is now {priority}.")
    return get_ticket(con, tid)
