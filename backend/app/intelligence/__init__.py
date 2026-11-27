"""The intelligence layer: whatever actually thinks and answers for the project manager.

Everything else in the program talks to the project manager only through the small interface below, so a real
model can be connected later without touching sign-in, storage or the screens.

PLACEHOLDER: no model is connected yet. `NotConnected` is the only backend. Krish's messages are saved and
wait, and nothing replies. A real backend would read the message, write a reply into the same conversation
with chat_service.post, and ask for approval with approval_service.request before any sensitive action.
"""
import sqlite3
from typing import Protocol


class ProjectManagerBackend(Protocol):
    def status(self) -> dict:
        """{'connected': bool, 'note': str}. Shown on the Home and Board Room screens."""

    def on_message(self, con: sqlite3.Connection, conversation_id: str, message: dict) -> None:
        """Called after Krish's message has been saved."""


class NotConnected:
    def status(self) -> dict:
        return {"connected": False, "note": "Claude Krish is not connected to a model yet, so messages are saved and wait."}

    def on_message(self, con: sqlite3.Connection, conversation_id: str, message: dict) -> None:
        return None


_backend: ProjectManagerBackend = NotConnected()


def get_backend() -> ProjectManagerBackend:
    return _backend


def set_backend(backend: ProjectManagerBackend) -> None:
    global _backend
    _backend = backend
