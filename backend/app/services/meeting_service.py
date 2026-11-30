"""Meetings: the record of a call, and everything a call needs that is not audio.

Every call has one meeting. The meeting keeps who was there, a transcript if (and only if) everyone present agrees to it, the decisions,
action items, questions and proposed tasks raised, and notes a person reviews and finalizes. Audio is never recorded or stored.

Rules
- A transcript is written only while every person in the call has agreed to it. Someone who joins later pauses it until they agree.
- A transcript is read only by people who were in the meeting, and is removed after ECHO_TRANSCRIPT_DAYS. Notes, decisions and tasks stay.
- A suggestion is a proposal. It becomes a decision, an action or a task only when a person confirms it, and a task exists only when a person
  then creates it. Sensitive actions still need their own approval from Krish.
- Someone invited to a meeting sees that meeting. It does not open the room's earlier private conversations to them.
- Agents hear only while a call is active, only from people in it, and only through this service.

The conversation coordinator (app/voice/coordinator.py) lives in memory for the length of a call and is rebuilt from the call's participants.
"""
import json
import re
import sqlite3
from collections import Counter

from app import intelligence
from app.core import config, policy
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.util import meeting_key, now, seconds_since
from app.schemas.task import TaskIn
from app.services import activity_service, approval_service, chat_service, employee_service, job_service, org_service, task_service, thinking_service
from app.voice import coordinator as coord
from app.voice import layers, providers

COORDINATORS: dict[int, coord.Coordinator] = {}
EVENTS: dict[int, list[dict]] = {}            # what the browser must carry out: speak, cancel. Transient by design.
SPOKEN: dict[int, dict[int, str]] = {}
STOP = set("the a an and or but if then so of to in on at for with from by is are was were be been it this that these those i you we they he she as not no yes do does did have has had will would can could should just also about into over than very".split())
MAX_SEGMENT = 2000


