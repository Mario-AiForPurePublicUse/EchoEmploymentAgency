"""An agent's two layers, kept apart.

Direct communication layer: everything an agent intentionally says to the people in a call. It understands the discussion, writes short
conversational answers, and hands approved sentences to speech synthesis. It does not read logs or reasoning aloud.

Background intelligence layer: the work that supports the conversation without interrupting it: looking up organizational knowledge, checking
tasks, researching with authorized tools, preparing recommendations, spotting risks and missing information, drafting proposed actions. It keeps
running while the agent is talking, and it can be cancelled when it is no longer needed.

Only four kinds of thing may be spoken from the background layer to the call: a short progress update, a verified finding, a summary of an action,
and a relevant explanation. Raw reasoning, tool output and logs are never spoken or shown as speech. The intelligence model, the speech recognizer and
the voice are configured separately; changing one never changes another.

PLACEHOLDER: no model is connected, so both layers are `NotConnected`. They answer nothing, start no work, and say so. A real runtime implements these
two interfaces on top of the agent runtimes that already exist, and calls meeting_service.agent_speak / agent_propose to speak or to propose.
"""
from dataclasses import dataclass
from typing import Iterable, Protocol

SPEAKABLE = ("progress", "finding", "action_summary", "explanation")
NEVER_SPOKEN = ("reasoning", "tool_output", "log")
MAX_SPOKEN_CHARS = 400


@dataclass
class Update:
    """One thing the background layer has to report."""
    kind: str
    text: str


def clip(text: str) -> str:
    """A sentence made ready to be spoken: one line, and short enough to be said, never a wall of text."""
    text = " ".join(text.split())
    return text[:MAX_SPOKEN_CHARS].rsplit(" ", 1)[0] + "…" if len(text) > MAX_SPOKEN_CHARS else text


def speakable(update: Update) -> str | None:
    """The words that may be spoken for an update, or None if it must stay internal."""
    if update.kind not in SPEAKABLE:
        return None
    return clip(update.text)


class DirectLayer(Protocol):
    def respond(self, meeting_id: int, agent: str, heard: str, turn: int) -> Iterable[str]:
        """Sentences to speak, streamed one at a time so synthesis can start before the answer is finished. May yield nothing."""

    def cancel(self, meeting_id: int, agent: str, turn: int) -> None:
        """Stop at once: a person interrupted, or the turn is over."""


class BackgroundLayer(Protocol):
    def start(self, meeting_id: int, agent: str, request: str) -> str:
        """Begin work on a request and return a job id. Authorized sources only; joining a meeting grants no extra access."""

    def updates(self, job_id: str) -> list[Update]:
        """What has happened so far. Only `speakable` ones ever reach the call."""

    def cancel(self, job_id: str) -> None:
        """The work is obsolete. Stop it."""


class NotConnectedDirect:
    def status(self) -> dict:
        return {"connected": False, "note": "No model is connected, so no agent can understand or answer in a call."}

    def respond(self, meeting_id, agent, heard, turn):
        return iter(())

    def cancel(self, meeting_id, agent, turn):
        return None


class NotConnectedBackground:
    def start(self, meeting_id, agent, request):
        return ""

    def updates(self, job_id):
        return []

    def cancel(self, job_id):
        return None


direct: DirectLayer = NotConnectedDirect()
background: BackgroundLayer = NotConnectedBackground()
