"""Interchangeable providers for the real-time audio pipeline, each configured on its own.

    AudioTransport      carries audio between the people in a call
    SpeechRecognizer    turns what a person says into text, continuously, with interim results
    SpeechSynthesizer   turns an approved sentence into audio, streaming, in the agent's voice
    VoiceActivityDetector, TurnDetector, IncrementalRecognizer, PlaybackSink
                        the finer parts a real-time pipeline needs: is this frame speech, has the person finished their turn, partial text as audio arrives,
                        and audio playback that can be cancelled so a late chunk of an interrupted answer is never heard.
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


class VoiceActivityDetector(Protocol):
    def is_speech(self, frame: bytes) -> bool: ...


class TurnDetector(Protocol):
    def ended(self, text: str, silence_ms: int) -> bool:
        """Has the person finished their turn? Given what they have said so far and how long it has been quiet."""


class IncrementalRecognizer(Protocol):
    def feed(self, frame: bytes) -> list[dict]:
        """Feed one frame of audio; return any new {"text", "final"} results. Interim results come first."""

    def reset(self) -> None: ...


class PlaybackSink(Protocol):
    def play(self, chunk: bytes, token: int) -> bool:
        """Play a chunk of an agent's speech. False if that speech was cancelled: late audio is refused, never played."""

    def cancel(self, token: int) -> None: ...


# --- deterministic stand-ins. They use no audio library and no model, so the pipeline's rules can be tested; they are not recognizers. -------------------

class EnergyVad:
    """Speech when the average byte value of a frame is above a threshold. A silent frame is all zeros."""

    def __init__(self, threshold: int = 8):
        self.threshold = threshold

    def is_speech(self, frame: bytes) -> bool:
        return bool(frame) and sum(frame) / len(frame) > self.threshold


class SilenceTurnDetector:
    """A turn ends after a short silence if the sentence is finished, or after a long silence whatever was said."""

    def __init__(self, finished_ms: int = 500, any_ms: int = 1500):
        self.finished_ms, self.any_ms = finished_ms, any_ms

    def ended(self, text: str, silence_ms: int) -> bool:
        done = text.rstrip().endswith((".", "?", "!"))
        return bool(text.strip()) and (silence_ms >= self.any_ms or (done and silence_ms >= self.finished_ms))


class ScriptedRecognizer:
    """Reads a script of words, one word per speech frame: interim text grows word by word and a silent frame after speech finalizes it."""

    def __init__(self, words: list[str], vad: VoiceActivityDetector | None = None):
        self.script, self.vad, self.heard, self.i = list(words), vad or EnergyVad(), [], 0

    def feed(self, frame: bytes) -> list[dict]:
        if self.vad.is_speech(frame):
            if self.i < len(self.script):
                self.heard.append(self.script[self.i])
                self.i += 1
            return [{"text": " ".join(self.heard), "final": False}]
        if self.heard:
            done = {"text": " ".join(self.heard), "final": True}
            self.heard = []
            return [done]
        return []

    def reset(self) -> None:
        self.heard, self.i = [], 0


class RecordingSink:
    """Records what was played. Once a speech token is cancelled, every later chunk of it is refused, so an interrupted answer cannot trickle out afterwards."""

    def __init__(self):
        self.played: list[tuple[int, bytes]] = []
        self.cancelled: set[int] = set()

    def play(self, chunk: bytes, token: int) -> bool:
        if token in self.cancelled:
            return False
        self.played.append((token, chunk))
        return True

    def cancel(self, token: int) -> None:
        self.cancelled.add(token)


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