def _row(con: sqlite3.Connection, mid: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM meetings WHERE id=?", (mid,)).fetchone()
    if row is None:
        raise NotFound("That meeting does not exist.")
    return row


def _name(con: sqlite3.Connection, pid: str) -> str:
    return org_service.get_person(con, pid)["name"]


def _in_call(con: sqlite3.Connection, mid: int, pid: str, joined: bool = False) -> bool:
    sql = "SELECT cp.state FROM call_participants cp JOIN meetings m ON m.call_id=cp.call_id WHERE m.id=? AND cp.person_id=?"
    row = con.execute(sql, (mid, pid)).fetchone()
    return bool(row) and row["state"] != "removed" and (not joined or row["state"] == "joined")


def _attended(con: sqlite3.Connection, mid: int, pid: str) -> bool:
    """Was actually in the call, and was not removed from it. Invited and never joined does not count."""
    return bool(con.execute("""SELECT 1 FROM call_participants cp JOIN meetings m ON m.call_id=cp.call_id
                               WHERE m.id=? AND cp.person_id=? AND cp.joined_at IS NOT NULL AND cp.state IN ('joined','left')""", (mid, pid)).fetchone())


def _see(con: sqlite3.Connection, row: sqlite3.Row, me: str) -> None:
    """You may see a meeting's notes if you were in it, or if you may open the room it belongs to. Neither grants the other's conversations."""
    if _in_call(con, row["id"], me):
        return
    chat_service.get_channel(con, row["channel_id"], me)


def _took_part(con: sqlite3.Connection, row: sqlite3.Row, me: str) -> None:
    if not _attended(con, row["id"], me):
        raise Forbidden("Only people who were in this meeting can read its transcript.")


def _human(con: sqlite3.Connection, pid: str) -> bool:
    return org_service.get_person(con, pid)["kind"] == "human"


def begin(con: sqlite3.Connection, call: dict) -> dict:
    """A call has started: open its meeting."""
    ch = chat_service.get_channel(con, call["channel_id"])
    title = ch["name"] if ch["kind"] == "group" else "Board Room meeting" if ch["kind"] == "board" else "Call with " + ", ".join(_name(con, m) for m in ch["members"] if m != call["started_by"])
    cur = con.execute("INSERT INTO meetings(call_id,channel_id,title,started_by,started_at,retention_days) VALUES(?,?,?,?,?,?)",
                      (call["id"], call["channel_id"], title, call["started_by"], call["started_at"], config.transcript_days()))
    return view(con, _row(con, cur.lastrowid))


def by_call(con: sqlite3.Connection, call_id: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM meetings WHERE call_id=?", (call_id,)).fetchone()
    if row is None:
        raise NotFound("That call has no meeting record.")
    return row


def view(con: sqlite3.Connection, row: sqlite3.Row) -> dict:
    ended = row["ended_at"]
    seconds = int((seconds_since(row["started_at"]) - (seconds_since(ended) if ended else 0)))
    people = [r["person_id"] for r in con.execute("SELECT person_id FROM call_participants WHERE call_id=? AND (joined_at IS NOT NULL) ORDER BY rowid", (row["call_id"],))]
    counts = {k: n for k, n in con.execute("SELECT state, COUNT(*) FROM meeting_items WHERE meeting_id=? GROUP BY state", (row["id"],))}
    return {"id": row["id"], "key": meeting_key(row["id"]), "call_id": row["call_id"], "channel_id": row["channel_id"], "title": row["title"], "started_by": row["started_by"],
            "started_at": row["started_at"], "ended_at": ended, "active": ended is None, "duration_seconds": max(0, seconds), "participants": people, "retention_days": row["retention_days"],
            "transcript_purged": bool(row["purged_at"]), "notes_state": row["summary_state"], "items_unreviewed": counts.get("proposed", 0), "items_confirmed": counts.get("confirmed", 0)}


# --- consent and the transcript --------------------------------------------------------------------------------

def consent(con: sqlite3.Connection, mid: int, me: str, transcript: bool) -> dict:
    row = _row(con, mid)
    if not _in_call(con, mid, me) or not _human(con, me):
        raise Forbidden("Only a person in the meeting can agree or decline a transcript.")
    if row["ended_at"]:
        raise Conflict("This meeting has ended.")
    con.execute("INSERT INTO meeting_consent(meeting_id,person_id,transcript,at) VALUES(?,?,?,?) ON CONFLICT(meeting_id,person_id) DO UPDATE SET transcript=excluded.transcript, at=excluded.at",
                (mid, me, int(transcript), now()))
    activity_service.record(con, me, "meeting_consent", "meeting", mid, f"{_name(con, me)} {'agreed to' if transcript else 'declined'} a written transcript of {meeting_key(mid)}.")
    return transcript_state(con, mid)


def transcript_state(con: sqlite3.Connection, mid: int) -> dict:
    """On only while every person in the call has agreed. Says who has not, so the screen can show exactly why it is paused."""
    row = _row(con, mid)
    humans = [r["person_id"] for r in con.execute("""SELECT cp.person_id FROM call_participants cp JOIN people p ON p.id=cp.person_id
                                                    WHERE cp.call_id=? AND cp.state='joined' AND p.kind='human'""", (row["call_id"],))]
    agreed = {r["person_id"] for r in con.execute("SELECT person_id FROM meeting_consent WHERE meeting_id=? AND transcript=1", (mid,))}
    waiting = [p for p in humans if p not in agreed]
    return {"active": bool(humans) and not waiting and row["ended_at"] is None, "waiting_for": waiting, "agreed": [p for p in humans if p in agreed],
            "audio_recorded": False, "note": "Audio is never recorded. Only a written transcript, and only with everyone's agreement."}


def add_segment(con: sqlite3.Connection, mid: int, me: str, text: str, source: str = "speech", store: bool = True, final: bool = True) -> dict:
    """What a person said. It is kept only while the transcript is on, and it reaches the agents in the call either way.
    Only a final transcript of a person's own speech is acted on. A partial one (the recognizer may still change it) and anything marked synthesized (a voice reading out text, heard
    again through a microphone) is neither stored nor routed: nobody is woken by it and no action can come from it."""
    row = _row(con, mid)
    if row["ended_at"]:
        raise Conflict("This meeting has ended.")
    if not _in_call(con, mid, me, joined=True):
        raise Forbidden("Only someone in the call can add to it.")
    text = " ".join(text.split())
    if not text or len(text) > MAX_SEGMENT:
        raise Invalid(f"What was said must be between 1 and {MAX_SEGMENT} characters.")
    state = transcript_state(con, mid)
    c = _coordinator(con, row)
    if not final or source == "synthesized":
        return {"stored": False, "transcript": state, "turn": c.turn, "woke": [], "clarify": None, "ignored": "partial" if not final else "synthesized"}
    stored = bool(store and source in ("speech", "agent") and state["active"])
    turn = c.turn
    if stored:
        con.execute("INSERT INTO transcript_segments(meeting_id,person_id,at,text,source,turn) VALUES(?,?,?,?,?,?)", (mid, me, now(), text, source, turn))
    wake, clarify = [], None
    if _human(con, me):
        for a in c.hear(me, text, human=True):
            if a["do"] == "wake":
                wake.append(a["agent"])
                intelligence.get_backend().on_meeting_event(con, view(con, row), {"type": "wake", "agent": a["agent"], "reason": a["reason"], "turn": a["turn"], "text": text, "by": me})
            elif a["do"] == "clarify":                  # a name that fits more than one person: nobody is woken, and the room is told to ask who was meant
                clarify = {"candidates": a["candidates"], "reason": a["reason"]}
                _emit(mid, [a], con)
    return {"stored": stored, "transcript": state, "turn": c.turn, "woke": wake, "clarify": clarify}


def segments(con: sqlite3.Connection, mid: int, me: str, after: int = 0, limit: int = 200) -> dict:
    row = _row(con, mid)
    _took_part(con, row, me)
    if row["purged_at"] or (row["ended_at"] and seconds_since(row["ended_at"]) > row["retention_days"] * 86400):       # past its retention, gone or not yet swept
        return {"items": [], "next_cursor": after, "purged": True}
    rows = con.execute("SELECT * FROM transcript_segments WHERE meeting_id=? AND id>? ORDER BY id LIMIT ?", (mid, after, limit)).fetchall()
    return {"items": [{"id": r["id"], "person": r["person_id"], "at": r["at"], "text": r["text"], "source": r["source"]} for r in rows],
            "next_cursor": rows[-1]["id"] if rows else after, "purged": bool(row["purged_at"])}


# --- the coordinator in a live meeting ----------------------------------------------------------------------------

def _coordinator(con: sqlite3.Connection, row: sqlite3.Row) -> coord.Coordinator:
    """The coordinator for a live meeting, kept in step with the call: who is in it, what each may do, and the ways each can be called (name, aliases, job title),
    which are the same ones typed messages use. Someone who left or lost access mid-speech is cut off here."""
    from app.services import routing_service
    agents, humans = [], []
    for r in con.execute("""SELECT cp.person_id, cp.state, cp.muted, p.name, p.kind, p.job_title, e.aliases, e.lifecycle FROM call_participants cp JOIN people p ON p.id=cp.person_id
                            LEFT JOIN employees e ON e.person_id=cp.person_id WHERE cp.call_id=? AND p.origin='internal'""", (row["call_id"],)):
        if r["kind"] == "human":
            humans.append(routing_service.router.Entry(r["person_id"], routing_service.names_for({"name": r["name"], "kind": "human", "job_title": r["job_title"]}, None), "human"))
            continue
        perm = routing_service.permissions(con, f"call:{row['call_id']}", r["person_id"])
        present = r["lifecycle"] in policy.PRESENT_STATES
        agents.append(coord.Agent(r["person_id"], r["name"], coordinator=r["person_id"] == config.MANAGER, connected=r["state"] == "joined" and present, muted=bool(r["muted"]),
                                  active=employee_service.is_working(con, r["person_id"]) and not job_service.channel_flag(con, r["person_id"], "voice", "stopped"),
                                  aliases=tuple(json.loads(r["aliases"] or "[]")) + ((r["job_title"],) if r["job_title"] else ()), may_speak=perm["speak"], may_act=perm["act"],
                                  revoked=perm["revoked"] or not present))
    c = COORDINATORS.get(row["id"])
    if c is None:
        c = COORDINATORS[row["id"]] = coord.Coordinator(agents)
    else:
        for a in agents:                       # people may have been invited or may have left since the coordinator was made
            known = c.agents.setdefault(a.id, a)
            if known.connected and not a.connected:
                _emit(row["id"], c.disconnect(a.id), con)          # whatever it was saying stops, and the floor is free
            elif not known.connected and a.connected:
                c.reconnect(a.id)
            was_active, known.active = known.active, a.active
            known.muted, known.aliases = a.muted, a.aliases
            if was_active and not a.active:
                _emit(row["id"], c.disconnect(a.id), con)         # an employee who stopped being allowed to work is cut off mid-speech, like one who left
                known.connected = a.connected                     # still in the call if it is, but `active` is false, so it can neither be woken nor speak
            known.may_speak, known.may_act = a.may_speak, a.may_act
            if a.revoked and not known.revoked:
                _emit(row["id"], c.revoke(a.id), con)
    c.humans = humans
    return c


def cut_off_everyone(con: sqlite3.Connection) -> list[str]:
    """The emergency stop reached the voice: bring every live meeting's coordinator up to date now, so anyone who is speaking is cut off and no answer waits to be said.
    Returns who was cut off."""
    cut = []
    for mid, c in list(COORDINATORS.items()):
        speaking = c.floor if c.floor in c.agents else None
        row = con.execute("SELECT * FROM meetings WHERE id=?", (mid,)).fetchone()
        if row is not None:
            _coordinator(con, row)
        if speaking and c.floor != speaking:
            cut.append(speaking)
        if row is not None:
            _after_floor_change(con, row)
    return cut


def revoke_everywhere(con: sqlite3.Connection, person: str) -> None:
    """An employee lost access (suspended, retired): cut them off in every live meeting at once, so nothing they were saying is heard and late audio is refused."""
    from app.services import media_service
    media_service.revoke_everywhere(con, person, "access withdrawn")
    for mid, c in COORDINATORS.items():
        if person in c.agents:
            _emit(mid, c.revoke(person), con)


def state(con: sqlite3.Connection, mid: int, me: str) -> dict:
    """Everything the call screen shows about the meeting, in one answer: who is doing what, consent, and what is and is not connected."""
    row = _row(con, mid)
    _see(con, row, me)
    c = _coordinator(con, row)
    _emit(mid, c.tick(), con)                   # a speaker who has gone past the speaking lease loses the floor, and an answer that waited too long is dropped
    consents = {r["person_id"]: bool(r["transcript"]) for r in con.execute("SELECT person_id, transcript FROM meeting_consent WHERE meeting_id=?", (mid,))}
    people = []
    for r in con.execute("""SELECT cp.person_id, cp.state, cp.muted, p.kind, p.origin FROM call_participants cp JOIN people p ON p.id=cp.person_id WHERE cp.call_id=? ORDER BY cp.rowid""", (row["call_id"],)):
        agent = r["kind"] == "agent"
        activity = (c.activity(r["person_id"]) if r["person_id"] in c.agents else "disconnected") if agent else ("muted" if r["muted"] else "listening" if r["state"] == "joined" else "disconnected")
        people.append({"id": r["person_id"], "kind": r["kind"], "call_state": r["state"], "muted": bool(r["muted"]), "activity": activity, "activity_label": policy.ACTIVITY_STATES[activity],
                       "consent": consents.get(r["person_id"]) if r["kind"] == "human" else None})
    return {"meeting": view(con, row), "people": people, "transcript": transcript_state(con, mid), "turn": c.turn, "speaker": c.floor, "providers": providers.status(),
            "brain": intelligence.get_backend().status(), "direct_layer": layers.direct.status(), "max_people": policy.MAX_MEETING_PEOPLE}


def attention(con: sqlite3.Connection, mid: int, me: str, agent: str) -> dict:
    """A person asks an agent for its attention, like raising a hand. If nothing is connected to answer, that is said, not hidden."""
    row = _row(con, mid)
    if row["ended_at"] or not _in_call(con, mid, me, joined=True):
        raise Forbidden("Only someone in the call can ask for an agent's attention.")
    if not _in_call(con, mid, agent):
        raise Invalid(f"{_name(con, agent)} is not in this meeting.")
    c = _coordinator(con, row)
    actions = c.request_attention(agent)
    woke = any(a["do"] == "wake" for a in actions)
    if woke:
        intelligence.get_backend().on_meeting_event(con, view(con, row), {"type": "attention", "agent": agent, "turn": c.turn, "by": me})
    activity_service.record(con, me, "meeting_attention", "meeting", mid, f"{_name(con, me)} asked for {_name(con, agent)}'s attention in {meeting_key(mid)}.")
    return {"requested": woke, "answering": bool(woke and intelligence.get_backend().status()["connected"]), "note": "" if intelligence.get_backend().status()["connected"] else
            f"{_name(con, agent)} is not connected to a model, so it cannot answer yet."}


def set_muted(con: sqlite3.Connection, mid: int, me: str, muted: bool) -> dict:
    row = _row(con, mid)
    if not _in_call(con, mid, me, joined=True):
        raise Forbidden("Only someone in the call can mute themselves.")
    if not muted and con.execute("SELECT moderated FROM call_participants WHERE call_id=? AND person_id=?", (row["call_id"], me)).fetchone()["moderated"]:
        raise Forbidden("A moderator muted you, so only a moderator can unmute you.")
    con.execute("UPDATE call_participants SET muted=? WHERE call_id=? AND person_id=?", (int(muted), row["call_id"], me))
    _after_floor_change(con, row)
    return {"muted": muted}


# --- the speaking floor: who can see it, who can change it ---------------------------------------------------

def _moderator(con: sqlite3.Connection, row: sqlite3.Row, me: str) -> None:
    from app.services import call_service
    call_service._may_run(con, con.execute("SELECT * FROM calls WHERE id=?", (row["call_id"],)).fetchone(), me)


def _live(con: sqlite3.Connection, mid: int) -> sqlite3.Row:
    row = _row(con, mid)
    if row["ended_at"]:
        raise Conflict("This meeting has ended.")
    return row


def _after_floor_change(con: sqlite3.Connection, row: sqlite3.Row) -> None:
    """The floor, or someone's right to speak, changed: the media layer is told now, so a voice that lost the floor is silenced at the server and its older credentials stop matching."""
    from app.services import media_service
    media_service.sync_publishers(con, row["call_id"])


def live_floors(con: sqlite3.Connection) -> list[dict]:
    """Every call running now: who has the floor, who is waiting or asked, and who may speak. For the administrator's overview."""
    out = []
    for row in con.execute("SELECT * FROM meetings WHERE ended_at IS NULL").fetchall():
        c = _coordinator(con, row)
        out.append({"meeting_id": row["id"], "call_id": row["call_id"], "channel_id": row["channel_id"], **c.view(),
                    "agents": [{"id": a.id, "may_speak": a.may_speak, "active": a.active, "connected": a.connected, "muted": a.muted, "revoked": a.revoked} for a in c.agents.values()]})
    return out


def floor_state(con: sqlite3.Connection, mid: int, me: str) -> dict:
    """Who has the floor, how long they may keep it, who is waiting, who asked, and who may speak at all. Anyone who may see the meeting may look."""
    row = _row(con, mid)
    _see(con, row, me)
    c = _coordinator(con, row)
    _emit(mid, c.tick(), con)
    agents = [{"id": a.id, "name": a.name, "may_speak": a.may_speak, "active": a.active, "connected": a.connected, "muted": a.muted, "revoked": a.revoked} for a in c.agents.values()]
    try:
        _moderator(con, row, me)
        moderator = True
    except Forbidden:
        moderator = False
    return {**c.view(), "agents": agents, "moderator": moderator, "ended": bool(row["ended_at"])}


def request_floor(con: sqlite3.Connection, mid: int, me: str) -> dict:
    """Raise a hand. Only for oneself, and only from inside the call."""
    row = _live(con, mid)
    if not _in_call(con, mid, me, joined=True):
        raise Forbidden("Only someone who has joined the call can ask for the floor.")
    actions = _coordinator(con, row).request_floor(me)
    activity_service.record(con, me, "floor_requested", "meeting", mid, f"{_name(con, me)} asked for the floor in {meeting_key(mid)}.")
    return {"requested": True, "actions": actions}


def grant_floor(con: sqlite3.Connection, mid: int, by: str, agent: str) -> list[dict]:
    """A moderator lets an agent speak in this call. An answer it already prepared for the current turn goes into the queue."""
    from app.services import routing_service
    row = _live(con, mid)
    _moderator(con, row, by)
    if _human(con, agent) or not _in_call(con, mid, agent):
        raise Invalid(f"{_name(con, agent)} is not an agent in this call.")
    routing_service.set_permissions(con, by, f"call:{row['call_id']}", agent, speak=True)
    c = _coordinator(con, row)
    c.clear_requests(agent)
    actions = c.grant_speak(agent)
    _emit(mid, actions, con)
    _after_floor_change(con, row)
    activity_service.record(con, by, "floor_granted", "meeting", mid, f"{_name(con, by)} let {_name(con, agent)} speak in {meeting_key(mid)}.")
    return actions


def revoke_floor(con: sqlite3.Connection, mid: int, by: str, agent: str) -> list[dict]:
    from app.services import routing_service
    row = _live(con, mid)
    _moderator(con, row, by)
    if _human(con, agent) or not _in_call(con, mid, agent):
        raise Invalid(f"{_name(con, agent)} is not an agent in this call.")
    routing_service.set_permissions(con, by, f"call:{row['call_id']}", agent, speak=False)
    actions = _coordinator(con, row).revoke_floor(agent)
    _emit(mid, actions, con)
    for a in actions:
        if a["do"] == "cancel":
            layers.direct.cancel(mid, a["agent"], _coordinator(con, row).turn)
    _after_floor_change(con, row)
    activity_service.record(con, by, "floor_revoked", "meeting", mid, f"{_name(con, by)} stopped {_name(con, agent)} speaking in {meeting_key(mid)}.")
    return actions


def invite_to_speak(con: sqlite3.Connection, mid: int, by: str, agent: str) -> list[dict]:
    """A moderator asks an agent to contribute. It is woken like anyone invited; it may still not speak unless it is allowed to."""
    row = _live(con, mid)
    _moderator(con, row, by)
    c = _coordinator(con, row)
    actions = c.invite(agent)
    if actions:
        intelligence.get_backend().on_meeting_event(con, view(con, row), {"type": "attention", "agent": agent, "turn": c.turn, "by": by})
    activity_service.record(con, by, "floor_invited", "meeting", mid, f"{_name(con, by)} invited {_name(con, agent)} to speak in {meeting_key(mid)}.")
    return actions


def interrupt_speaker(con: sqlite3.Connection, mid: int, by: str) -> list[dict]:
    """Cut off the AI voice that is speaking, and everything waiting behind it."""
    row = _live(con, mid)
    _moderator(con, row, by)
    c = _coordinator(con, row)
    actions = c.interrupt()
    _emit(mid, actions, con)
    for a in actions:
        if a["do"] == "cancel":
            layers.direct.cancel(mid, a["agent"], c.turn)
    _after_floor_change(con, row)
    activity_service.record(con, by, "floor_interrupted", "meeting", mid, f"{_name(con, by)} interrupted the speaker in {meeting_key(mid)}.")
    return actions


def clear_requests(con: sqlite3.Connection, mid: int, by: str) -> int:
    row = _live(con, mid)
    _moderator(con, row, by)
    return _coordinator(con, row).clear_requests()


def moderate(con: sqlite3.Connection, mid: int, by: str, person: str, action: str) -> dict:
    """Mute or unmute someone for everyone, or remove them from the call. A person muted this way cannot unmute themselves."""
    from app.services import call_service
    row = _live(con, mid)
    _moderator(con, row, by)
    if action in ("mute", "unmute"):
        if not _in_call(con, mid, person):
            raise Invalid(f"{_name(con, person)} is not in this call.")
        con.execute("UPDATE call_participants SET muted=?, moderated=? WHERE call_id=? AND person_id=?", (int(action == "mute"), int(action == "mute"), row["call_id"], person))
        _after_floor_change(con, row)
        if action == "mute" and not _human(con, person):
            _emit(mid, _coordinator(con, row).revoke_floor(person), con)
        activity_service.record(con, by, "call_moderated", "meeting", mid, f"{_name(con, by)} {action}d {_name(con, person)} in {meeting_key(mid)}.")
        return {"person": person, "muted": action == "mute"}
    if action == "remove":
        call_service.remove(con, row["call_id"], by, person)               # also ends the person's media credentials
        _coordinator(con, row)
        return {"person": person, "removed": True}
    raise Invalid("Choose mute, unmute or remove.")


def human_speaking(con: sqlite3.Connection, mid: int, me: str) -> dict:
    """A person has started to speak. Whoever is speaking is cut off at once, and everything prepared for the old turn is dropped."""
    row = _row(con, mid)
    if row["ended_at"] or not _in_call(con, mid, me, joined=True):
        raise Forbidden("Only someone in the call can speak in it.")
    c = _coordinator(con, row)
    actions = c.start_speaking(me)
    _emit(mid, actions, con)
    for a in actions:
        if a["do"] == "cancel":
            layers.direct.cancel(mid, a["agent"], c.turn)
    return {"turn": c.turn, "cancelled": [a["agent"] for a in actions if a["do"] == "cancel"]}


def _emit(mid: int, actions: list[dict], con: sqlite3.Connection | None = None) -> None:
    out = EVENTS.setdefault(mid, [])
    for a in actions:
        if a["do"] == "clarify":
            out.append({"id": len(out) + 1, "type": "clarify", "candidates": a["candidates"], "reason": a["reason"]})
        if a["do"] in ("speak", "cancel"):
            ev = {"id": len(out) + 1, "type": a["do"], "agent": a["agent"], "token": a.get("token"), "turn": a.get("turn"), "text": a.get("text", "")}
            if a["do"] == "speak" and con is not None:
                ev["voice"] = org_service.get_person(con, a["agent"])["voice"]
                SPOKEN.setdefault(mid, {})[a["token"]] = a["text"]
            out.append(ev)


def agent_speak(con: sqlite3.Connection, mid: int, agent: str, text: str, turn: int, relevance: float = 1.0) -> list[dict]:
    """The direct layer has a spoken response ready. The coordinator decides whether, and when, it is said. Returns what was decided."""
    row = _row(con, mid)
    if row["ended_at"]:
        raise Conflict("This meeting has ended.")
    actions = _coordinator(con, row).propose(agent, layers.clip(text), turn, relevance)
    _emit(mid, actions, con)
    return actions


def agent_update(con: sqlite3.Connection, mid: int, agent: str, update: layers.Update, turn: int) -> list[dict]:
    """The background layer has something to report. Only a progress update, a verified finding, an action summary or an explanation can be
    spoken. Reasoning, tool output and logs are dropped here, so they can never reach the voice."""
    words = layers.speakable(update)
    if words is None:
        return [{"do": "drop", "agent": agent, "reason": f"{update.kind} is internal and is not spoken"}]
    return agent_speak(con, mid, agent, words, turn, relevance=1.0)


def spoken(con: sqlite3.Connection, mid: int, agent: str, token: int, me: str | None = None) -> list[dict]:
    """The browser finished speaking a response. That is written to the transcript, and the next waiting response may go.
    `me` is the person whose browser reports it; they must be in the call, and the meeting must be running."""
    row = _row(con, mid)
    if me is not None and (row["ended_at"] or not _in_call(con, mid, me, joined=True)):
        raise Forbidden("Only someone in the call can report what was spoken in it.")
    text = SPOKEN.get(mid, {}).pop(token, "")
    if text and transcript_state(con, mid)["active"]:
        con.execute("INSERT INTO transcript_segments(meeting_id,person_id,at,text,source,turn) VALUES(?,?,?,?,?,?)", (mid, agent, now(), text, "agent", _coordinator(con, row).turn))
    actions = _coordinator(con, row).finished(agent)
    _emit(mid, actions, con)
    return actions


def events(mid: int, after: int = 0) -> dict:
    items = [e for e in EVENTS.get(mid, []) if e["id"] > after]
    return {"events": items, "next_cursor": items[-1]["id"] if items else after}


# --- decisions, actions, questions and proposed tasks: proposals until a person confirms ---------------------------------

def _item(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "kind": r["kind"], "kind_label": policy.MEETING_ITEM_KINDS[r["kind"]], "text": r["text"], "owner": r["owner_id"], "proposed_by": r["proposed_by"],
            "state": r["state"], "task_id": r["task_id"], "created_at": r["created_at"], "reviewed_by": r["reviewed_by"], "reviewed_at": r["reviewed_at"]}


def propose(con: sqlite3.Connection, mid: int, kind: str, text: str, owner: str | None, by: str) -> dict:
    row = _row(con, mid)
    if kind not in policy.MEETING_ITEM_KINDS:
        raise Invalid(f"Choose one of: {', '.join(policy.MEETING_ITEM_KINDS)}.")
    if not _in_call(con, mid, by):
        raise Forbidden("Only someone in the meeting can propose something in it.")
    text = " ".join(text.split())
    if not text or len(text) > 500:
        raise Invalid("Say what is proposed in 1 to 500 characters.")
    if owner:
        org_service.get_person(con, owner)
    cur = con.execute("INSERT INTO meeting_items(meeting_id,kind,text,owner_id,proposed_by,created_at) VALUES(?,?,?,?,?,?)", (mid, kind, text, owner, by, now()))
    activity_service.record(con, by, "meeting_proposed", "meeting", mid, f"{_name(con, by)} proposed a {policy.MEETING_ITEM_KINDS[kind].lower()} in {meeting_key(mid)}: {text[:80]}. It needs a person's decision.")
    return _item(con.execute("SELECT * FROM meeting_items WHERE id=?", (cur.lastrowid,)).fetchone())


def _item_row(con: sqlite3.Connection, iid: int) -> sqlite3.Row:
    r = con.execute("SELECT * FROM meeting_items WHERE id=?", (iid,)).fetchone()
    if r is None:
        raise NotFound("That item does not exist.")
    return r


def review(con: sqlite3.Connection, iid: int, decision: str, by: str) -> dict:
    """A person confirms or rejects a proposal. Nothing else can."""
    r = _item_row(con, iid)
    if decision not in ("confirm", "reject"):
        raise Invalid("Choose Confirm or Reject.")
    if not _human(con, by) or not _in_call(con, r["meeting_id"], by):
        raise Forbidden("Only a person who was in the meeting can confirm or reject what was proposed in it.")
    if r["state"] != "proposed":
        raise Conflict("This was already decided. Nothing was changed.")
    state = "confirmed" if decision == "confirm" else "rejected"
    con.execute("UPDATE meeting_items SET state=?, reviewed_by=?, reviewed_at=? WHERE id=?", (state, by, now(), iid))
    activity_service.record_decision(con, by, "meeting_item", "meeting", r["meeting_id"], state, r["text"][:200])
    activity_service.record(con, by, "meeting_reviewed", "meeting", r["meeting_id"], f"{_name(con, by)} {state} a proposed {policy.MEETING_ITEM_KINDS[r['kind']].lower()} in {meeting_key(r['meeting_id'])}.")
    return _item(_item_row(con, iid))


def make_task(con: sqlite3.Connection, iid: int, by: str) -> dict:
    """Turn a confirmed action or proposed task into a task. A separate, deliberate step: confirming it did not do this."""
    r = _item_row(con, iid)
    if r["kind"] not in ("task", "action"):
        raise Invalid("Only an action item or a proposed task can become a task.")
    if r["state"] != "confirmed":
        raise Invalid("Confirm it first. A proposal does not become a task by itself.")
    if r["task_id"]:
        raise Conflict("A task was already made from this.")
    if not _human(con, by) or not _in_call(con, r["meeting_id"], by):
        raise Forbidden("Only a person who was in the meeting can create a task from it.")
    task = task_service.create_task(con, TaskIn(title=r["text"][:200], description=f"From {meeting_key(r['meeting_id'])}, confirmed by {_name(con, r['reviewed_by'] or by)}.", owner_id=r["owner_id"]), by)
    con.execute("UPDATE meeting_items SET task_id=? WHERE id=?", (task["id"], iid))
    return {"item": _item(_item_row(con, iid)), "task": task}


# --- the end of a meeting, its notes, and its history --------------------------------------------------------------------

def finish(con: sqlite3.Connection, call_id: int) -> None:
    """The call ended. Close the meeting and leave its notes as a draft for a person to review."""
    row = con.execute("SELECT * FROM meetings WHERE call_id=?", (call_id,)).fetchone()
    if row is None or row["ended_at"]:
        return
    con.execute("UPDATE meetings SET ended_at=?, summary_state='draft' WHERE id=?", (now(), row["id"]))
    COORDINATORS.pop(row["id"], None)
    EVENTS.pop(row["id"], None)
    SPOKEN.pop(row["id"], None)


def notes(con: sqlite3.Connection, mid: int, me: str) -> dict:
    """The meeting notes, assembled from what was recorded. Not written by a model: it lists, it does not interpret."""
    row = _row(con, mid)
    _see(con, row, me)
    v = view(con, row)
    items = [_item(r) for r in con.execute("SELECT * FROM meeting_items WHERE meeting_id=? ORDER BY id", (mid,))]
    there = _attended(con, mid, me)
    words = Counter(w for r in con.execute("SELECT text FROM transcript_segments WHERE meeting_id=?", (mid,)) for w in re.findall(r"[a-z]{4,}", r["text"].lower()) if w not in STOP) if there else Counter()       # topics come from the transcript, so only people who were there see them
    pending = [a for a in approval_service.list_approvals(con, "pending") if a["requested_at"] >= row["started_at"]]
    final = json.loads(row["summary"]) if row["summary_state"] == "final" else None
    if final and not there:
        final["topics"] = []
    return {"meeting": v, "participants": [{"id": p, "name": _name(con, p)} for p in v["participants"]], "topics": [w for w, _ in words.most_common(6)],
            "decisions": [i for i in items if i["kind"] == "decision"], "action_items": [i for i in items if i["kind"] == "action"], "proposed_tasks": [i for i in items if i["kind"] == "task"],
            "open_questions": [i for i in items if i["kind"] == "question" and i["state"] != "rejected"],
            "required_approvals": [{"id": a["id"], "summary": a["summary"], "action": a["action_label"]} for a in pending], "needs_review": v["items_unreviewed"],
            "transcript_available": bool(not row["purged_at"] and there and con.execute("SELECT 1 FROM transcript_segments WHERE meeting_id=? LIMIT 1", (mid,)).fetchone()),
            "state": row["summary_state"], "final": final, "generated": "Assembled from what was recorded. Topics come from the transcript, if there is one. A person reviews it before it is final."}


def finalize(con: sqlite3.Connection, mid: int, by: str, text: str = "") -> dict:
    """A person signs off the notes. Every proposal must have been decided first, so nothing unreviewed is ever filed as final."""
    row = _row(con, mid)
    if not row["ended_at"]:
        raise Conflict("The meeting is still running. Finalize the notes after it ends.")
    if not _human(con, by) or not _in_call(con, mid, by):
        raise Forbidden("Only a person who was in the meeting can finalize its notes.")
    if row["summary_state"] == "final":
        raise Conflict("These notes were already finalized.")
    open_items = con.execute("SELECT COUNT(*) FROM meeting_items WHERE meeting_id=? AND state='proposed'", (mid,)).fetchone()[0]
    if open_items:
        raise Invalid(f"{open_items} proposed item{'s' if open_items != 1 else ''} still need{'s' if open_items == 1 else ''} a decision. Confirm or reject each one first.")
    snapshot = {k: v for k, v in notes(con, mid, by).items() if k not in ("meeting", "state", "final", "transcript_available")}
    snapshot["note"] = text.strip()[:2000]
    con.execute("UPDATE meetings SET summary=?, summary_state='final', summary_by=?, summary_at=? WHERE id=?", (json.dumps(snapshot), by, now(), mid))
    activity_service.record(con, by, "meeting_finalized", "meeting", mid, f"{_name(con, by)} finalized the notes of {meeting_key(mid)}.")
    return notes(con, mid, by)


def list_for_channel(con: sqlite3.Connection, cid: str, me: str, limit: int = 20) -> list[dict]:
    """The meetings of a room, newest first, for anyone who may open that room."""
    chat_service.get_channel(con, cid, me)
    return [view(con, r) for r in con.execute("SELECT * FROM meetings WHERE channel_id=? ORDER BY id DESC LIMIT ?", (cid, limit))]


def resume_context(con: sqlite3.Connection, cid: str, me: str) -> dict | None:
    """What was agreed last time in this room, so a new call or a text conversation can pick up from there. Only notes, never another meeting's transcript."""
    for m in list_for_channel(con, cid, me, 5):
        if not m["active"] and m["notes_state"] != "none":
            n = notes(con, m["id"], me)
            return {"meeting": m, "decisions": n["decisions"], "action_items": n["action_items"], "open_questions": n["open_questions"], "state": n["state"]}
    return None


# --- performance, usage and retention -----------------------------------------------------------------------------------

def record_metric(con: sqlite3.Connection, mid: int, kind: str, value: float, person: str | None = None, detail: str = "", by: str | None = None) -> None:
    row = _row(con, mid)
    if by is not None and (row["ended_at"] or not _in_call(con, mid, by, joined=True)):
        raise Forbidden("Only someone in the call can add to its measurements.")
    con.execute("INSERT INTO meeting_metrics(meeting_id,at,kind,value,person_id,detail) VALUES(?,?,?,?,?,?)", (mid, now(), kind, float(value), person, detail))


def metrics(con: sqlite3.Connection, mid: int, me: str) -> dict:
    row = _row(con, mid)
    _see(con, row, me)
    out = {"duration_seconds": view(con, row)["duration_seconds"], "measured": {}}
    for kind in {r["kind"] for r in con.execute("SELECT DISTINCT kind FROM meeting_metrics WHERE meeting_id=?", (mid,))}:
        values = sorted(r["value"] for r in con.execute("SELECT value FROM meeting_metrics WHERE meeting_id=? AND kind=?", (mid, kind)))
        out["measured"][kind] = {"count": len(values), "average": round(sum(values) / len(values), 1), "p95": values[min(len(values) - 1, int(len(values) * 0.95))], "max": values[-1]}
    out["note"] = "" if out["measured"] else "Nothing has been measured. Response times need a connected model, recognizer and voice."
    return out


def purge_expired(con: sqlite3.Connection) -> int:
    """Remove the transcripts of meetings past their retention. Notes, decisions, tasks and the record that the meeting happened stay."""
    removed = 0
    for r in con.execute("SELECT id, ended_at, retention_days FROM meetings WHERE ended_at IS NOT NULL AND purged_at IS NULL").fetchall():
        if seconds_since(r["ended_at"]) > r["retention_days"] * 86400:
            con.execute("DELETE FROM transcript_segments WHERE meeting_id=?", (r["id"],))
            con.execute("UPDATE meetings SET purged_at=? WHERE id=?", (now(), r["id"]))
            activity_service.record(con, "system", "transcript_purged", "meeting", r["id"], f"The transcript of {meeting_key(r['id'])} was removed after {r['retention_days']} days.")
            removed += 1
    if removed:
        con.commit()
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")          # the removed words must not linger in the write-ahead log either
    return removed
