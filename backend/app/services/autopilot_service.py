"""Autopilot: one switch that lets the agents work on their own.

On, the agents carry on with their tasks without waiting to be asked. Off, they wait for Krish. Turning it on never
lifts an approval: a sensitive action still waits for Krish's decision. Who changed it, and when, is kept in the logs.

PLACEHOLDER: the switch, its record and the logs are real. Nothing runs on its own yet, because no model is
connected: the intelligence layer is told (`on_autopilot`) and a real one would start and stop the agents' work.
"""
import sqlite3

from app import intelligence
from app.core.util import now
from app.services import activity_service, org_service


def state(con: sqlite3.Connection) -> dict:
    rows = {r["key"]: r["value"] for r in con.execute("SELECT key,value FROM meta WHERE key LIKE 'autopilot%'")}
    brain = intelligence.get_backend().status()
    return {"on": rows.get("autopilot") == "on", "since": rows.get("autopilot_at"), "by": rows.get("autopilot_by"), "running": brain["connected"] and rows.get("autopilot") == "on",
            "note": "" if brain["connected"] else "No model is connected, so nothing runs on its own yet."}


def set_on(con: sqlite3.Connection, on: bool, actor: str) -> dict:
    if state(con)["on"] != on:
        for key, value in (("autopilot", "on" if on else "off"), ("autopilot_at", now()), ("autopilot_by", actor)):
            con.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        word = "on" if on else "off"
        activity_service.record(con, actor, "autopilot_changed", "autopilot", "autopilot", f"{org_service.get_person(con, actor)['name']} turned Autopilot {word}.")
        activity_service.record_decision(con, actor, "autopilot", "autopilot", "autopilot", word, "Agents work on their own." if on else "Agents wait to be asked.")
        intelligence.get_backend().on_autopilot(con, on)
    return state(con)
