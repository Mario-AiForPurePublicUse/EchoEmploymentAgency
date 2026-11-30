"""The three channels every employee has: Voice, Text, and Thinking and Execution.

Each channel has its own queue (jobs.channel), its own flags (employee_channels) and its own controls, so using one never changes another:
- Mute silences an employee's voice. It does not stop their work, their text or a call they are in.
- Interrupt voice cancels what is being said or about to be said. Their background work carries on.
- Pause work stops new execution jobs being claimed; a call stays connected. Resume undoes it.
- Cancel a task ends one job; the call and the text channel are untouched.
- Emergency stop, for one employee or everyone: no new work starts, running work is cancelled (or marked Uncertain if it may have changed something outside Echo, and listed),
  speech is cut off, the model backend is not reached, and for everyone every device's credential stops taking work. Queued and scheduled work is held, not destroyed. It does not undo
  what already happened. It stays on across a restart until a person resumes and says what to do with the held work. Sign-in and administration are not affected.

The Thinking channel shows meaningful activity (job events: steps, tools, evidence, blockers), never a model's private reasoning.
"""
import sqlite3

from app.core import meta, policy
from app.core.errors import Forbidden, Invalid
from app.core.util import now
from app.services import activity_service, employee_service, job_service, org_service


def _human(con: sqlite3.Connection, actor: str) -> None:
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden("Only a person can use these controls.")


def _flag(con: sqlite3.Connection, pid: str, channel: str, flag: str, on: bool, note: str = "") -> None:
    con.execute("""INSERT INTO employee_channels(person_id,channel,updated_at) VALUES(?,?,?) ON CONFLICT(person_id,channel) DO NOTHING""", (pid, channel, now()))
    con.execute(f"UPDATE employee_channels SET {flag}=?, note=?, version=version+1, updated_at=? WHERE person_id=? AND channel=?", (1 if on else 0, note, now(), pid, channel))


def state(con: sqlite3.Connection, pid: str) -> dict:
    """The three channels side by side. Each has its own state; none is derived from another."""
    employee_service.get(con, pid)
    flags = {(r["channel"]): r for r in con.execute("SELECT * FROM employee_channels WHERE person_id=?", (pid,))}
    out = {}
    for ch in policy.EMPLOYEE_CHANNELS:
        f = flags.get(ch)
        counts = {s: n for s, n in con.execute("SELECT state, COUNT(*) FROM jobs WHERE employee_id=? AND channel=? GROUP BY state", (pid, ch))}
        out[ch] = {"label": policy.EMPLOYEE_CHANNELS[ch], "muted": bool(f and f["muted"]), "paused": bool(f and f["paused"]), "stopped": bool(f and f["stopped"]) or job_service.stopped(con),
                   "queued": counts.get("queued", 0) + counts.get("awaiting_approval", 0), "running": counts.get("running", 0), "uncertain": counts.get("uncertain", 0)}
        out[ch]["state"] = ("stopped" if out[ch]["stopped"] else "muted" if out[ch]["muted"] else "paused" if out[ch]["paused"] else "busy" if out[ch]["running"] else "idle")
    return out


def mute(con: sqlite3.Connection, actor: str, pid: str, on: bool) -> dict:
    _human(con, actor)
    _flag(con, pid, "voice", "muted", on)
    activity_service.record(con, actor, "voice_muted" if on else "voice_unmuted", "person", pid, f"{org_service.get_person(con, actor)['name']} {'muted' if on else 'unmuted'} {org_service.get_person(con, pid)['name']}'s voice.")
    return state(con, pid)


def interrupt_voice(con: sqlite3.Connection, actor: str, pid: str) -> dict:
    """Stop what the employee is saying or about to say. Only voice jobs end."""
    _human(con, actor)
    ended = job_service.stop_employee(con, pid, "Voice interrupted by a person.", channel="voice")
    activity_service.record(con, actor, "voice_interrupted", "person", pid, f"{org_service.get_person(con, actor)['name']} interrupted {org_service.get_person(con, pid)['name']}'s voice ({ended} cancelled).")
    return {"cancelled": ended, "channels": state(con, pid)}


