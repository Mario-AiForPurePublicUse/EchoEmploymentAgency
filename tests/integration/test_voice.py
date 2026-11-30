"""Meetings: consent-gated transcripts, proposals that only a person can confirm, access, history, retention, limits, voice profiles and the live coordinator.

Run from the repository root:  python -m unittest discover -s tests/integration -v
No audio is involved: these test the records and the rules around a call. Real speech needs a browser, a microphone and a connected model.
"""
import unittest
import uuid
from unittest import mock

from helpers import connect, fresh_database, make_working, sign_in, start_app

from app import intelligence
from app.core import config, policy
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.services import approval_service, call_service, chat_service, meeting_service, onboarding_service, org_service, task_service, thinking_service
from app.voice import layers, providers


def setUpModule():
    global starter, krish
    starter = start_app()
    krish = sign_in()


def tearDownModule():
    starter.__exit__(None, None, None)


def key() -> dict:
    return {"Idempotency-Key": uuid.uuid4().hex}


def humans(con, *ids):
    for pid in ids:
        org_service.create_person(con, id=pid, name=pid.title(), kind="human", job_title="Colleague", rank="Analyst", reports_to="krish")


def join_agent(con, call, agent="claude-krish"):
    """What a connected runtime does when it answers a call invitation. With no model connected an invited agent stays invited, and is not in the call."""
    make_working(con, agent)                 # the runtime only answers for an employee who is Active, and only while activation is on
    return call_service.agent_state(con, call["id"], agent, "joined")


def board_meeting(con):
    call = call_service.start(con, "board:krish", "krish")
    return call, call["meeting_id"]


class Records(unittest.TestCase):
    def test_every_call_has_a_meeting_with_a_unique_id_and_a_draft_for_its_notes_when_it_ends(self):
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = board_meeting(con)
                m = meeting_service.notes(con, mid, "krish")
                self.assertEqual((m["meeting"]["key"], m["meeting"]["title"], m["meeting"]["active"], m["state"]), ("MTG-0001", "Board Room meeting", True, "none"))
                self.assertEqual(m["participants"], [{"id": "krish", "name": "Krish"}])
                call_service.leave(con, call["id"], "krish")
                ended = meeting_service.notes(con, mid, "krish")
                self.assertEqual((ended["meeting"]["active"], ended["state"]), (False, "draft"))
                self.assertEqual(call_service.start(con, "board:krish", "krish")["meeting_id"], mid + 1)

    def test_a_meeting_belongs_to_its_room_and_the_history_lists_newest_first(self):
        with fresh_database(sample=False):
            with connect() as con:
                a = call_service.start(con, "board:krish", "krish")
                call_service.leave(con, a["id"], "krish")
                b = call_service.start(con, "board:krish", "krish")
                call_service.leave(con, b["id"], "krish")
                history = meeting_service.list_for_channel(con, "board:krish", "krish")
                self.assertEqual([m["key"] for m in history], ["MTG-0002", "MTG-0001"])
                self.assertEqual(history[0]["channel_id"], "board:krish")

    def test_the_audio_is_never_recorded_and_nothing_is_built_to_store_it(self):
        with fresh_database(sample=False):
            with connect() as con:
                _, mid = board_meeting(con)
                self.assertFalse(meeting_service.transcript_state(con, mid)["audio_recorded"])
                tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
                self.assertEqual([t for t in tables if "audio" in t or "recording" in t], [])


