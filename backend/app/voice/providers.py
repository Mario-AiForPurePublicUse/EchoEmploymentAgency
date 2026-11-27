"""Interchangeable providers for the real-time audio pipeline, each configured on its own.

    AudioTransport      carries audio between the people in a call
    SpeechRecognizer    turns what a person says into text, continuously, with interim results
    SpeechSynthesizer   turns an approved sentence into audio, streaming, in the agent's voice
    AvatarRenderer      FUTURE: gives an agent a face. An interface only; nothing implements it yet.

The intelligence model, the recognizer and the voice are separate choices: ECHO_VOICE_TRANSPORT, ECHO_ASR and ECHO_TTS here, the model on the person's
profile, the voice on the person's voice profile. Replacing one never touches the others.

What exists today (see docs/architecture/voice.md for why):
    transport   `browser`  Each person's own microphone and speaker in their own browser. One person at a time. No server relays audio.
                `livekit`  A self-hosted LiveKit server for several people at once. Evaluated, NOT implemented.
    recognizer  `browser`  The browser's SpeechRecognition (Chrome and Safari). In Chrome the browser sends the audio to its vendor's service.
                `local`    A local engine such as whisper.cpp. Evaluated, NOT implemented.
    synthesizer `browser`  The browser's speechSynthesis voices. Free, on the device.
                `local`    A local engine such as Piper. Evaluated, NOT implemented.
"""
import os
from dataclasses import dataclass, field
from typing import Iterable, Protocol

IMPLEMENTED = {"transport": ("browser",), "recognizer": ("browser",), "synthesizer": ("browser",)}
CHOICES = {"transport": ("browser", "livekit"), "recognizer": ("browser", "local"), "synthesizer": ("browser", "local")}
ENV = {"transport": "ECHO_VOICE_TRANSPORT", "recognizer": "ECHO_ASR", "synthesizer": "ECHO_TTS"}


class AudioTransport(Protocol):
    def join(self, meeting_id: int, person_id: str) -> dict: ...
    def leave(self, meeting_id: int, person_id: str) -> None: ...


class SpeechRecognizer(Protocol):
    def stream(self, audio: Iterable[bytes], language: str) -> Iterable[dict]:
        """Yield {"text", "final": bool}. Interim results let the coordinator hear a turn ending sooner."""


class SpeechSynthesizer(Protocol):
    def speak(self, sentences: Iterable[str], voice: dict) -> Iterable[bytes]: ...
    def cancel(self, token: int) -> None: ...


@dataclass
class ExpressionEvent:
    """FUTURE: what an avatar renderer would be told so a face can follow the voice. No renderer exists, and nothing sends these yet."""
    agent: str
    kind: str                       # speaking_start | speaking_end | viseme | expression | gaze
    at: float
    data: dict = field(default_factory=dict)


class AvatarRenderer(Protocol):
    def render(self, event: ExpressionEvent) -> None: ...


def chosen(kind: str) -> str:
    return (os.environ.get(ENV[kind]) or "browser").strip().lower()


def status() -> dict:
    """What each part of the pipeline is set to, and whether that choice is something that exists here."""
    out = {}
    for kind in ENV:
        choice = chosen(kind)
        ok = choice in IMPLEMENTED[kind]
        out[kind] = {"choice": choice, "available": ok, "note": "" if ok else f"{choice} is not implemented. Only {', '.join(IMPLEMENTED[kind])} works today."}
    out["avatar"] = {"choice": "profile picture", "available": True, "note": "Profile pictures and speaking indicators only. Faces and animation are a later phase."}
    return out