def pause_work(con: sqlite3.Connection, actor: str, pid: str, on: bool) -> dict:
    _human(con, actor)
    _flag(con, pid, "execution", "paused", on)
    activity_service.record(con, actor, "work_paused" if on else "work_resumed", "person", pid, f"{org_service.get_person(con, actor)['name']} {'paused' if on else 'resumed'} {org_service.get_person(con, pid)['name']}'s work.")
    return state(con, pid)


def cancel_task(con: sqlite3.Connection, actor: str, jid: int) -> dict:
    _human(con, actor)
    job = job_service.cancel(con, jid, actor)
    activity_service.record(con, actor, "job_cancelled", "job", jid, f"{org_service.get_person(con, actor)['name']} cancelled {job['key']}.")
    return job


def emergency_stop(con: sqlite3.Connection, actor: str, pid: str | None = None) -> dict:
    """Stop now, for one employee or for everyone. The answer says exactly what was and was not stopped."""
    _human(con, actor)
    from app.services import device_service, meeting_service
    if pid:
        for ch in policy.EMPLOYEE_CHANNELS:
            _flag(con, pid, ch, "stopped", True, "Emergency stop")
        out = job_service.halt(con, pid)
        who = org_service.get_person(con, pid)["name"]
        out["devices_suspended"] = 0                                    # a device is shared by many employees: only stopping everyone suspends devices
    else:
        meta.put(con, meta.EMERGENCY_STOP, "1")
        out = job_service.halt(con)
        out["devices_suspended"] = device_service.suspend_all(con)
        who = "everyone"
    out["speakers_cut_off"] = meeting_service.cut_off_everyone(con)
    out["money"] = job_service.reconcile_money(con)                  # holds of work that ended: given back if nothing was sent, counted in full if it may have been
    out["ended"] = out["cancelled"] + len(out["uncertain"])
    out["not_stopped"] = [f"{k} may already have changed something outside Echo" for k in out["uncertain"]]
    activity_service.record(con, actor, "emergency_stop", "person", pid or "all",
                            f"{org_service.get_person(con, actor)['name']} used the emergency stop for {who}: {out['cancelled']} running jobs cancelled, {len(out['uncertain'])} uncertain"
                            + (f" ({', '.join(out['uncertain'])})" if out["uncertain"] else "") + f", {out['held']} held, {out['devices_suspended']} devices suspended, {len(out['speakers_cut_off'])} speakers cut off.")
    return out


def clear_emergency_stop(con: sqlite3.Connection, actor: str, pid: str | None = None, held: str | None = None) -> dict:
    """Resume. Nothing restarts by itself and a restart of Echo does not do this: a person says so, and says what to do with the work that was held ("release" or "cancel")."""
    _human(con, actor)
    waiting = job_service.held_count(con, pid)
    if waiting and held not in ("release", "cancel"):
        raise Invalid(f"{waiting} job{'s were' if waiting != 1 else ' was'} held by the stop. Say whether to release them (they run again) or cancel them.")
    cancelled = job_service.cancel_held(con, pid, org_service.get_person(con, actor)["name"]) if waiting and held == "cancel" else 0
    from app.services import device_service
    resumed = 0
    if pid:
        for ch in policy.EMPLOYEE_CHANNELS:
            _flag(con, pid, ch, "stopped", False)
    else:
        meta.put(con, meta.EMERGENCY_STOP, "0")
        con.execute("UPDATE employee_channels SET stopped=0, version=version+1, updated_at=?", (now(),))
        resumed = device_service.resume_all(con)
    activity_service.record(con, actor, "emergency_stop_cleared", "person", pid or "all",
                            f"{org_service.get_person(con, actor)['name']} resumed {'everyone' if not pid else pid}: {waiting} held jobs {'cancelled' if held == 'cancel' else 'released'}, {resumed} devices restored.")
    return {"stopped": job_service.stopped(con), "held_cancelled": cancelled, "held_released": waiting if held == "release" else 0, "devices_restored": resumed}