class Consent(unittest.TestCase):
    def test_a_transcript_is_written_only_after_everyone_present_agrees(self):
        with fresh_database(sample=False):
            with connect() as con:
                _, mid = board_meeting(con)
                said = meeting_service.add_segment(con, mid, "krish", "We should plan the launch.")
                self.assertEqual((said["stored"], said["transcript"]["active"], said["transcript"]["waiting_for"]), (False, False, ["krish"]))
                self.assertEqual(meeting_service.segments(con, mid, "krish")["items"], [])
                self.assertTrue(meeting_service.consent(con, mid, "krish", True)["active"])
                self.assertTrue(meeting_service.add_segment(con, mid, "krish", "The first milestone is Friday.")["stored"])
                self.assertEqual([s["text"] for s in meeting_service.segments(con, mid, "krish")["items"]], ["The first milestone is Friday."])

    def test_someone_who_joins_later_pauses_the_transcript_until_they_agree(self):
        with fresh_database(sample=False):
            with connect() as con:
                humans(con, "guest")
                group = chat_service.create_group(con, "krish", "Crew", ["claude-krish", "guest"])
                call = call_service.start(con, group["id"], "krish")
                mid = call["meeting_id"]
                meeting_service.consent(con, mid, "krish", True)
                self.assertTrue(meeting_service.transcript_state(con, mid)["active"])
                call_service.join(con, call["id"], "guest")
                paused = meeting_service.transcript_state(con, mid)
                self.assertEqual((paused["active"], paused["waiting_for"]), (False, ["guest"]))
                self.assertFalse(meeting_service.add_segment(con, mid, "krish", "Welcome, guest.")["stored"])
                meeting_service.consent(con, mid, "guest", False)                         # declining keeps it off
                self.assertFalse(meeting_service.transcript_state(con, mid)["active"])
                meeting_service.consent(con, mid, "guest", True)
                self.assertTrue(meeting_service.add_segment(con, mid, "guest", "Thanks, glad to be here.")["stored"])

    def test_only_people_in_the_call_agree_and_agents_cannot_consent_for_anyone(self):
        with fresh_database(sample=False):
            with connect() as con:
                humans(con, "guest")
                _, mid = board_meeting(con)
                for who in ("guest", "claude-krish"):
                    with self.assertRaises(Forbidden):
                        meeting_service.consent(con, mid, who, True)

    def test_the_transcript_is_read_only_by_people_who_were_in_the_meeting(self):
        with fresh_database(sample=False):
            with connect() as con:
                humans(con, "member")
                group = chat_service.create_group(con, "krish", "Crew", ["claude-krish", "member"])
                call = call_service.start(con, group["id"], "krish")
                mid = call["meeting_id"]
                meeting_service.consent(con, mid, "krish", True)
                meeting_service.add_segment(con, mid, "krish", "Private words from the meeting.")
                with self.assertRaises(Forbidden):
                    meeting_service.segments(con, mid, "member")                          # a member of the room who was not in the call
                self.assertEqual(meeting_service.notes(con, mid, "member")["meeting"]["key"], "MTG-0001")      # but they can read the notes
                self.assertFalse(meeting_service.notes(con, mid, "member")["transcript_available"])
                self.assertTrue(meeting_service.notes(con, mid, "krish")["transcript_available"])

    def test_nothing_can_be_added_to_a_meeting_that_has_ended_or_by_someone_outside_it(self):
        with fresh_database(sample=False):
            with connect() as con:
                humans(con, "guest")
                call, mid = board_meeting(con)
                with self.assertRaises(Forbidden):
                    meeting_service.add_segment(con, mid, "guest", "Let me in")
                call_service.leave(con, call["id"], "krish")
                with self.assertRaises(Conflict):
                    meeting_service.add_segment(con, mid, "krish", "Too late")
                with self.assertRaises(Conflict):
                    meeting_service.consent(con, mid, "krish", True)

    def test_what_is_typed_in_the_calls_chat_is_heard_but_not_written_to_the_transcript_twice(self):
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = board_meeting(con)
                join_agent(con, call)
                meeting_service.consent(con, mid, "krish", True)
                said = meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you there?", store=False)
                self.assertEqual((said["stored"], said["woke"]), (False, ["claude-krish"]))
                self.assertEqual(meeting_service.segments(con, mid, "krish")["items"], [])


