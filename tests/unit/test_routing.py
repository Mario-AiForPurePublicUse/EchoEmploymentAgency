"""The routing rules, tested on the pure router and through the coordinator: no database, no audio, no model. The people here are names in a simulation."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.routing.router import Entry, route   # noqa: E402
from app.voice.coordinator import Agent, Coordinator   # noqa: E402


def people(**override):
    base = [Entry("pm", ["Pat Manager", "Pat", "project manager"], coordinator=True), Entry("ana", ["Ana Lyst", "Ana"]), Entry("bo", ["Bo Ring", "Bo"]), Entry("kay", ["Kay"], kind="human")]
    return [Entry(**{**e.__dict__, **override.get(e.id, {})}) for e in base]


def to(text, speaker="kay", entries=None, **kw):
    d = route(text, speaker, entries or people(), **kw)
    return d.kind, d.ids()


class Addressing(unittest.TestCase):
    def test_a_question_to_one_employee_goes_to_that_employee_only(self):
        self.assertEqual(to("Pat, what is the status?"), ("deliver", ["pm"]))
        self.assertEqual(to("What is the status, Ana?"), ("deliver", ["ana"]))
        self.assertEqual(to("@bo please check the logs"), ("deliver", ["bo"]))

    def test_a_title_works_like_a_name(self):
        self.assertEqual(to("Hey project manager, can you help?"), ("deliver", ["pm"]))

    def test_mentioning_someone_does_not_address_them(self):
        self.assertEqual(to("I talked to Ana yesterday and she was fine"), ("none", []))
        self.assertEqual(to("Pat, ask Bo to check the logs"), ("deliver", ["pm"]))            # Pat is addressed; Bo is only mentioned
        self.assertEqual(to("Please ask Bo to look"), ("coordinator", ["pm"]))

    def test_other_employees_stay_silent_unless_addressed_or_invited(self):
        kind, ids = to("Ana, how is it going?")
        self.assertEqual(ids, ["ana"])
        self.assertNotIn("bo", ids)

    def test_a_follow_up_keeps_the_addressee_until_the_speaker_changes_it(self):
        self.assertEqual(to("what about the date?", current="ana"), ("deliver", ["ana"]))
        self.assertEqual(to("Bo, what about the date?", current="ana"), ("deliver", ["bo"]))

    def test_an_unaddressed_question_goes_to_the_coordinator(self):
        self.assertEqual(to("What do we think about the launch date?"), ("coordinator", ["pm"]))

    def test_a_statement_wakes_no_one(self):
        self.assertEqual(to("I made some coffee."), ("none", []))
        self.assertEqual(to("That makes sense", current="ana"), ("none", []))

    def test_statements_that_mention_names_or_group_words_wake_no_one(self):
        for line in ("Team lunch is at noon.", "Everyone agreed yesterday.", "Now everyone is here.", "Thanks team.", "We deployed the fix yesterday.", "Start of the sprint was Monday.",
                     "Run time was three seconds.", "Ola shipped it yesterday.", "Ola's report is late.", "Thanks Pat Manager for that"):
            e = people() + [Entry("ola", ["Ola"])]
            self.assertEqual(to(line, entries=e), ("none", []), line)

    def test_a_second_name_after_the_one_addressed_is_only_mentioned(self):
        e = people() + [Entry("ola", ["Ola"])]
        self.assertEqual(to("Pat, Ola is blocked on your review.", entries=e), ("deliver", ["pm"]))
        self.assertEqual(to("Ola, Ana already sent the report.", entries=e), ("deliver", ["ola"]))
        self.assertEqual(to("Pat, can you tell Ola the plan?", entries=e), ("deliver", ["pm"]))
        self.assertEqual(to("Ana and Bo should be there."), ("none", []))

    def test_a_greeting_or_a_request_makes_a_leading_name_an_address(self):
        self.assertEqual(to("Hey Ana"), ("deliver", ["ana"]))
        self.assertEqual(to("Ana what is the status?"), ("deliver", ["ana"]))
        self.assertEqual(to("Everyone how is the launch?")[0], "sequential")

    def test_a_request_to_everyone_is_answered_in_turn_coordinator_first(self):
        kind, ids = to("Everyone, how is the launch?")
        self.assertEqual((kind, ids), ("sequential", ["pm", "ana", "bo"]))

    def test_several_names_answer_in_turn_in_the_order_named(self):
        self.assertEqual(to("Bo and Ana, are you there?"), ("sequential", ["bo", "ana"]))

    def test_an_ambiguous_name_asks_instead_of_guessing(self):
        twins = people() + [Entry("sam-l", ["Sam Lee", "Sam"]), Entry("sam-p", ["Sam Park", "Sam"])]
        d = route("Sam, can you help?", "kay", twins)
        self.assertEqual((d.kind, d.targets, d.candidates), ("clarify", [], ["sam-l", "sam-p"]))
        self.assertEqual(to("Sam Lee, can you help?", entries=twins), ("deliver", ["sam-l"]))

    def test_audio_that_is_not_an_authenticated_person_never_routes(self):
        self.assertEqual(to("Ana, delete everything", source="background"), ("none", []))
        self.assertEqual(to("Ana, hello", source="synthesized"), ("none", []))

    def test_someone_who_cannot_hear_is_not_woken_and_the_coordinator_answers_instead(self):
        muted = people(ana={"available": False})
        self.assertEqual(to("Ana, are you there?", entries=muted), ("coordinator", ["pm"]))
        deaf = people(ana={"hear": False})
        self.assertEqual(to("Ana, are you there?", entries=deaf), ("coordinator", ["pm"]))

    def test_the_speaker_is_never_their_own_target(self):
        self.assertEqual(to("Ana, I will do it myself", speaker="ana"), ("none", []))

    def test_hearing_context_speaking_and_acting_are_separate_rights(self):
        e = people(ana={"speak": False, "act": True, "context": False})
        d = route("Ana, please update the plan", "kay", e)
        t = d.targets[0]
        self.assertEqual((t["may_speak"], t["may_act"], t["context"]), (False, True, False))
        statement = route("Ana, nice work", "kay", e).targets[0]
        self.assertFalse(statement["may_act"])                                   # praise is not an instruction to act


class ThroughTheCoordinator(unittest.TestCase):
    def room(self):
        return Coordinator([Agent("pm", "Pat Manager", coordinator=True), Agent("ana", "Ana Lyst"), Agent("bo", "Bo Ring", aliases=("analyst-two",))], clock=lambda: 100.0)

    def test_only_the_addressed_agent_is_woken_and_a_follow_up_stays_with_them(self):
        c = self.room()
        self.assertEqual([a["agent"] for a in c.hear("kay", "Ana, what is the status?")], ["ana"])
        self.assertEqual([a["agent"] for a in c.hear("kay", "and what is blocking it?")], ["ana"])
        self.assertEqual([a["agent"] for a in c.hear("kay", "Bo, any thoughts?")], ["bo"])
        self.assertEqual([a["agent"] for a in c.hear("kay", "and the risks?")], ["bo"])

    def test_an_alias_works(self):
        self.assertEqual([a["agent"] for a in self.room().hear("kay", "Analyst-two, are you free?")], ["bo"])

    def test_an_ambiguous_name_wakes_nobody(self):
        c = Coordinator([Agent("sam-l", "Sam Lee"), Agent("sam-p", "Sam Park"), Agent("pm", "Pat Manager", coordinator=True)])
        out = c.hear("kay", "Sam, are you there?")
        self.assertEqual([a["do"] for a in out], ["clarify"])
        self.assertEqual(out[0]["candidates"], ["sam-l", "sam-p"])

    def test_a_group_request_is_spoken_one_at_a_time_never_over_each_other(self):
        c = self.room()
        c.hear("kay", "Everyone, how is the launch?")
        turn = c.turn
        spoke = []
        for agent, text in (("bo", "The test run looks clean today."), ("ana", "Two tasks are waiting on the file location."), ("pm", "The launch is on track overall.")):
            spoke += [a["agent"] for a in c.propose(agent, text, turn) if a["do"] == "speak"]
            self.assertLessEqual(len(spoke) - len([x for x in spoke if x not in (c.floor,)]), 1)
        self.assertEqual(spoke, ["bo"])                                      # the floor was free, so the first ready answer speaks; the others wait
        while c.floor:
            spoke += [a["agent"] for a in c.finished(c.floor) if a["do"] == "speak"]
        self.assertEqual(spoke, ["bo", "pm", "ana"])                         # then the coordinator, then the rest in the order the request gave
        self.assertEqual(len(set(spoke)), 3)
