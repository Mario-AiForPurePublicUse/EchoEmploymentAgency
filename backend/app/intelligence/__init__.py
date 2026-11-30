"""The intelligence layer: whatever actually thinks and answers for the project manager.

Everything else in the program talks to the project manager only through the small interface below, so a real
model can be connected later without touching sign-in, storage or the screens.

PLACEHOLDER: no model is connected yet. `NotConnected` is the only backend. Krish's messages are saved and
wait, a call invitation is recorded and goes unanswered, and nothing replies. A real backend would:
- read each message in `on_message`, write its steps to thinking_service as it works, and answer into the same
  conversation with chat_service.post;
- start and stop the agents' own work in `on_autopilot`, recording each run with usage_service.record;
- answer a call invitation in `on_call_invite` with call_service.agent_state(..., "joined" or "declined");
- ask for approval with approval_service.request before any sensitive action.
"""
import sqlite3
from typing import Protocol

from app.core import config
from app.services import chat_service, org_service, thinking_service


class ProjectManagerBackend(Protocol):
    def status(self) -> dict:
        """{'connected': bool, 'note': str}. Shown on the Home and Board Room screens."""

    def on_message(self, con: sqlite3.Connection, conversation_id: str, message: dict) -> None:
        """Called after a message has been saved."""

    def on_call_invite(self, con: sqlite3.Connection, call: dict, person_id: str) -> None:
        """Called when an agent has been invited to a call."""

    def on_autopilot(self, con: sqlite3.Connection, on: bool) -> None:
        """Called when Krish turns Autopilot on or off. A real backend starts or stops the agents' own work."""

    def on_meeting_event(self, con: sqlite3.Connection, meeting: dict, event: dict) -> None:
        """Called in a live meeting when an agent is woken: {"type": "wake" | "attention", "agent", "turn", "text", "by"}. A real backend answers
        through meeting_service.agent_speak, using the turn it was given, and may be cancelled at any moment."""


class NotConnected:
    def status(self) -> dict:
        return {"connected": False, "note": "Claude Krish is not connected to a model yet, so messages are saved and wait."}

    def on_message(self, con: sqlite3.Connection, conversation_id: str, message: dict) -> None:
        sender = org_service.get_person(con, message["from"])["name"]
        wanted = message.get("to")                      # routing decided who the message is for; an agent it is not for is not told
        for pid in chat_service.get_channel(con, conversation_id)["members"]:
            if pid != message["from"] and org_service.get_person(con, pid)["kind"] == "agent" and (wanted is None or pid in wanted):
                thinking_service.add(con, conversation_id, pid, "received", f"Received a message from {sender}.")
                thinking_service.add(con, conversation_id, pid, "waiting", "No model is connected, so nothing is thinking about it. The message is saved and waits.")

    def on_call_invite(self, con: sqlite3.Connection, call: dict, person_id: str) -> None:
        thinking_service.add(con, call["channel_id"], person_id, "call", "Was invited to a call. No model is connected, so it cannot join or speak.")

    def on_autopilot(self, con: sqlite3.Connection, on: bool) -> None:
        return None

    def on_meeting_event(self, con: sqlite3.Connection, meeting: dict, event: dict) -> None:
        verb = "was asked for its attention" if event["type"] == "attention" else "heard its name or a question put to the room"
        thinking_service.add(con, meeting["channel_id"], event["agent"], "call", f"In a meeting, it {verb}. No model is connected, so it cannot answer.")


class Closed(NotConnected):
    def __init__(self, why: str):
        self.why = why

    def status(self) -> dict:
        return {"connected": False, "note": f"{self.why} Messages are saved and wait."}


_backend: ProjectManagerBackend = NotConnected()
_off = Closed("Employee activation is switched off, so no model is reached.")
_stopped = Closed("The emergency stop is on, so no model is reached.")


def get_backend() -> ProjectManagerBackend:
    """Whatever is connected, but only while activation is on and the emergency stop is not. Otherwise a connected backend is never called, however it got there."""
    if not config.activation_enabled():
        return _off
    from app.core import meta
    from app.db.session import connect
    with connect() as con:
        return _stopped if meta.emergency_stopped(con) else _backend


def set_backend(backend: ProjectManagerBackend) -> None:
    global _backend
    _backend = backend
