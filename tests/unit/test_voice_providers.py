"""The finer parts of the voice pipeline, with deterministic stand-ins: no audio library, no model, no recognizer."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.voice import providers   # noqa: E402
from app.voice.coordinator import Agent, Coordinator   # noqa: E402

SPEECH, QUIET = bytes([40] * 32), bytes(32)


class Detection(unittest.TestCase):
    def test_speech_and_silence_are_told_apart(self):
        vad = providers.EnergyVad()
        self.assertEqual([vad.is_speech(SPEECH), vad.is_speech(QUIET), vad.is_speech(b"")], [True, False, False])

    def test_a_finished_sentence_ends_the_turn_sooner_than_an_unfinished_one(self):
        t = providers.SilenceTurnDetector(finished_ms=500, any_ms=1500)
        self.assertFalse(t.ended("What is the status", 600))              # still mid-sentence
        self.assertTrue(t.ended("What is the status?", 600))
        self.assertTrue(t.ended("What is the status", 1600))              # a long silence ends it anyway
        self.assertFalse(t.ended("", 5000))                                # nothing said, nothing to end


class Incremental(unittest.TestCase):
    def test_text_grows_while_the_person_speaks_and_is_final_after_a_pause(self):
        r = providers.ScriptedRecognizer(["Ana", "what", "is", "blocked"])
        results = [x for frame in (SPEECH, SPEECH, SPEECH, SPEECH, QUIET) for x in r.feed(frame)]
        self.assertEqual([(x["text"], x["final"]) for x in results], [("Ana", False), ("Ana what", False), ("Ana what is", False), ("Ana what is blocked", False), ("Ana what is blocked", True)])
        self.assertEqual(r.feed(QUIET), [])                               # silence with nothing said produces nothing

    def test_a_recognizer_and_a_turn_detector_together_decide_when_to_route(self):
        r, t, c = providers.ScriptedRecognizer(["Ana,", "what", "is", "blocked?"]), providers.SilenceTurnDetector(), Coordinator([Agent("pm", "Pat Manager", coordinator=True), Agent("ana", "Ana Lyst")])
        text, woke = "", []
        for frame in (SPEECH, SPEECH, SPEECH, SPEECH):
            text = r.feed(frame)[-1]["text"]
            self.assertFalse(t.ended(text, 100))                           # not yet: they are still talking
        if t.ended(text, 600):
            woke = [a["agent"] for a in c.hear("kay", text)]
        self.assertEqual(woke, ["ana"])


class Playback(unittest.TestCase):
    def test_an_interrupted_answer_cannot_trickle_out_afterwards(self):
        sink, c = providers.RecordingSink(), Coordinator([Agent("ana", "Ana Lyst")])
        c.hear("kay", "Ana, status?")
        token = c.propose("ana", "The plan is on track overall.", c.turn)[0]["token"]
        self.assertTrue(sink.play(b"chunk-1", token))
        c.start_speaking("kay")                                            # a person interrupts
        sink.cancel(token)
        self.assertFalse(sink.play(b"chunk-2", token))                     # the rest of the old answer is refused
        self.assertFalse(c.is_current("ana", token))
        self.assertEqual(sink.played, [(token, b"chunk-1")])

    def test_the_next_answer_has_its_own_token_and_plays(self):
        sink = providers.RecordingSink()
        sink.cancel(1)
        self.assertTrue(sink.play(b"fresh", 2))


class Settings(unittest.TestCase):
    def test_the_pipeline_status_still_says_what_is_and_is_not_implemented(self):
        s = providers.status()
        self.assertTrue(all(k in s for k in ("transport", "recognizer", "synthesizer", "avatar")))


if __name__ == "__main__":
    unittest.main()