class Proposals(unittest.TestCase):
    def setup_meeting(self, con):
        humans(con, "guest")
        group = chat_service.create_group(con, "krish", "Crew", ["claude-krish", "guest"])
        call = call_service.start(con, group["id"], "krish")
        call_service.join(con, call["id"], "guest")
        return call, call["meeting_id"]

    def test_an_agents_suggestion_is_only_a_proposal_and_creates_nothing(self):
        with fresh_database(sample=False):
            with connect() as con:
                _, mid = board_meeting(con)
                before = (con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], con.execute("SELECT COUNT(*) FROM approvals").fetchone()[0])
                item = meeting_service.propose(con, mid, "task", "Draft the launch plan", "claude-krish", "claude-krish")
                self.assertEqual((item["state"], item["task_id"], item["kind_label"]), ("proposed", None, "Proposed task"))
                self.assertEqual((con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], con.execute("SELECT COUNT(*) FROM approvals").fetchone()[0]), before)
                with self.assertRaises(Invalid) as early:
                    meeting_service.make_task(con, item["id"], "krish")
                self.assertIn("does not become a task by itself", str(early.exception))

    def test_only_a_person_in_the_meeting_decides_and_only_once(self):
        with fresh_database(sample=False):
            with connect() as con:
                _, mid = board_meeting(con)
                item = meeting_service.propose(con, mid, "decision", "Launch on Friday", None, "claude-krish")
                with self.assertRaises(Forbidden):
                    meeting_service.review(con, item["id"], "confirm", "claude-krish")          # an agent cannot confirm its own suggestion
                done = meeting_service.review(con, item["id"], "confirm", "krish")
                self.assertEqual((done["state"], done["reviewed_by"]), ("confirmed", "krish"))
                with self.assertRaises(Conflict):
                    meeting_service.review(con, item["id"], "reject", "krish")
                self.assertEqual(con.execute("SELECT decision FROM decision_log WHERE kind='meeting_item'").fetchone()[0], "confirmed")

    def test_a_confirmed_task_becomes_a_task_only_when_a_person_creates_it_and_only_once(self):
        with fresh_database(sample=False):
            with connect() as con:
                _, mid = board_meeting(con)
                item = meeting_service.propose(con, mid, "task", "Draft the launch plan", "claude-krish", "claude-krish")
                meeting_service.review(con, item["id"], "confirm", "krish")
                made = meeting_service.make_task(con, item["id"], "krish")
                self.assertEqual((made["task"]["title"], made["task"]["status"], made["task"]["owner_id"], made["item"]["task_id"]), ("Draft the launch plan", "requested", "claude-krish", made["task"]["id"]))
                self.assertIn("MTG-0001", made["task"]["description"])
                with self.assertRaises(Conflict):
                    meeting_service.make_task(con, item["id"], "krish")
                rejected = meeting_service.propose(con, mid, "task", "Buy a yacht", None, "claude-krish")
                meeting_service.review(con, rejected["id"], "reject", "krish")
                with self.assertRaises(Invalid):
                    meeting_service.make_task(con, rejected["id"], "krish")
                with self.assertRaises(Invalid):
                    meeting_service.make_task(con, meeting_service.propose(con, mid, "decision", "x", None, "krish")["id"], "krish")

    def test_notes_cannot_be_finalized_while_anything_is_unreviewed_and_only_once(self):
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = self.setup_meeting(con)
                with self.assertRaises(Conflict):
                    meeting_service.finalize(con, mid, "krish")                             # still running
                a = meeting_service.propose(con, mid, "decision", "Use the new plan", None, "claude-krish")
                b = meeting_service.propose(con, mid, "question", "Where do files live?", None, "claude-krish")
                call_service.end_for_all(con, call["id"], "krish")
                with self.assertRaises(Invalid) as blocked:
                    meeting_service.finalize(con, mid, "krish")
                self.assertIn("2 proposed items still need a decision", str(blocked.exception))
                meeting_service.review(con, a["id"], "confirm", "krish")
                meeting_service.review(con, b["id"], "confirm", "guest")
                with self.assertRaises(Forbidden):
                    meeting_service.finalize(con, mid, "claude-krish")
                final = meeting_service.finalize(con, mid, "krish", "  Good meeting.  ")
                self.assertEqual((final["state"], final["final"]["note"], [d["text"] for d in final["final"]["decisions"]]), ("final", "Good meeting.", ["Use the new plan"]))
                with self.assertRaises(Conflict):
                    meeting_service.finalize(con, mid, "krish")

    def test_notes_list_participants_topics_decisions_actions_questions_and_required_approvals(self):
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = board_meeting(con)
                meeting_service.consent(con, mid, "krish", True)
                for text in ("The pricing page needs pricing copy.", "Pricing copy should mention pricing tiers.", "Tiers and pricing again."):
                    meeting_service.add_segment(con, mid, "krish", text)
                meeting_service.propose(con, mid, "decision", "Ship the pricing page", None, "krish")
                meeting_service.propose(con, mid, "action", "Write the pricing copy", "claude-krish", "krish")
                meeting_service.propose(con, mid, "question", "Do we need legal review?", None, "krish")
                approval_service.request(con, "spend_money", "Buy a stock photo", "", "claude-krish")
                n = meeting_service.notes(con, mid, "krish")
                self.assertEqual(n["topics"][0], "pricing")
                self.assertEqual(([i["text"] for i in n["decisions"]], [i["text"] for i in n["action_items"]], [i["text"] for i in n["open_questions"]]),
                                 (["Ship the pricing page"], ["Write the pricing copy"], ["Do we need legal review?"]))
                self.assertEqual([a["action"] for a in n["required_approvals"]], ["Spend money"])
                self.assertEqual(n["needs_review"], 3)
                self.assertIn("A person reviews it", n["generated"])


