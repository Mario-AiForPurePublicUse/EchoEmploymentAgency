"""Conversation routing for typed messages: who in a conversation a message is for, with the state kept in the database so a restart does not forget who was being spoken to.

The rules live in routing/router.py (pure, tested without a database). This module supplies what the router needs: who is in the conversation, every way
they may be called (name, first name, aliases, title), whether they may take part, and what each may do in this conversation. It stores who is now being
spoken to, and the permissions that decide what a recipient may then do. Those are four separate rights: hear, receive the conversation's context, speak, and act.
A direct or Board Room message is for the other person by definition. Everything else is routed by who was addressed.
"""
import json
import sqlite3

from app.core import config, policy
from app.core.errors import Forbidden, Invalid
from app.core.util import now
from app.routing import router
from app.services import activity_service, chat_service, employee_service, org_service


def permissions(con: sqlite3.Connection, conv: str, person: str) -> dict:
    """What this person may do in this conversation. An AI employee may hear, see context and speak, but may not act, unless it was granted that. A revoked person has nothing."""
    row = con.execute("SELECT * FROM conversation_permissions WHERE conversation_id=? AND person_id=?", (conv, person)).fetchone()
    if row:
        return {k: bool(row[k]) for k in ("hear", "context", "speak", "act")} | {"revoked": row["revoked_at"] is not None}
    human = org_service.get_person(con, person)["kind"] == "human"
    return {"hear": True, "context": True, "speak": True, "act": human, "revoked": False}


def set_permissions(con: sqlite3.Connection, actor: str, conv: str, person: str, **flags) -> dict:
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden("Only a person can change what someone may do in a conversation.")
    bad = [k for k in flags if k not in ("hear", "context", "speak", "act")]
    if bad:
        raise Invalid(f"Permissions are hear, context, speak and act. Not: {', '.join(bad)}.")
    cur = permissions(con, conv, person)
    cur.update({k: bool(v) for k, v in flags.items()})
    con.execute("""INSERT INTO conversation_permissions(conversation_id,person_id,hear,context,speak,act,revoked_at) VALUES(?,?,?,?,?,?,NULL)
                   ON CONFLICT(conversation_id,person_id) DO UPDATE SET hear=excluded.hear, context=excluded.context, speak=excluded.speak, act=excluded.act, revoked_at=NULL""",
                (conv, person, int(cur["hear"]), int(cur["context"]), int(cur["speak"]), int(cur["act"])))
    activity_service.record(con, actor, "conversation_permissions", "channel", conv, f"{org_service.get_person(con, actor)['name']} set {org_service.get_person(con, person)['name']}'s rights in this conversation: {flags}.")
    return permissions(con, conv, person)


def revoke(con: sqlite3.Connection, actor: str, conv: str, person: str) -> dict:
    """Take everything away: they cannot hear, see context, speak or act here, and nothing is routed to them."""
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden("Only a person can revoke someone's access to a conversation.")
    con.execute("""INSERT INTO conversation_permissions(conversation_id,person_id,hear,context,speak,act,revoked_at) VALUES(?,?,0,0,0,0,?)
                   ON CONFLICT(conversation_id,person_id) DO UPDATE SET hear=0, context=0, speak=0, act=0, revoked_at=excluded.revoked_at""", (conv, person, now()))
    activity_service.record(con, actor, "conversation_revoked", "channel", conv, f"{org_service.get_person(con, actor)['name']} revoked {org_service.get_person(con, person)['name']}'s access to this conversation.")
    return permissions(con, conv, person)


def addressee(con: sqlite3.Connection, conv: str, speaker: str) -> str | None:
    """Who this person was last talking to in this conversation. Kept per conversation and per person: what one person said to an employee never decides where another person's
    follow-up goes."""
    row = con.execute("SELECT addressee FROM routing_context WHERE conversation_id=? AND speaker=?", (conv, speaker)).fetchone()
    return row["addressee"] if row else None


def _remember(con: sqlite3.Connection, conv: str, speaker: str, who: str | None) -> None:
    con.execute("""INSERT INTO routing_context(conversation_id,speaker,addressee,turn,updated_at) VALUES(?,?,?,1,?)
                   ON CONFLICT(conversation_id,speaker) DO UPDATE SET addressee=excluded.addressee, turn=turn+1, updated_at=excluded.updated_at""", (conv, speaker, who, now()))


def names_for(person: dict, employee: dict | None) -> list[str]:
    """Every way someone may be called: full name, first name, aliases, and (for an AI employee) their job title."""
    first = person["name"].split()[0] if " " in person["name"] else ""
    out = [person["name"], first, *(employee["aliases"] if employee else [])]
    if person["kind"] == "agent":
        out.append(person["job_title"])
    return [n for n in dict.fromkeys(out) if n]


def entries(con: sqlite3.Connection, conv: str, members: list[str]) -> list[router.Entry]:
    out = []
    for pid in members:
        person = org_service.get_person(con, pid)
        emp = employee_service.get(con, pid) if person["kind"] == "agent" and person["origin"] == "internal" else None
        perm = permissions(con, conv, pid)
        present = emp is None or emp["lifecycle"] in policy.PRESENT_STATES
        out.append(router.Entry(pid, names_for(person, emp), person["kind"], present and not perm["revoked"], pid == config.MANAGER, perm["hear"], perm["context"], perm["speak"], perm["act"]))
    return out


def route_message(con: sqlite3.Connection, conv: str, speaker: str, text: str, source: str = "human") -> dict:
    """Who a typed message in this conversation is for. Returns {"kind", "to", "reason", "candidates"}. Stores who is being spoken to for the next message."""
    ch = chat_service.get_channel(con, conv)
    members = ch["members"]
    if ch["kind"] in ("board", "direct"):                                   # two people: the message is for the other one
        others = [entry for entry in entries(con, conv, members) if entry.id != speaker]
        agent = next((e for e in others if e.kind == "agent" and e.available and e.hear), None)
        return {"kind": "deliver" if agent else "none", "to": [agent.id] if agent else [], "reason": "A direct conversation: it is for the other person.", "candidates": []}
    decision = router.route(text, speaker, entries(con, conv, members), current=addressee(con, conv, speaker), source=source)
    if decision.kind == "sequential":
        _remember(con, conv, speaker, None)
    elif decision.addressee is not None:
        _remember(con, conv, speaker, decision.addressee)
    return {"kind": decision.kind, "to": decision.ids(), "reason": decision.reason, "candidates": decision.candidates,
            "may_act": {t["id"]: t["may_act"] for t in decision.targets}}
