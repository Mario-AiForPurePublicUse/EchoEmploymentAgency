"""The group conversation coordinator, tested by simulation: no audio and no model, only events in and actions out.

Run from the repository root:  python -m unittest discover -s tests/unit -p 'test_coordinator.py' -v
The agents here are names in a simulation. No agent is created anywhere.
"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.voice.coordinator import Agent, Coordinator   # noqa: E402
from app.voice import layers                            # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def room(clock=None, **kw):
    clock = clock or Clock()
    agents = [Agent("claude-krish", "Claude Krish", coordinator=True), Agent("ana", "Ana Lyst"), Agent("bo", "Bo Ring")]
    return Coordinator(agents, clock, **kw), clock


def kinds(actions):
    return [(a["do"], a["agent"]) + ((a["reason"],) if a["do"] in ("drop", "wake") else ()) for a in actions]


class Waking(unittest.TestCase):
    def test_an_agent_named_by_a_person_is_woken_and_nobody_else(self):
        c, _ = room()
        self.assertEqual(kinds(c.hear("krish", "Ana, what is the status of the plan?")), [("wake", "ana", "addressed")])

    def test_the_full_name_or_the_first_name_works_but_a_humans_name_does_not(self):
        c, _ = room()
        self.assertEqual(c.hear("krish", "Thanks Claude Krish for that"), [])                  # gratitude is a statement: it needs no answer
        self.assertEqual(kinds(c.hear("krish", "Hey Claude Krish")), [("wake", "claude-krish", "addressed")])
        self.assertEqual(kinds(c.hear("krish", "Claude, one more thing")), [("wake", "claude-krish", "addressed")])
        self.assertEqual(c.hear("krish", "Krish will decide that tomorrow"), [])

    def test_a_question_to_the_room_wakes_only_the_coordinator(self):
        c, _ = room()
        self.assertEqual(kinds(c.hear("krish", "What do we think about the launch date?")), [("wake", "claude-krish", "coordinator")])
        # A request to everyone is answered by everyone in turn (routing rule 5), the coordinator first, so it is no longer the coordinator alone.
        self.assertEqual(kinds(c.hear("krish", "Everyone, we should look at risks")), [("wake", "claude-krish", "group"), ("wake", "ana", "group"), ("wake", "bo", "group")])

    def test_a_plain_statement_wakes_no_one(self):
        c, _ = room()
        self.assertEqual(c.hear("krish", "I walked in and made some coffee."), [])

    def test_naming_someone_does_not_also_wake_the_coordinator(self):
        c, _ = room()
        self.assertEqual([a["agent"] for a in c.hear("krish", "Bo, can you check that?")], ["bo"])

    def test_a_muted_or_disconnected_agent_is_not_woken(self):
        c, _ = room()
        c.agents["ana"].muted = True
        c.agents["bo"].connected = False
        self.assertEqual(kinds(c.hear("krish", "Ana and Bo, are you there?")), [("wake", "claude-krish", "coordinator")])      # a question nobody available can take falls to the coordinator
        self.assertEqual(c.hear("krish", "Ana and Bo should be there."), [])


class TakingTurns(unittest.TestCase):
    def test_only_one_agent_speaks_at_a_time_and_the_other_waits(self):
        c, _ = room()
        c.hear("krish", "Claude and Ana, what do you think?")
        turn = c.turn
        first = c.propose("claude-krish", "The plan is on track and the first milestone is done.", turn)
        second = c.propose("ana", "Two tasks are blocked waiting on the file location.", turn)
        self.assertEqual(kinds(first), [("speak", "claude-krish")])
        self.assertEqual(second, [])                                        # not spoken over the first
        self.assertEqual(c.activity("ana"), "waiting")
        self.assertEqual(kinds(c.finished("claude-krish")), [("speak", "ana")])

    def test_priority_goes_to_whoever_was_named_then_the_coordinator_then_volunteers(self):
        c, _ = room()
        c.hear("krish", "Ana, a quick question?")
        turn = c.turn
        c.floor = "krish"                                                    # a person is still talking, so everyone has to queue
        c.propose("bo", "I also have a relevant point about the schedule.", turn, relevance=0.9)
        c.propose("claude-krish", "Let me summarize where we are on the schedule.", turn)
        c.propose("ana", "The status is green and nothing is blocking us.", turn)
        c.floor = None
        spoke = []
        actions = c._advance()
        while actions:
            spoke += [a["agent"] for a in actions if a["do"] == "speak"]
            actions = c.finished(spoke[-1])
            if len(spoke) > 5:
                break
        self.assertEqual(spoke[:3], ["ana", "claude-krish", "bo"])

    def test_two_agents_saying_the_same_thing_are_not_both_heard(self):
        c, _ = room()
        c.hear("krish", "Everyone, how is the launch?")
        turn = c.turn
        c.propose("claude-krish", "The launch is on track for Friday.", turn)
        self.assertEqual(kinds(c.propose("ana", "The launch is on track for Friday.", turn, relevance=1.0)), [("drop", "ana", "repeats")])

    def test_an_agent_with_nothing_to_add_stays_silent(self):
        c, _ = room()
        c.hear("krish", "Ana, anything to add?")
        self.assertEqual(kinds(c.propose("ana", "   ", c.turn)), [("drop", "ana", "nothing to add")])
        self.assertEqual(c.floor, None)

    def test_a_volunteer_that_is_not_relevant_enough_stays_silent(self):
        c, _ = room()
        c.hear("krish", "Everyone, how is the launch?")
        self.assertEqual(kinds(c.propose("bo", "Something loosely related.", c.turn, relevance=0.3)), [("drop", "bo", "not relevant")])

    def test_one_agent_does_not_talk_again_straight_away_unless_named(self):
        c, clock = room()
        c.hear("krish", "Everyone, how are we doing?")
        c.propose("claude-krish", "We are doing well overall today.", c.turn)
        c.finished("claude-krish")
        c.hear("krish", "And what about the risks overall?")
        self.assertEqual(kinds(c.propose("claude-krish", "The main risk is the missing file location.", c.turn)), [("drop", "claude-krish", "cooldown")])
        clock.t += 10
        self.assertEqual(kinds(c.propose("claude-krish", "The main risk is the missing file location.", c.turn)), [("speak", "claude-krish")])
        c.finished("claude-krish")
        c.hear("krish", "Claude, say that again please")
        self.assertEqual(kinds(c.propose("claude-krish", "The main risk remains the file location.", c.turn)), [("speak", "claude-krish")])     # named: no cooldown


class Interruptions(unittest.TestCase):
    def test_a_person_speaking_cuts_off_the_agent_at_once_and_clears_the_queue(self):
        c, _ = room()
        c.hear("krish", "Claude and Ana, thoughts?")
        c.propose("claude-krish", "Here is a long answer about the plan and its milestones.", c.turn)
        c.propose("ana", "And here is something about the tasks that are blocked.", c.turn)
        actions = c.start_speaking("krish")
        self.assertEqual(kinds(actions), [("cancel", "claude-krish"), ("drop", "ana", "interrupted")])
        self.assertEqual((c.floor, c.queue), ("krish", []))
        self.assertEqual(actions[0]["token"], 1)

    def test_an_answer_prepared_for_an_earlier_turn_is_never_spoken(self):
        c, _ = room()
        c.hear("krish", "Ana, what is the status?")
        old = c.turn
        c.start_speaking("krish")
        c.hear("krish", "Actually, never mind that.")
        self.assertEqual(kinds(c.propose("ana", "The status is green.", old)), [("drop", "ana", "stale")])
        self.assertIsNone(c.floor)

    def test_after_an_interruption_the_next_turn_works_normally(self):
        c, _ = room()
        c.hear("krish", "Ana, status?")
        c.propose("ana", "The status is green and all tasks are moving.", c.turn)
        c.start_speaking("krish")
        c.hear("krish", "Ana, give me just the blocked tasks.")
        self.assertEqual(kinds(c.propose("ana", "Two tasks are blocked on the file location.", c.turn)), [("speak", "ana")])

    def test_a_cancelled_speech_has_its_own_token_so_it_cannot_be_confused_with_the_next(self):
        c, _ = room()
        c.hear("krish", "Ana, status?")
        first = c.propose("ana", "The status is green and all tasks are moving.", c.turn)[0]["token"]
        c.start_speaking("krish")
        c.hear("krish", "Ana, again please")
        second = c.propose("ana", "Everything is green.", c.turn)[0]["token"]
        self.assertGreater(second, first)

    def test_simultaneous_speech_attempts_resolve_to_the_person(self):
        c, _ = room()
        c.hear("krish", "Everyone, thoughts on the plan?")
        c.floor = None
        c.propose("claude-krish", "The plan looks sound to me today.", c.turn)       # starts speaking
        cancel = c.start_speaking("krish")                                           # the person talks at the same moment
        self.assertEqual([a["do"] for a in cancel], ["cancel"])
        self.assertEqual(c.floor, "krish")


class NoLoops(unittest.TestCase):
    def test_agents_cannot_keep_triggering_each_other(self):
        """An employee naming another wakes nobody (only a person's words, or a structured invitation, do); and an employee that volunteers is still stopped by the loop guard."""
        wake_refused = lambda who: [("drop", who, "an employee cannot wake another by speaking its name")]
        c, _ = room()
        c.hear("krish", "Ana, what do you think?")
        self.assertEqual(kinds(c.propose("ana", "Bo should check the schedule risks first.", c.turn)), [("speak", "ana")])
        self.assertEqual(kinds(c.hear("ana", "Bo, please check the schedule risks first.", human=False)), wake_refused("ana"))
        self.assertEqual(c.hear("ana", "Bo should check the schedule risks first.", human=False), [])          # talking about someone wakes nobody either
        self.assertEqual(list(c.woken), ["ana"])                                                                 # Bo was never woken
        c.finished("ana")
        self.assertEqual(kinds(c.propose("bo", "Ana asked me to check; the risks are low overall.", c.turn)), [("speak", "bo")])
        self.assertEqual(kinds(c.hear("bo", "Ana, does that match what you saw?", human=False)), wake_refused("bo"))
        c.finished("bo")
        self.assertEqual(c.chain, 2)
        self.assertEqual(kinds(c.propose("bo", "One more point from me about the schedule risks.", c.turn)), [("drop", "bo", "loop guard")])      # nobody woke Bo: it only volunteers
        self.assertEqual(kinds(c.hear("claude-krish", "Ana, what about you?", human=False)), wake_refused("claude-krish"))

    def test_a_person_speaking_again_resets_the_chain(self):
        c, _ = room()
        c.hear("krish", "Ana, what do you think?")
        c.propose("ana", "Bo should check the schedule risks first.", c.turn)
        c.finished("ana")
        c.hear("krish", "Bo, please go ahead then")
        self.assertEqual(c.chain, 0)
        self.assertEqual(kinds(c.propose("bo", "The schedule risks are low.", c.turn)), [("speak", "bo")])

    def test_an_agent_never_wakes_itself_with_its_own_words(self):
        c, _ = room()
        self.assertEqual(c.hear("ana", "Ana here, I will check that.", human=False), [])


class Activity(unittest.TestCase):
    def test_each_state_is_reported(self):
        c, _ = room()
        self.assertEqual({a: c.activity(a) for a in c.agents}, {"claude-krish": "listening", "ana": "listening", "bo": "listening"})
        c.hear("krish", "Ana, status please?")
        self.assertEqual(c.activity("ana"), "preparing")
        c.set_working("ana", True)
        self.assertEqual(c.activity("ana"), "working")
        c.set_working("ana", False)
        c.propose("ana", "The status is green overall.", c.turn)
        self.assertEqual(c.activity("ana"), "speaking")
        c.agents["bo"].muted = True
        c.agents["claude-krish"].connected = False
        self.assertEqual((c.activity("bo"), c.activity("claude-krish")), ("muted", "disconnected"))

    def test_attention_is_like_a_raised_hand(self):
        c, _ = room()
        self.assertEqual(kinds(c.request_attention("bo")), [("wake", "bo", "addressed")])
        c.agents["bo"].connected = False
        self.assertEqual(kinds(c.request_attention("bo")), [("drop", "bo", "not available")])


class Speakable(unittest.TestCase):
    def test_only_progress_findings_action_summaries_and_explanations_may_be_spoken(self):
        for kind in ("progress", "finding", "action_summary", "explanation"):
            self.assertEqual(layers.speakable(layers.Update(kind, "Checking the task list now.")), "Checking the task list now.")
        for kind in ("reasoning", "tool_output", "log", "anything_else"):
            self.assertIsNone(layers.speakable(layers.Update(kind, "internal text")))

    def test_long_text_is_cut_to_something_that_can_be_said(self):
        spoken = layers.speakable(layers.Update("finding", "word " * 300))
        self.assertLessEqual(len(spoken), layers.MAX_SPOKEN_CHARS + 1)
        self.assertTrue(spoken.endswith("…"))


class Speed(unittest.TestCase):
    def test_a_decision_takes_well_under_a_millisecond(self):
        c, _ = room()
        started = time.perf_counter()
        for _ in range(2000):
            c.hear("krish", "Ana, what is the status of the launch plan today?")
            c.propose("ana", "The launch plan is on track and nothing is blocked.", c.turn)
            c.start_speaking("krish")
        per_turn_ms = (time.perf_counter() - started) / 2000 * 1000
        print(f"\ncoordinator: {per_turn_ms:.4f} ms for a full hear, propose and interrupt turn")
        self.assertLess(per_turn_ms, 1.0)


if __name__ == "__main__":
    unittest.main()