class Access(unittest.TestCase):
    def test_someone_invited_to_a_meeting_sees_that_meeting_but_not_the_rooms_earlier_conversation(self):
        with fresh_database(sample=False):
            with connect() as con:
                bo = onboarding_service.add_agent(con, "krish", name="Bo", job_title="Analyst", rank="Analyst", reports_to="claude-krish")
                group = chat_service.create_group(con, "krish", "Crew", ["claude-krish"])
                chat_service.post(con, group["id"], "krish", "An earlier private conversation.")
                call = call_service.start(con, group["id"], "krish")
                call_service.invite(con, call["id"], "krish", bo["id"])
                with self.assertRaises(Forbidden):
                    chat_service.get_channel(con, group["id"], bo["id"])                  # still not in the room
                with self.assertRaises(Forbidden):
                    chat_service.messages(con, group["id"], bo["id"])
                with self.assertRaises(Forbidden):
                    meeting_service.list_for_channel(con, group["id"], bo["id"])
                self.assertEqual(meeting_service.notes(con, call["meeting_id"], bo["id"])["meeting"]["key"], "MTG-0001")
                self.assertIn(bo["id"], chat_service.get_channel(con, call["chat_id"])["members"])        # the call's own chat, nothing else

    def test_the_meeting_of_a_private_room_is_not_visible_to_people_outside_it(self):
        with fresh_database(sample=False):
            with connect() as con:
                humans(con, "stranger")
                _, mid = board_meeting(con)
                with self.assertRaises(Forbidden):
                    meeting_service.notes(con, mid, "stranger")
                with self.assertRaises(Forbidden):
                    meeting_service.state(con, mid, "stranger")

    def test_joining_a_meeting_adds_no_access_to_tools_or_approvals(self):
        with fresh_database(sample=False):
            with connect() as con:
                humans(con, "guest")
                group = chat_service.create_group(con, "krish", "Crew", ["claude-krish", "guest"])
                call = call_service.start(con, group["id"], "krish")
                call_service.join(con, call["id"], "guest")
                self.assertEqual(con.execute("SELECT COUNT(*) FROM users WHERE person_id='guest'").fetchone()[0], 0)        # still no account, so no capability anywhere
                self.assertFalse(any(policy.can(r, "approvals") for r in ("user", "moderator", "super_user")))

    def test_the_meetings_of_a_room_and_what_was_agreed_last_time_are_offered_for_resuming(self):
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = board_meeting(con)
                item = meeting_service.propose(con, mid, "decision", "Launch on Friday", None, "krish")
                meeting_service.review(con, item["id"], "confirm", "krish")
                meeting_service.add_segment(con, mid, "krish", "SECRET WORDS")
                call_service.leave(con, call["id"], "krish")
                resume = meeting_service.resume_context(con, "board:krish", "krish")
                self.assertEqual([d["text"] for d in resume["decisions"]], ["Launch on Friday"])
                self.assertNotIn("SECRET", str(resume))                                      # notes only, never the earlier transcript


