"""The speaking floor: leases, expiry, disconnection, revoked access, permission to speak, and late audio. A fake clock, no audio, no model."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.voice.coordinator import Agent, Coordinator   # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def room(**kw):
    clock = Clock()
    return Coordinator([Agent("pm", "Pat Manager", coordinator=True), Agent("ana", "Ana Lyst"), Agent("bo", "Bo Ring")], clock, **kw), clock


def do(actions):
    return [(a["do"], a["agent"]) for a in actions]


class Leases(unittest.TestCase):
    def test_a_speaker_who_goes_past_the_lease_loses_the_floor_and_the_next_one_speaks(self):
        c, clock = room(lease=30, queue_ttl=1000)
        c.hear("kay", "Ana and Bo, what do you think?")
        c.propose("ana", "The plan is on track and the first milestone is done.", c.turn)
        c.propose("bo", "Two tasks are blocked waiting on the file location.", c.turn)
        clock.t += 31
        self.assertEqual(do(c.tick()), [("cancel", "ana"), ("speak", "bo")])

    def test_within_the_lease_nothing_changes(self):
        c, clock = room(lease=30)
        c.hear("kay", "Ana, status?")
        c.propose("ana", "The plan is on track.", c.turn)
        clock.t += 10
        self.assertEqual(c.tick(), [])
        self.assertEqual(c.floor, "ana")

    def test_a_prepared_answer_that_waited_too_long_expires(self):
        c, clock = room(queue_ttl=5)
        c.hear("kay", "Ana and Bo, what do you think?")
        c.propose("ana", "The plan is on track and done.", c.turn)
        c.propose("bo", "Two tasks are blocked right now.", c.turn)
        clock.t += 6
        c.floor = None                                                     # the floor was released by someone else, but bo's answer is old
        self.assertIn(("drop", "bo"), do(c.tick()))


class Disconnection(unittest.TestCase):
    def test_a_speaker_who_disconnects_is_cut_off_and_the_floor_is_free(self):
        c, _ = room()
        c.hear("kay", "Ana and Bo, what do you think?")
        first = c.propose("ana", "The plan is on track and done.", c.turn)
        token = first[0]["token"]
        c.propose("bo", "Two tasks are blocked right now.", c.turn)
        out = c.disconnect("ana")
        self.assertEqual(do(out), [("cancel", "ana"), ("speak", "bo")])
        self.assertFalse(c.is_current("ana", token))                       # ana's audio, arriving late, is not played

    def test_a_disconnected_agent_cannot_be_woken_until_it_reconnects(self):
        c, _ = room()
        c.disconnect("ana")
        self.assertEqual(c.hear("kay", "Ana, are you there?")[0]["agent"], "pm")      # the coordinator answers for the one who is away
        c.reconnect("ana")
        self.assertEqual(c.hear("kay", "Ana, are you back?")[0]["agent"], "ana")


class Revocation(unittest.TestCase):
    def test_a_revoked_participant_cannot_continue_speaking_or_queue(self):
        c, _ = room()
        c.hear("kay", "Ana and Bo, what do you think?")
        token = c.propose("ana", "The plan is on track and done.", c.turn)[0]["token"]
        out = c.revoke("ana")
        self.assertEqual(do(out), [("cancel", "ana")])
        self.assertFalse(c.is_current("ana", token))
        self.assertEqual(do(c.propose("ana", "And one more thing to say.", c.turn)), [("drop", "ana")])
        self.assertEqual(c.propose("ana", "And another thing.", c.turn)[0]["reason"], "revoked")
        self.assertEqual(c.hear("kay", "Ana, can you hear me?")[0]["agent"], "pm")


class PermissionToSpeak(unittest.TestCase):
    def test_an_agent_without_the_right_prepares_an_answer_and_asks_a_manager_decides(self):
        c, _ = room()
        c.agents["ana"].may_speak = False
        c.hear("kay", "Ana, status?")
        out = c.propose("ana", "The plan is on track overall.", c.turn)
        self.assertEqual(do(out), [("request_permission", "ana")])
        self.assertIsNone(c.floor)                                         # nothing was said
        self.assertEqual(do(c.grant_speak("ana")), [("speak", "ana")])

    def test_a_granted_answer_prepared_for_an_old_turn_is_dropped(self):
        c, _ = room()
        c.agents["ana"].may_speak = False
        c.hear("kay", "Ana, status?")
        c.propose("ana", "The plan is on track overall.", c.turn)
        c.hear("kay", "Bo, what about you?")                               # the conversation moved on
        self.assertEqual(do(c.grant_speak("ana")), [("drop", "ana")])


class HumanPriority(unittest.TestCase):
    def test_a_person_speaking_cancels_the_speaker_and_late_audio_is_refused(self):
        c, _ = room()
        c.hear("kay", "Ana, status?")
        token = c.propose("ana", "The plan is on track overall.", c.turn)[0]["token"]
        self.assertTrue(c.is_current("ana", token))
        c.start_speaking("kay")
        self.assertFalse(c.is_current("ana", token))

    def test_agents_cannot_wake_each_other_by_speaking_a_name(self):
        c, _ = room(max_chain=2)
        c.hear("kay", "Ana, status?")
        c.propose("ana", "Bo should check the risks first.", c.turn)
        self.assertEqual(c.hear("ana", "Bo, please check the risks first.", human=False), [{"do": "drop", "agent": "ana", "reason": "an employee cannot wake another by speaking its name"}])
        c.finished("ana")
        self.assertEqual([a["do"] for a in c.hear("bo", "Ana, does that match what you saw?", human=False)], ["drop"])
        self.assertEqual(c.hear("pm", "Ana and Bo, one more question?", human=False)[0]["do"], "drop")
        self.assertEqual(c.hear("ana", "I think the plan is fine.", human=False), [])                     # saying nothing about anyone wakes nobody either
        self.assertEqual(list(c.woken), ["ana"])                                                           # only the one the person addressed was ever woken
