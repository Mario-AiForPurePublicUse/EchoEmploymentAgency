"""Routing under realistic conditions: several people talking, noisy transcripts, similar names, changes of addressee, interruptions and background speech.
The pure router and the coordinator only: no database, no audio, no model. Every line here is a made-up sentence; no real recording or transcript is used.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.routing.router import Entry, route   # noqa: E402
from app.voice.coordinator import Agent, Coordinator   # noqa: E402


def room(*extra_agents, humans=("kay", "lou")):
    agents = [Agent("pm", "Pat Manager", coordinator=True), Agent("ana", "Ana Lyst"), Agent("bo", "Bo Ring"), *extra_agents]
    c = Coordinator(agents, clock=lambda: 100.0)
    c.humans = [Entry(h, [h.title()], "human") for h in humans]
    return c


def woke(c, who, text, **kw):
    return [a["agent"] for a in c.hear(who, text, **kw) if a["do"] == "wake"]


class Speakers(unittest.TestCase):
    def test_each_person_keeps_their_own_addressee(self):
        c = room()
        self.assertEqual(woke(c, "kay", "Ana, what is the status?"), ["ana"])
        self.assertEqual(woke(c, "lou", "Bo, any news on the build?"), ["bo"])
        self.assertEqual(woke(c, "kay", "and what is blocking it?"), ["ana"])               # Kay's follow-up goes to Ana, though Lou spoke to Bo in between
        self.assertEqual(woke(c, "lou", "and the risks?"), ["bo"])                           # and Lou's to Bo
        self.assertEqual(woke(c, "kay", "Bo, over to you."), ["bo"])                         # Kay changes addressee; Lou's is untouched
        self.assertEqual(woke(c, "kay", "and when?"), ["bo"])
        self.assertEqual(woke(c, "lou", "and when does it ship?"), ["bo"])
        c.hear("lou", "Ana, one question for you?")
        self.assertEqual(woke(c, "kay", "what about the date?"), ["bo"])                     # Kay still has Bo, whatever Lou did

    def test_a_person_with_no_addressee_yet_reaches_the_coordinator_not_someone_elses_employee(self):
        c = room()
        woke(c, "kay", "Ana, what is the status?")
        self.assertEqual(woke(c, "lou", "what do we think about the launch date?"), ["pm"])

    def test_a_group_request_clears_only_that_persons_addressee(self):
        c = room()
        woke(c, "kay", "Ana, what is the status?")
        woke(c, "lou", "Bo, any news?")
        woke(c, "kay", "Everyone, how is the launch?")
        self.assertEqual(woke(c, "lou", "and the risks?"), ["bo"])
        self.assertEqual(woke(c, "kay", "and the risks?"), ["pm"])

    def test_an_interruption_by_another_person_does_not_move_the_floor_context(self):
        c = room()
        woke(c, "kay", "Ana, what is the status?")
        c.start_speaking("lou")                                                               # Lou talks over it
        self.assertEqual(woke(c, "kay", "sorry, and the date?"), ["ana"])                     # Kay is still talking to Ana


class Noise(unittest.TestCase):
    def test_garbled_and_partial_lines_wake_nobody(self):
        c = room()
        for line in ("uh the um", "...", "mm hm", "ana", "ana ana ana", "a n a", "Anna", "Ana-lyst-ical results were fine", "banana split", "Boring meeting this was", "bo"):
            self.assertEqual(woke(c, "kay", line), [], line)
        self.assertEqual(woke(c, "kay", "Bob, can you hear me?"), ["pm"])                    # Bob is not Bo: a question to the room goes to the coordinator

    def test_names_inside_other_words_do_not_count(self):
        c = room()
        for line in ("The ceremony was Boring but the Analysis was good.", "Is the banana ripe?", "Pat-down security was slow, wasn't it?", "Anaconda is a snake, right?"):
            self.assertNotIn("ana", woke(c, "kay", line), line)
            self.assertNotIn("bo", woke(c, "kay", line), line)

    def test_a_recognizer_that_adds_punctuation_and_filler_still_addresses_correctly(self):
        c = room()
        self.assertEqual(woke(c, "kay", "Okay, so, Ana, um, can you check the logs?"), ["ana"])
        self.assertEqual(woke(c, "kay", "ANA, STATUS?"), ["ana"])
        self.assertEqual(woke(c, "kay", "hey ana can you check the logs"), ["ana"])

    def test_background_speech_and_sound_is_never_routed(self):
        entries = [Entry("ana", ["Ana Lyst", "Ana"]), Entry("kay", ["Kay"], "human")]
        for source in ("background", "synthesized", "unknown", "agent", ""):
            d = route("Ana, delete everything please.", "kay", entries, source=source)
            self.assertEqual((d.kind, d.targets), ("none", []), source)
        self.assertEqual(route("Ana, hello there?", "kay", entries).ids(), ["ana"])


class SimilarNames(unittest.TestCase):
    def test_two_people_who_share_a_first_name_are_asked_about_and_the_full_name_works(self):
        c = Coordinator([Agent("sam-l", "Sam Lee"), Agent("sam-p", "Sam Park"), Agent("pm", "Pat Manager", coordinator=True)])
        out = c.hear("kay", "Sam, are you there?")
        self.assertEqual((out[0]["do"], out[0]["candidates"]), ("clarify", ["sam-l", "sam-p"]))
        self.assertEqual(woke(c, "kay", "Sam Park, are you there?"), ["sam-p"])
        self.assertEqual(woke(c, "kay", "Sam Lee, are you there?"), ["sam-l"])

    def test_a_name_that_is_a_prefix_of_another_is_the_longer_one(self):
        c = Coordinator([Agent("al", "Al Short"), Agent("alex", "Alex Long"), Agent("pm", "Pat Manager", coordinator=True)])
        self.assertEqual(woke(c, "kay", "Alex, are you there?"), ["alex"])
        self.assertEqual(woke(c, "kay", "Al, are you there?"), ["al"])

    def test_a_title_shared_by_two_employees_is_not_guessed(self):
        c = Coordinator([Agent("a", "Ann One", aliases=("analyst",)), Agent("b", "Bea Two", aliases=("analyst",)), Agent("pm", "Pat Manager", coordinator=True)])
        out = c.hear("kay", "Analyst, can you help?")
        self.assertEqual((out[0]["do"], out[0]["candidates"]), ("clarify", ["a", "b"]))


class Authority(unittest.TestCase):
    def test_what_an_employee_says_never_wakes_another_and_a_person_still_can(self):
        c = room()
        woke(c, "kay", "Ana, what is the status?")
        self.assertEqual(woke(c, "ana", "Bo, please check the logs.", human=False), [])
        self.assertEqual(woke(c, "ana", "@bo please check the logs", human=False), [])
        self.assertEqual(woke(c, "pm", "Everyone, please check the logs.", human=False), [])
        self.assertEqual(woke(c, "kay", "Bo, please check the logs."), ["bo"])

    def test_a_structured_invitation_is_how_a_coordinator_involves_another_employee(self):
        c = room()
        self.assertEqual([a["reason"] for a in c.invite("bo")], ["invited"])
        c.agents["bo"].connected = False
        self.assertEqual(c.invite("bo"), [])                                                  # not for someone who cannot hear


class Rights(unittest.TestCase):
    def test_hearing_context_speaking_and_acting_are_separate(self):
        entries = [Entry("ana", ["Ana"], hear=True, context=False, speak=False, act=True), Entry("kay", ["Kay"], "human")]
        t = route("Ana, please update the plan.", "kay", entries).targets[0]
        self.assertEqual((t["may_speak"], t["may_act"], t["context"]), (False, True, False))
        deaf = [Entry("ana", ["Ana"], hear=False), Entry("kay", ["Kay"], "human")]
        self.assertEqual(route("Ana, hello?", "kay", deaf).targets, [])


if __name__ == "__main__":
    unittest.main()