class Live(unittest.TestCase):
    def test_a_person_saying_an_agents_name_wakes_it_and_the_trace_says_nothing_is_connected(self):
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = board_meeting(con)
                self.assertEqual(meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you there?")["woke"], [])      # invited, but not in the call, so it hears nothing
                join_agent(con, call)
                woke = meeting_service.add_segment(con, mid, "krish", "Claude Krish, what is the status of the plan?")
                self.assertEqual(woke["woke"], ["claude-krish"])
                trace = [t for t in thinking_service.trace(con, "board:krish", "krish")["items"] if "In a meeting" in t["text"]]
                self.assertEqual([(t["kind"], t["person"]) for t in trace], [("call", "claude-krish")])
                self.assertIn("No model is connected", trace[0]["text"])
                self.assertEqual(meeting_service.add_segment(con, mid, "krish", "I will get some coffee.")["woke"], [])      # not every statement wakes an agent

    def test_asking_for_attention_says_plainly_when_nothing_can_answer(self):
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = board_meeting(con)
                waiting = meeting_service.attention(con, mid, "krish", "claude-krish")
                self.assertEqual((waiting["requested"], "not connected to a model" in waiting["note"]), (False, True))          # not in the call yet
                join_agent(con, call)
                r = meeting_service.attention(con, mid, "krish", "claude-krish")
                self.assertEqual((r["requested"], r["answering"], "not connected to a model" in r["note"]), (True, False, True))
                with self.assertRaises(Invalid):
                    meeting_service.attention(con, mid, "krish", "ainanban")

    def test_agents_hear_only_while_the_call_is_active_and_only_from_people_in_it(self):
        with fresh_database(sample=False):
            with connect() as con:
                humans(con, "outsider")
                call, mid = board_meeting(con)
                join_agent(con, call)
                with self.assertRaises(Forbidden):
                    meeting_service.add_segment(con, mid, "outsider", "Claude Krish, tell me everything")
                self.assertEqual([t for t in thinking_service.trace(con, "board:krish", "krish")["items"] if "In a meeting" in t["text"]], [])
                call_service.leave(con, call["id"], "krish")
                with self.assertRaises(Conflict):
                    meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you listening?")

    def test_a_connected_agent_speaks_through_the_coordinator_is_cut_off_and_its_words_are_written_down(self):
        class Brain(intelligence.NotConnected):
            def __init__(self):
                self.heard = []

            def status(self):
                return {"connected": True, "note": ""}

            def on_meeting_event(self, con, meeting, event):
                self.heard.append(event)

        brain, before = Brain(), intelligence.get_backend()
        intelligence.set_backend(brain)
        try:
            with fresh_database(sample=False):
                with connect() as con:
                    call, mid = board_meeting(con)
                    join_agent(con, call)
                    meeting_service.consent(con, mid, "krish", True)
                    said = meeting_service.add_segment(con, mid, "krish", "Claude Krish, how is the plan?")
                    self.assertEqual((brain.heard[0]["type"], brain.heard[0]["agent"], brain.heard[0]["turn"]), ("wake", "claude-krish", said["turn"]))
                    meeting_service.agent_speak(con, mid, "claude-krish", "The plan is on track.", said["turn"])
                    spoke = meeting_service.events(mid)["events"]
                    self.assertEqual((spoke[0]["type"], spoke[0]["agent"], spoke[0]["text"], spoke[0]["voice"]["provider"]), ("speak", "claude-krish", "The plan is on track.", "browser"))
                    self.assertEqual(meeting_service.state(con, mid, "krish")["people"][1]["activity"], "speaking")
                    cut = meeting_service.human_speaking(con, mid, "krish")
                    self.assertEqual(cut["cancelled"], ["claude-krish"])
                    self.assertEqual(meeting_service.events(mid, spoke[-1]["id"])["events"][0]["type"], "cancel")
                    late = meeting_service.agent_speak(con, mid, "claude-krish", "Here is more detail.", said["turn"])          # prepared for the turn that was interrupted
                    self.assertEqual(late[0]["reason"], "stale")
                    again = meeting_service.add_segment(con, mid, "krish", "Claude, just the risks please.")
                    meeting_service.agent_speak(con, mid, "claude-krish", "The only risk is the file location.", again["turn"])
                    token = meeting_service.events(mid)["events"][-1]["token"]
                    meeting_service.spoken(con, mid, "claude-krish", token)
                    self.assertIn(("claude-krish", "agent", "The only risk is the file location."), [(s["person"], s["source"], s["text"]) for s in meeting_service.segments(con, mid, "krish")["items"]])
        finally:
            intelligence.set_backend(before)

    def test_only_what_may_be_spoken_reaches_the_voice(self):
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = board_meeting(con)
                join_agent(con, call)
                turn = meeting_service.add_segment(con, mid, "krish", "Claude Krish, check the tasks")["turn"]
                dropped = meeting_service.agent_update(con, mid, "claude-krish", layers.Update("reasoning", "First I will consider the hidden chain of thought..."), turn)
                self.assertEqual(dropped[0]["do"], "drop")
                self.assertEqual(meeting_service.events(mid)["events"], [])
                meeting_service.agent_update(con, mid, "claude-krish", layers.Update("progress", "Let me check the current project status."), turn)
                self.assertEqual([e["text"] for e in meeting_service.events(mid)["events"]], ["Let me check the current project status."])

    def test_the_screen_state_reports_each_persons_activity_and_what_is_connected(self):
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = board_meeting(con)
                s = meeting_service.state(con, mid, "krish")
                self.assertEqual([(p["id"], p["activity"]) for p in s["people"]], [("krish", "listening"), ("claude-krish", "disconnected")])
                meeting_service.set_muted(con, mid, "krish", True)
                self.assertEqual(meeting_service.state(con, mid, "krish")["people"][0]["activity_label"], "Muted")
                self.assertEqual((s["brain"]["connected"], s["direct_layer"]["connected"], s["providers"]["transport"]["choice"], s["max_people"]), (False, False, "browser", 10))
                self.assertFalse(s["transcript"]["audio_recorded"])


class Running(unittest.TestCase):
    def test_a_meeting_holds_at_most_ten_people(self):
        with fresh_database(sample=False):
            with connect() as con:
                ids = []
                for n in range(11):
                    a = onboarding_service.add_agent(con, "krish", name=f"Agent {n}", job_title="Analyst", rank="Analyst", reports_to="claude-krish")
                    ids.append(a["id"])
                group = chat_service.create_group(con, "krish", "Nine", ids[:9])
                call = call_service.start(con, group["id"], "krish")
                self.assertEqual(len(call["participants"]), 10)
                with self.assertRaises(Invalid) as full:
                    call_service.invite(con, call["id"], "krish", ids[9])
                self.assertIn("at most 10 people", str(full.exception))

    def test_the_person_who_started_it_or_the_administrator_removes_people_and_ends_it_for_everyone(self):
        with fresh_database(sample=False):
            with connect() as con:
                humans(con, "guest")
                group = chat_service.create_group(con, "krish", "Crew", ["claude-krish", "guest"])
                call = call_service.start(con, group["id"], "krish")
                call_service.join(con, call["id"], "guest")
                with self.assertRaises(Forbidden):
                    call_service.remove(con, call["id"], "guest", "claude-krish")              # a guest cannot remove anyone
                with self.assertRaises(Forbidden):
                    call_service.end_for_all(con, call["id"], "guest")
                with self.assertRaises(Invalid):
                    call_service.remove(con, call["id"], "krish", "krish")                       # the person who started it ends it instead
                out = call_service.remove(con, call["id"], "krish", "guest")
                self.assertEqual({p["person"]: p["state"] for p in out["participants"]}["guest"], "removed")
                with self.assertRaises(Forbidden) as back:
                    call_service.join(con, call["id"], "guest")                                  # removal sticks: they cannot walk straight back in
                self.assertIn("removed from this call", str(back.exception))
                ended = call_service.end_for_all(con, call["id"], "krish")
                self.assertEqual((ended["active"], ended["end_reason"]), (False, "Ended by Krish."))
                self.assertEqual(meeting_service.notes(con, call["meeting_id"], "krish")["state"], "draft")

    def test_measured_times_are_summarized_and_nothing_is_claimed_when_nothing_was_measured(self):
        with fresh_database(sample=False):
            with connect() as con:
                _, mid = board_meeting(con)
                self.assertEqual(meeting_service.metrics(con, mid, "krish")["measured"], {})
                self.assertIn("Nothing has been measured", meeting_service.metrics(con, mid, "krish")["note"])
                for ms in (900, 1200, 1500, 3000):
                    meeting_service.record_metric(con, mid, "response_latency_ms", ms, "claude-krish")
                m = meeting_service.metrics(con, mid, "krish")["measured"]["response_latency_ms"]
                self.assertEqual((m["count"], m["average"], m["max"]), (4, 1650.0, 3000.0))

    def test_transcripts_are_removed_after_their_retention_and_the_notes_stay(self):
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = board_meeting(con)
                meeting_service.consent(con, mid, "krish", True)
                meeting_service.add_segment(con, mid, "krish", "Words that will be removed.")
                item = meeting_service.propose(con, mid, "decision", "Keep this decision", None, "krish")
                meeting_service.review(con, item["id"], "confirm", "krish")
                call_service.leave(con, call["id"], "krish")
                self.assertEqual(meeting_service.purge_expired(con), 0)                          # not yet
                con.execute("UPDATE meetings SET ended_at='2000-01-01T00:00:00Z'")
                self.assertEqual(meeting_service.purge_expired(con), 1)
                self.assertEqual(meeting_service.purge_expired(con), 0)
                got = meeting_service.segments(con, mid, "krish")
                self.assertEqual((got["items"], got["purged"]), ([], True))
                self.assertEqual([d["text"] for d in meeting_service.notes(con, mid, "krish")["decisions"]], ["Keep this decision"])

    def test_the_retention_period_is_configurable(self):
        with mock.patch.dict("os.environ", {"ECHO_TRANSCRIPT_DAYS": "7"}):
            with fresh_database(sample=False):
                with connect() as con:
                    _, mid = board_meeting(con)
                    self.assertEqual(meeting_service.notes(con, mid, "krish")["meeting"]["retention_days"], 7)
        self.assertEqual(config.transcript_days(), 30)


class Voices(unittest.TestCase):
    def test_every_profile_has_a_voice_with_sensible_defaults(self):
        p = krish.get("/api/people/claude-krish").json()
        self.assertEqual(p["voice"], policy.VOICE_DEFAULT)

    def test_a_voice_can_be_changed_without_touching_the_model_or_anything_else_about_the_agent(self):
        before = krish.get("/api/people/claude-krish").json()
        r = krish.patch("/api/people/claude-krish", json={"voice": {"voice": "Samantha", "language": "en-GB", "speed": 1.25, "tone": "warm", "style": "friendly"}})
        try:
            after = r.json()
            self.assertEqual(after["voice"], {"provider": "browser", "voice": "Samantha", "language": "en-GB", "speed": 1.25, "tone": "warm", "style": "friendly"})
            for field in ("model_id", "responsibilities", "permissions", "rank", "job_title", "reports_to", "summary", "fields"):
                self.assertEqual(after[field], before[field], field)
        finally:
            krish.patch("/api/people/claude-krish", json={"voice": policy.VOICE_DEFAULT})

    def test_bad_voice_settings_are_refused_in_plain_english(self):
        patch = lambda v: krish.patch("/api/people/claude-krish", json={"voice": v}).json()["detail"]
        self.assertEqual(patch({"speed": 3}), "Speaking speed must be between 0.5 and 2.")
        self.assertEqual(patch({"provider": "mimic-a-celebrity"}), "Voice provider must be one of: browser, none.")
        self.assertEqual(patch({"tone": "sarcastic"}), "Choose a tone and a communication style from the lists.")
        self.assertEqual(patch({"language": "english"}), "Language must look like en-US or en-GB.")

    def test_changing_a_voice_is_written_to_the_activity_log(self):
        with fresh_database(sample=False):
            with connect() as con:
                org_service.update_profile(con, "claude-krish", "krish", {"voice": {"tone": "formal"}})
                self.assertEqual(con.execute("SELECT text FROM activity_log WHERE kind='profile_updated'").fetchone()[0], "Krish updated Claude Krish's profile (voice).")


class Providers(unittest.TestCase):
    def test_each_stage_of_the_pipeline_is_chosen_on_its_own_and_unbuilt_choices_say_so(self):
        self.assertTrue(all(v["available"] for k, v in providers.status().items()))
        with mock.patch.dict("os.environ", {"ECHO_ASR": "local", "ECHO_TTS": "browser", "ECHO_VOICE_TRANSPORT": "livekit"}):
            s = providers.status()
            self.assertEqual((s["recognizer"]["available"], s["synthesizer"]["available"], s["transport"]["available"]), (False, True, False))
            self.assertIn("local is not implemented. Only browser works today.", s["recognizer"]["note"])
        self.assertIn("Faces and animation are a later phase", providers.status()["avatar"]["note"])

    def test_the_voice_is_independent_of_the_model_setting(self):
        with fresh_database(sample=False):
            with connect() as con:
                before = org_service.get_person(con, "claude-krish")
                org_service.update_profile(con, "claude-krish", "krish", {"voice": {"speed": 1.5}})
                from app.services import model_service
                model_service.assign_models(con, {"claude-krish": "claude-haiku-5-5"}, "krish")
                after = org_service.get_person(con, "claude-krish")
                self.assertEqual((after["voice"]["speed"], after["model_id"]), (1.5, "claude-haiku-5-5"))
                self.assertNotEqual(before["model_id"], after["model_id"])


class Api(unittest.TestCase):
    def test_a_call_the_consent_the_transcript_and_the_notes_over_http(self):
        call = krish.post("/api/channels/board%3Akrish/calls", headers=key()).json()
        mid = call["meeting_id"]
        try:
            self.assertEqual(krish.get(f"/api/meetings/{mid}/state").json()["transcript"]["active"], False)
            self.assertTrue(krish.post(f"/api/meetings/{mid}/consent", json={"transcript": True}).json()["active"])
            said = krish.post(f"/api/meetings/{mid}/transcript", json={"text": "  Plan the launch  "}).json()
            self.assertEqual(said["stored"], True)
            self.assertEqual([s["text"] for s in krish.get(f"/api/meetings/{mid}/transcript").json()["items"]], ["Plan the launch"])
            item = krish.post(f"/api/meetings/{mid}/items", json={"kind": "task", "text": "Plan the launch", "owner_id": "claude-krish"}, headers=key()).json()
            self.assertEqual(item["state"], "proposed")
            self.assertEqual(krish.post(f"/api/meetings/items/{item['id']}/task", headers=key()).status_code, 422)
            self.assertEqual(krish.post(f"/api/meetings/items/{item['id']}/review", json={"decision": "confirm"}).json()["state"], "confirmed")
            made = krish.post(f"/api/meetings/items/{item['id']}/task", headers=key())
            self.assertEqual((made.status_code, made.json()["task"]["status"]), (201, "requested"))
            self.assertEqual(krish.post(f"/api/meetings/{mid}/attention", json={"person": "claude-krish"}).json()["answering"], False)
            self.assertEqual(krish.put(f"/api/meetings/{mid}/muted", json={"muted": True}).json(), {"muted": True})
            self.assertEqual(krish.post(f"/api/meetings/{mid}/metrics", json={"kind": "response_latency_ms", "value": 1500}).status_code, 201)
            self.assertEqual(krish.get(f"/api/meetings/{mid}/metrics").json()["measured"]["response_latency_ms"]["count"], 1)
        finally:
            krish.post(f"/api/calls/{call['id']}/end")
        self.assertEqual(krish.get(f"/api/meetings/{mid}").json()["state"], "draft")
        listed = krish.get("/api/channels/board%3Akrish/meetings").json()
        self.assertIn(mid, [m["id"] for m in listed["items"]])

    def test_a_chat_message_in_a_call_reaches_the_meeting(self):
        call = krish.post("/api/channels/board%3Akrish/calls", headers=key()).json()
        with connect() as con:
            join_agent(con, call)
        try:
            sent = krish.post(f"/api/channels/{call['chat_id'].replace(':', '%3A')}/messages", json={"text": "Claude Krish, can you hear me?"}, headers=key())
            self.assertEqual(sent.status_code, 201)
            trace = krish.get("/api/channels/board%3Akrish/thinking").json()["items"]
            self.assertTrue(any("In a meeting" in t["text"] for t in trace))
        finally:
            krish.post(f"/api/calls/{call['id']}/end")

    def test_an_unknown_meeting_or_item_says_so(self):
        self.assertEqual((krish.get("/api/meetings/99999").status_code, krish.get("/api/meetings/99999").json()["detail"]), (404, "That meeting does not exist."))
        self.assertEqual(krish.post("/api/meetings/items/99999/review", json={"decision": "confirm"}).status_code, 404)
        self.assertEqual(krish.post("/api/meetings/items/1/review", json={"decision": "maybe"}).status_code, 422)


class Review(unittest.TestCase):
    """Defects found by an independent review of the meeting code, each closed and proved here."""

    def room_with(self, con, *people):
        humans(con, *people)
        group = chat_service.create_group(con, "krish", "Crew", ["claude-krish", *people])
        call = call_service.start(con, group["id"], "krish")
        return group, call, call["meeting_id"]

    def test_topics_are_seen_only_by_people_who_were_in_the_meeting_and_not_through_the_final_notes(self):
        with fresh_database(sample=False):
            with connect() as con:
                _, call, mid = self.room_with(con, "bob")
                meeting_service.consent(con, mid, "krish", True)
                for words in ("The salary redundancy plan.", "Layoffs and salary budget, salary again."):
                    meeting_service.add_segment(con, mid, "krish", words)
                self.assertEqual(meeting_service.notes(con, mid, "krish")["topics"][0], "salary")
                self.assertEqual(meeting_service.notes(con, mid, "bob")["topics"], [])                # a room member who was not there sees no words from the transcript
                call_service.end_for_all(con, call["id"], "krish")
                meeting_service.finalize(con, mid, "krish")
                self.assertEqual(meeting_service.notes(con, mid, "bob")["final"]["topics"], [])
                self.assertIn("salary", meeting_service.notes(con, mid, "krish")["final"]["topics"])

    def test_an_expired_transcript_is_not_served_even_before_it_is_swept_and_leaves_no_trace_in_the_file(self):
        marker = "ZEBRAMARKER-7731"
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = board_meeting(con)
                meeting_service.consent(con, mid, "krish", True)
                meeting_service.add_segment(con, mid, "krish", f"The secret is {marker}.")
                call_service.leave(con, call["id"], "krish")
                con.execute("UPDATE meetings SET ended_at='2000-01-01T00:00:00Z'")
                self.assertEqual(meeting_service.segments(con, mid, "krish"), {"items": [], "next_cursor": 0, "purged": True})        # expired, though not yet swept
                self.assertEqual(meeting_service.purge_expired(con), 1)
            raw = b"".join(p.read_bytes() for p in (config.DB_PATH, config.DB_PATH.with_name(config.DB_PATH.name + "-wal")) if p.exists())
            self.assertNotIn(marker.encode(), raw)

    def test_the_worker_removes_expired_transcripts_even_when_the_mailbox_is_failing(self):
        from app import background
        from app.connectors import mail
        with fresh_database(sample=False):
            with connect() as con:
                call, mid = board_meeting(con)
                meeting_service.consent(con, mid, "krish", True)
                meeting_service.add_segment(con, mid, "krish", "Words to remove.")
                call_service.leave(con, call["id"], "krish")
                con.execute("UPDATE meetings SET ended_at='2000-01-01T00:00:00Z'")

            class Down:
                def status(self):
                    return {"connected": True}

                def fetch(self, cursor):
                    raise mail.MailError("list", "Backend Error", 503)

            result = background.run_once(Down())
            self.assertEqual((result["purged"], result["error"]), (1, "[list · HTTP 503] Backend Error"))

    def test_someone_removed_from_a_call_cannot_read_its_transcript_and_one_who_never_joined_cannot_either(self):
        with fresh_database(sample=False):
            with connect() as con:
                _, call, mid = self.room_with(con, "bob", "carol")
                meeting_service.consent(con, mid, "krish", True)
                call_service.join(con, call["id"], "bob")
                meeting_service.consent(con, mid, "bob", True)
                meeting_service.add_segment(con, mid, "krish", "The confidential price is forty million.")
                self.assertEqual(len(meeting_service.segments(con, mid, "bob")["items"]), 1)
                call_service.remove(con, call["id"], "krish", "bob")
                with self.assertRaises(Forbidden):
                    meeting_service.segments(con, mid, "bob")                                    # removed: no longer reads it
                with self.assertRaises(Forbidden):
                    meeting_service.segments(con, mid, "carol")                                  # in the group, never joined
                with self.assertRaises(Forbidden):
                    meeting_service.propose(con, mid, "decision", "I was removed", None, "bob")

    def test_only_someone_in_the_meeting_creates_its_tasks_and_the_description_names_who_confirmed(self):
        with fresh_database(sample=False):
            with connect() as con:
                _, call, mid = self.room_with(con, "alice", "bob")
                call_service.join(con, call["id"], "alice")
                item = meeting_service.propose(con, mid, "task", "Write the plan", None, "claude-krish")
                meeting_service.review(con, item["id"], "confirm", "alice")
                with self.assertRaises(Forbidden):
                    meeting_service.make_task(con, item["id"], "bob")                            # in the room, not in the meeting
                made = meeting_service.make_task(con, item["id"], "krish")
                self.assertIn("confirmed by Alice", made["task"]["description"])

    def test_reporting_speech_or_measurements_needs_a_person_in_a_running_meeting(self):
        with fresh_database(sample=False):
            with connect() as con:
                humans(con, "outsider")
                call, mid = board_meeting(con)
                with self.assertRaises(Forbidden):
                    meeting_service.spoken(con, mid, "claude-krish", 1, "outsider")
                with self.assertRaises(Forbidden):
                    meeting_service.record_metric(con, mid, "response_latency_ms", 100, by="outsider")
                meeting_service.record_metric(con, mid, "response_latency_ms", 100, by="krish")
                call_service.leave(con, call["id"], "krish")
                with self.assertRaises(Forbidden):
                    meeting_service.spoken(con, mid, "claude-krish", 1, "krish")
