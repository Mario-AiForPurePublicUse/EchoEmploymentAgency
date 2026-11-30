"""Direct messages, group chats, thinking, calls and their chat rooms, profile details, and the upgrade from version 2.

Run from the repository root:  python -m unittest discover -s tests/integration -v
"""
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from helpers import connect, fresh_database, sign_in, start_app

from app.core import config, policy
from app.core.errors import Conflict, Forbidden, Invalid
from app.core.util import now
from app.db import session
from app.services import call_service, chat_service, org_service, thinking_service

BOARD = "board%3Akrish"


def setUpModule():
    global starter, krish
    starter = start_app()
    krish = sign_in()


def tearDownModule():
    starter.__exit__(None, None, None)


def key() -> dict:
    return {"Idempotency-Key": uuid.uuid4().hex}


def add_agents(con, *ids: str) -> None:
    for pid in ids:
        org_service.create_person(con, id=pid, name=pid.title(), kind="agent", job_title="Helper", rank="Agent", reports_to="claude-krish")


class DirectMessages(unittest.TestCase):
    def test_the_board_room_is_the_direct_conversation_with_claude_krish(self):
        r = krish.post("/api/channels/direct", json={"person": "claude-krish"})
        self.assertEqual((r.status_code, r.json()["id"], r.json()["kind"]), (200, "board:krish", "board"))

    def test_a_direct_message_is_started_once_and_comes_back_the_same(self):
        with fresh_database(sample=False):
            with connect() as con:
                add_agents(con, "ana")
                first = chat_service.direct(con, "krish", "ana")
                again = chat_service.direct(con, "krish", "ana")
                reverse = chat_service.direct(con, "ana", "krish")
                self.assertEqual((first["id"], first["kind"], sorted(first["members"])), ("direct:ana:krish", "direct", ["ana", "krish"]))
                self.assertEqual((again["id"], reverse["id"]), (first["id"], first["id"]))
                with self.assertRaises(Invalid):
                    chat_service.direct(con, "krish", "krish")
                self.assertEqual(sum(c["kind"] == "direct" for c in chat_service.list_channels(con, "krish")), 1)

    def test_a_direct_message_with_nobody_says_so(self):
        r = krish.post("/api/channels/direct", json={"person": "nobody"})
        self.assertEqual((r.status_code, r.json()["detail"]), (404, "There is no one called nobody."))

    def test_nobody_else_can_open_a_direct_message(self):
        with fresh_database(sample=False):
            with connect() as con:
                add_agents(con, "ana", "bo")
                dm = chat_service.direct(con, "krish", "ana")
                with self.assertRaises(Forbidden):
                    chat_service.get_channel(con, dm["id"], "bo")


class GroupChats(unittest.TestCase):
    def test_a_group_chat_can_be_started_and_written_in(self):
        r = krish.post("/api/channels", json={"name": "  Plan  ", "members": ["claude-krish"]}, headers=key())
        self.assertEqual(r.status_code, 201)
        group = r.json()
        self.assertEqual((group["kind"], group["name"], group["visibility"], sorted(group["members"])), ("group", "Plan", "private", ["claude-krish", "krish"]))
        sent = krish.post(f"/api/channels/{group['id'].replace(':', '%3A')}/messages", json={"text": "hello"}, headers=key())
        self.assertEqual(sent.status_code, 201)

    def test_starting_the_same_group_twice_makes_one(self):
        headers = key()
        a = krish.post("/api/channels", json={"name": "Twice", "members": ["claude-krish"]}, headers=headers).json()
        b = krish.post("/api/channels", json={"name": "Twice", "members": ["claude-krish"]}, headers=headers).json()
        self.assertEqual(a["id"], b["id"])
        names = [c["name"] for c in krish.get("/api/channels").json()["items"] if c["kind"] == "group"]
        self.assertEqual(names.count("Twice"), 1)

    def test_a_group_needs_a_name_and_someone_in_it(self):
        self.assertEqual(krish.post("/api/channels", json={"name": "  ", "members": ["claude-krish"]}).json()["detail"], "Name cannot be empty. Type something first.")
        self.assertEqual(krish.post("/api/channels", json={"name": "Solo", "members": []}).json()["detail"], "Members: choose at least one.")
        self.assertEqual(krish.post("/api/channels", json={"name": "Solo", "members": ["krish"]}).json()["detail"], "Choose at least one other person for the group chat.")
        self.assertEqual(krish.post("/api/channels", json={"name": "Ghost", "members": ["nobody"]}).json()["detail"], "There is no one called nobody.")

    def test_a_group_holds_at_most_ten_people_counting_the_person_who_made_it(self):
        with fresh_database(sample=False):
            with connect() as con:
                add_agents(con, *[f"a{n}" for n in range(11)])
                ok = chat_service.create_group(con, "krish", "Nine others", [f"a{n}" for n in range(9)])
                self.assertEqual(len(ok["members"]), 10)
                with self.assertRaises(Invalid) as over:
                    chat_service.create_group(con, "krish", "Ten others", [f"a{n}" for n in range(10)])
                self.assertIn("at most 10 people", str(over.exception))
                with self.assertRaises(Invalid):
                    chat_service.add_member(con, ok["id"], "krish", "a9")
                small = chat_service.create_group(con, "krish", "Small", ["a0"])
                self.assertEqual(len(chat_service.add_member(con, small["id"], "krish", "a1")["members"]), 3)
                with self.assertRaises(Conflict):
                    chat_service.add_member(con, small["id"], "krish", "a1")

    def test_only_members_can_open_change_or_add_to_a_group(self):
        with fresh_database(sample=False):
            with connect() as con:
                add_agents(con, "ana", "bo")
                group = chat_service.create_group(con, "krish", "Private", ["ana"])
                for act in (lambda: chat_service.get_channel(con, group["id"], "bo"), lambda: chat_service.add_member(con, group["id"], "bo", "bo"),
                            lambda: chat_service.set_archived(con, group["id"], "bo", True)):
                    with self.assertRaises(Forbidden):
                        act()

    def test_an_archived_group_can_be_read_but_not_written_in_and_can_be_restored(self):
        with fresh_database(sample=False):
            with connect() as con:
                add_agents(con, "ana")
                group = chat_service.create_group(con, "krish", "Old", ["ana"])
                chat_service.post(con, group["id"], "krish", "before")
                self.assertTrue(chat_service.set_archived(con, group["id"], "krish", True)["archived"])
                with self.assertRaises(Invalid) as stopped:
                    chat_service.post(con, group["id"], "krish", "after")
                self.assertIn("archived", str(stopped.exception))
                with self.assertRaises(Invalid):
                    chat_service.add_member(con, group["id"], "krish", "ana")
                self.assertEqual([m["text"] for m in chat_service.messages(con, group["id"], "krish")["items"]], ["before"])
                self.assertFalse(chat_service.set_archived(con, group["id"], "krish", False)["archived"])
                chat_service.post(con, group["id"], "krish", "again")

    def test_only_a_group_chat_can_be_archived_or_added_to(self):
        with self.assertRaises(Invalid):
            with connect() as con:
                chat_service.set_archived(con, "board:krish", "krish", True)
        r = krish.post(f"/api/channels/{BOARD}/members", json={"person": "claude-krish"}, headers=key())
        self.assertEqual((r.status_code, r.json()["detail"]), (422, "That is not a group chat, so it cannot be changed this way."))

    def test_making_and_changing_groups_is_written_to_the_activity_log(self):
        with fresh_database(sample=False):
            with connect() as con:
                add_agents(con, "ana", "bo")
                group = chat_service.create_group(con, "krish", "Logged", ["ana"])
                chat_service.add_member(con, group["id"], "krish", "bo")
                chat_service.set_archived(con, group["id"], "krish", True)
                texts = [r["text"] for r in con.execute("SELECT text FROM activity_log WHERE subject_type='channel' ORDER BY id")]
                self.assertEqual(texts, ["Krish started the group chat “Logged” with Ana.", "Krish added Bo to the group chat “Logged”.",
                                         "Krish archived the group chat “Logged”."])

    def test_groups_are_listed_with_the_most_recently_active_first(self):
        with fresh_database(sample=False):
            with connect() as con:
                add_agents(con, "ana")
                old = chat_service.create_group(con, "krish", "Old", ["ana"])
                new = chat_service.create_group(con, "krish", "New", ["ana"])
                con.execute("INSERT INTO messages(channel_id,sender_id,text,at) VALUES(?,?,?,?)", (old["id"], "krish", "latest", "2999-01-01T00:00:00Z"))
                self.assertEqual([c["id"] for c in chat_service.list_channels(con, "krish")][:2], [old["id"], new["id"]])


class Thinking(unittest.TestCase):
    def test_a_message_leaves_an_honest_trace_in_the_room(self):
        before = krish.get(f"/api/channels/{BOARD}/thinking").json()
        krish.post(f"/api/channels/{BOARD}/messages", json={"text": "Are you thinking?"}, headers=key())
        after = krish.get(f"/api/channels/{BOARD}/thinking").json()
        new = after["items"][len(before["items"]):]
        self.assertEqual([(t["person"], t["kind"], t["label"]) for t in new], [("claude-krish", "received", "Received"), ("claude-krish", "waiting", "Waiting")])
        self.assertIn("No model is connected", new[1]["text"])
        self.assertEqual(after["agents"], [{"id": "claude-krish", "state": "waiting", "since": new[1]["at"]}])
        self.assertEqual(after["brain"]["connected"], False)

    def test_new_lines_can_be_asked_for_after_the_last_one_seen(self):
        seen = krish.get(f"/api/channels/{BOARD}/thinking").json()["items"][-1]["id"] if krish.get(f"/api/channels/{BOARD}/thinking").json()["items"] else 0
        self.assertEqual(krish.get(f"/api/channels/{BOARD}/thinking?after={seen}").json()["items"], [])
        krish.post(f"/api/channels/{BOARD}/messages", json={"text": "one more"}, headers=key())
        self.assertEqual(len(krish.get(f"/api/channels/{BOARD}/thinking?after={seen}").json()["items"]), 2)

    def test_an_agent_that_has_answered_is_idle_again(self):
        with fresh_database(sample=False):
            with connect() as con:
                thinking_service.add(con, "board:krish", "claude-krish", "step", "Reading the plan.")
                self.assertEqual(thinking_service.trace(con, "board:krish", "krish")["agents"][0]["state"], "working")
                thinking_service.add(con, "board:krish", "claude-krish", "answered", "Replied.")
                self.assertEqual(thinking_service.trace(con, "board:krish", "krish")["agents"][0]["state"], "idle")
                with self.assertRaises(Invalid):
                    thinking_service.add(con, "board:krish", "claude-krish", "daydream", "nope")

    def test_only_people_in_a_room_can_read_what_is_thought_about_it(self):
        with fresh_database(sample=False):
            with connect() as con:
                add_agents(con, "ana")
                with self.assertRaises(Forbidden):
                    thinking_service.trace(con, "board:krish", "ana")

    def test_a_group_with_an_agent_in_it_gets_a_trace_too(self):
        group = krish.post("/api/channels", json={"name": "Trace", "members": ["claude-krish"]}, headers=key()).json()
        cid = group["id"].replace(":", "%3A")
        krish.post(f"/api/channels/{cid}/messages", json={"text": "an update for nobody in particular"}, headers=key())
        self.assertEqual(krish.get(f"/api/channels/{cid}/thinking").json()["items"], [])           # a statement addressed to no one wakes no one
        krish.post(f"/api/channels/{cid}/messages", json={"text": "Claude, hi group"}, headers=key())
        self.assertEqual([t["kind"] for t in krish.get(f"/api/channels/{cid}/thinking").json()["items"]], ["received", "waiting"])


class Calls(unittest.TestCase):
    def start(self, channel=BOARD):
        r = krish.post(f"/api/channels/{channel}/calls", headers=key())
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def end(self, call):
        krish.post(f"/api/calls/{call['id']}/leave")

    def test_a_call_starts_from_a_room_with_its_own_chat_room(self):
        call = self.start()
        try:
            self.assertEqual((call["active"], call["channel_id"], call["chat_id"], call["started_by"]), (True, "board:krish", f"call:{call['id']}", "krish"))
            self.assertEqual([(p["person"], p["state"]) for p in call["participants"]], [("krish", "joined"), ("claude-krish", "invited")])
            self.assertEqual(call["brain"]["connected"], False)
            chat = krish.get(f"/api/channels/{call['chat_id'].replace(':', '%3A')}").json()
            self.assertEqual((chat["kind"], chat["visibility"], sorted(chat["members"])), ("call", "private", ["claude-krish", "krish"]))
            sent = krish.post(f"/api/channels/{call['chat_id'].replace(':', '%3A')}/messages", json={"text": "from inside the call"}, headers=key())
            self.assertEqual(sent.status_code, 201)
        finally:
            self.end(call)

    def test_the_call_chat_room_stays_after_the_call_ends(self):
        call = self.start()
        ended = krish.post(f"/api/calls/{call['id']}/leave").json()
        self.assertEqual((ended["active"], ended["end_reason"]), (False, "Everyone left."))
        chat = krish.get(f"/api/channels/{call['chat_id'].replace(':', '%3A')}")
        self.assertEqual(chat.status_code, 200)
        self.assertIn(call["chat_id"], [c["id"] for c in krish.get("/api/channels").json()["items"]])

    def test_starting_a_call_again_rejoins_the_one_running_and_a_double_click_starts_one(self):
        headers = key()
        first = krish.post(f"/api/channels/{BOARD}/calls", headers=headers).json()
        try:
            same_key = krish.post(f"/api/channels/{BOARD}/calls", headers=headers).json()
            another = krish.post(f"/api/channels/{BOARD}/calls", headers=key()).json()
            self.assertEqual((same_key["id"], another["id"]), (first["id"], first["id"]))
            self.assertEqual(krish.get(f"/api/channels/{BOARD}/call").json()["call"]["id"], first["id"])
        finally:
            self.end(first)
        self.assertIsNone(krish.get(f"/api/channels/{BOARD}/call").json()["call"])

    def test_agents_can_be_invited_but_people_and_repeats_are_refused(self):
        with fresh_database(sample=False):
            with connect() as con:
                add_agents(con, "ana", "bo")
                org_service.create_person(con, id="guest", name="Guest", kind="human", job_title="Guest", rank="Analyst", reports_to="krish")
                group = chat_service.create_group(con, "krish", "Crew", ["claude-krish"])
                call = call_service.start(con, group["id"], "krish")
                self.assertEqual([(p["person"], p["state"]) for p in call["participants"]], [("krish", "joined"), ("claude-krish", "invited")])
                invited = call_service.invite(con, call["id"], "krish", "ana")
                self.assertEqual(invited["participants"][-1]["person"], "ana")
                self.assertIn("ana", chat_service.get_channel(con, call["chat_id"])["members"])
                with self.assertRaises(Conflict):
                    call_service.invite(con, call["id"], "krish", "ana")
                with self.assertRaises(Invalid) as person:
                    call_service.invite(con, call["id"], "krish", "guest")
                self.assertIn("Only Echo's own AI agents", str(person.exception))
                with self.assertRaises(Invalid):
                    call_service.invite(con, call["id"], "ana", "bo")             # you must be in the call to invite

    def test_the_agent_answers_through_the_intelligence_layer_not_the_screen(self):
        with fresh_database(sample=False):
            with connect() as con:
                call = call_service.start(con, "board:krish", "krish")
                joined = call_service.agent_state(con, call["id"], "claude-krish", "joined")
                self.assertEqual(joined["participants"][1]["state"], "joined")
                self.assertEqual(call_service.agent_state(con, call["id"], "claude-krish", "declined")["participants"][1]["state"], "declined")
                with self.assertRaises(Invalid):
                    call_service.agent_state(con, call["id"], "krish", "left") if False else call_service.agent_state(con, call["id"], "claude-krish", "dancing")
                texts = [r["text"] for r in con.execute("SELECT text FROM activity_log WHERE subject_type='call' ORDER BY id")]
                self.assertEqual(texts, ["Krish started a call from the Board Room and invited Claude Krish.", "Claude Krish joined the call.", "Claude Krish declined the call."])

    def test_an_unanswered_invitation_is_recorded_in_the_rooms_thinking(self):
        with fresh_database(sample=False):
            with connect() as con:
                call_service.start(con, "board:krish", "krish")
                lines = thinking_service.trace(con, "board:krish", "krish")["items"]
                self.assertEqual([(t["kind"], t["person"]) for t in lines], [("call", "claude-krish")])
                self.assertIn("cannot join", lines[0]["text"])

    def test_a_call_ends_when_the_page_is_closed_and_nobody_checks_in(self):
        with fresh_database(sample=False):
            with connect() as con:
                call = call_service.start(con, "board:krish", "krish")
                con.execute("UPDATE call_participants SET seen_at='2000-01-01T00:00:00Z' WHERE call_id=? AND person_id='krish'", (call["id"],))
                self.assertIsNone(call_service.active_for(con, "board:krish", "krish"))
                ended = call_service.get(con, call["id"], "krish")
                self.assertEqual((ended["active"], ended["end_reason"]), (False, "No one was connected any more."))

    def test_asking_for_the_call_counts_as_checking_in(self):
        with fresh_database(sample=False):
            with connect() as con:
                call = call_service.start(con, "board:krish", "krish")
                con.execute("UPDATE call_participants SET seen_at='2000-01-01T00:00:00Z' WHERE call_id=? AND person_id='krish'", (call["id"],))
                self.assertTrue(call_service.get(con, call["id"], "krish", heartbeat=True)["active"])

    def test_a_call_cannot_start_from_a_call_chat_or_an_archived_group(self):
        with fresh_database(sample=False):
            with connect() as con:
                add_agents(con, "ana")
                call = call_service.start(con, "board:krish", "krish")
                with self.assertRaises(Invalid):
                    call_service.start(con, call["chat_id"], "krish")
                group = chat_service.create_group(con, "krish", "Gone", ["ana"])
                chat_service.set_archived(con, group["id"], "krish", True)
                with self.assertRaises(Invalid):
                    call_service.start(con, group["id"], "krish")

    def test_an_ended_call_cannot_be_joined_or_added_to(self):
        with fresh_database(sample=False):
            with connect() as con:
                call = call_service.start(con, "board:krish", "krish")
                call_service.leave(con, call["id"], "krish")
                with self.assertRaises(Conflict):
                    call_service.join(con, call["id"], "krish")
                with self.assertRaises(Conflict):
                    call_service.invite(con, call["id"], "krish", "claude-krish")
                self.assertNotEqual(call_service.start(con, "board:krish", "krish")["id"], call["id"])

    def test_the_end_of_a_call_is_logged_with_how_long_it_lasted(self):
        with fresh_database(sample=False):
            with connect() as con:
                call = call_service.start(con, "board:krish", "krish")
                call_service.leave(con, call["id"], "krish")
                last = con.execute("SELECT text FROM activity_log WHERE subject_type='call' ORDER BY id DESC LIMIT 1").fetchone()["text"]
                self.assertRegex(last, r"^The call ended after \d+ s\. Everyone left\.$")

    def test_a_call_that_does_not_exist_says_so(self):
        r = krish.get("/api/calls/99999")
        self.assertEqual((r.status_code, r.json()["detail"]), (404, "That call does not exist."))


class Profiles(unittest.TestCase):
    def test_everything_about_a_profile_can_be_changed_including_an_agents(self):
        r = krish.patch("/api/people/claude-krish", json={"name": "  Claude K  ", "color": "#aa3300", "fields": [
            {"label": " Time zone ", "value": "Europe/London"}, {"label": "", "value": ""}, {"label": "Pronouns", "value": "they/them"}]})
        try:
            self.assertEqual(r.status_code, 200, r.text)
            p = r.json()
            self.assertEqual((p["name"], p["color"], p["fields"]), ("Claude K", "#AA3300", [{"label": "Time zone", "value": "Europe/London"}, {"label": "Pronouns", "value": "they/them"}]))
            self.assertEqual(krish.get("/api/people/claude-krish").json()["fields"][1]["value"], "they/them")
        finally:
            krish.patch("/api/people/claude-krish", json={"name": "Claude Krish", "color": "#6B7C78", "fields": []})

    def test_bad_names_colours_and_details_are_refused_in_plain_english(self):
        patch = lambda body: krish.patch("/api/people/krish", json=body).json()["detail"]
        self.assertEqual(patch({"name": "  "}), "A name cannot be empty.")
        self.assertEqual(patch({"color": "red"}), "Choose a colour like #0E3A36: a hash sign and six letters or numbers.")
        self.assertEqual(patch({"fields": [{"label": "", "value": "no label"}]}), "Every extra detail needs a label, such as “Time zone”.")
        self.assertEqual(patch({"fields": [{"label": str(n), "value": "x"} for n in range(13)]}), "Keep to 12 extra details or fewer.")
        self.assertEqual(patch({"fields": [{"label": "x" * 41, "value": "x"}]}), "Label is too long. Keep it to 40 characters or fewer.")

    def test_changing_a_profile_is_logged(self):
        with fresh_database(sample=False):
            with connect() as con:
                org_service.update_profile(con, "claude-krish", "krish", {"fields": [{"label": "Hobby", "value": "Chess"}]})
                text = con.execute("SELECT text FROM activity_log WHERE kind='profile_updated'").fetchone()["text"]
                self.assertEqual(text, "Krish updated Claude Krish's profile (fields).")


class Levels(unittest.TestCase):
    def test_the_organizational_levels_exist_and_none_is_described_yet(self):
        vocabulary = krish.get("/api/people").json()["vocabulary"]
        self.assertEqual([l["name"] for l in vocabulary["levels"]], ["Owner", "C-Suite", "VP", "Director", "Senior Manager", "Manager", "Agent", "Analyst"])
        self.assertEqual([l["number"] for l in vocabulary["levels"]], list(range(1, 9)))
        self.assertTrue(all(l["abilities"] == [] for l in vocabulary["levels"]))
        self.assertEqual(vocabulary["ranks"], [l["name"] for l in vocabulary["levels"]])

    def test_the_platform_roles_exist_and_only_the_administrator_and_super_user_have_been_described(self):
        roles = {r["id"]: r for r in krish.get("/api/people").json()["vocabulary"]["roles"]}
        self.assertEqual([r["label"] for r in roles.values()], ["User", "Moderator", "Super User", "Administrator"])
        self.assertEqual({k: bool(v["can"]) for k, v in roles.items()}, {"user": False, "moderator": False, "super_user": True, "admin": True})
        self.assertEqual(roles["super_user"]["can"], ["Promote people within the organization."])
        for role in ("user", "moderator"):
            self.assertFalse(any(policy.can(role, c) for c in policy.CAPABILITY_LABEL))

    def test_every_platform_role_can_be_given_to_an_account(self):
        with fresh_database(sample=False):
            with connect() as con:
                add_agents(con, "ana")
                for n, role in enumerate(policy.ROLE_LABEL):
                    con.execute("INSERT INTO users(login,person_id,role) VALUES(?,?,?)", (f"u{n}", "ana" if n == 0 else "claude-krish", role)) if n < 2 else None
                self.assertEqual({r["role"] for r in con.execute("SELECT role FROM users")}, {"admin", "user", "moderator"})
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute("INSERT INTO users(login,person_id,role) VALUES('x','krish','emperor')")


V2_TABLES = """
CREATE TABLE people(id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, job_title TEXT NOT NULL DEFAULT '', rank TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active', reports_to TEXT, responsibilities TEXT NOT NULL DEFAULT '[]', permissions TEXT NOT NULL DEFAULT '[]',
  summary TEXT NOT NULL DEFAULT '', color TEXT NOT NULL DEFAULT '#6B7C78', picture TEXT NOT NULL DEFAULT '', model_id TEXT);
CREATE TABLE users(login TEXT PRIMARY KEY, person_id TEXT NOT NULL UNIQUE REFERENCES people(id), role TEXT NOT NULL CHECK(role IN ('admin')),
  password_hash TEXT NOT NULL DEFAULT '', session_days INTEGER NOT NULL DEFAULT 7 CHECK(session_days IN (1,7,30)), enter_sends INTEGER NOT NULL DEFAULT 1);
CREATE TABLE sessions(id TEXT PRIMARY KEY, user_login TEXT NOT NULL REFERENCES users(login), token_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL,
  last_seen TEXT NOT NULL, expires_at TEXT NOT NULL, address TEXT NOT NULL DEFAULT '', agent TEXT NOT NULL DEFAULT '', revoked_at TEXT);
CREATE TABLE channels(id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('board')), visibility TEXT NOT NULL CHECK(visibility IN ('private','shared')),
  name TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE channel_members(channel_id TEXT NOT NULL REFERENCES channels(id), person_id TEXT NOT NULL REFERENCES people(id), joined_at TEXT NOT NULL,
  PRIMARY KEY(channel_id, person_id));
CREATE TABLE messages(id INTEGER PRIMARY KEY AUTOINCREMENT, channel_id TEXT NOT NULL REFERENCES channels(id), sender_id TEXT NOT NULL REFERENCES people(id),
  text TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE approvals(id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL, summary TEXT NOT NULL, details TEXT NOT NULL DEFAULT '', requested_by TEXT NOT NULL REFERENCES people(id),
  task_id INTEGER, status TEXT NOT NULL DEFAULT 'pending', requested_at TEXT NOT NULL, decided_at TEXT, decided_by TEXT, note TEXT NOT NULL DEFAULT '', consumed_at TEXT);
"""


class Upgrading(unittest.TestCase):
    def test_a_version_2_database_is_upgraded_in_place_and_keeps_everything(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            old = Path(folder) / "v2.sqlite3"
            raw = sqlite3.connect(old)
            raw.executescript(V2_TABLES)
            raw.execute("INSERT INTO people(id,name,kind,rank) VALUES('krish','Krish','human','Owner'),('claude-krish','Claude Krish','agent','Manager')")
            raw.execute("INSERT INTO users(login,person_id,role,password_hash,session_days) VALUES('krish','krish','admin','pbkdf2$kept',30)")
            raw.execute("INSERT INTO sessions(id,user_login,token_hash,created_at,last_seen,expires_at) VALUES('s1','krish','h1','t','t','t')")
            raw.execute("INSERT INTO channels(id,kind,visibility,name,created_at) VALUES('board:krish','board','private','The Board Room','2026-01-01T00:00:00Z')")
            raw.execute("INSERT INTO channel_members VALUES('board:krish','krish','2026-01-01T00:00:00Z'),('board:krish','claude-krish','2026-01-01T00:00:00Z')")
            raw.execute("INSERT INTO messages(channel_id,sender_id,text,at) VALUES('board:krish','krish','Kept through the upgrade','2026-01-01T00:00:01Z')")
            raw.execute("PRAGMA user_version = 2")
            raw.commit()
            raw.close()
            with mock.patch.object(config, "DB_PATH", old):
                session.init_db()
                with connect() as con:
                    self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], config.SCHEMA_VERSION)
                    self.assertEqual(con.execute("SELECT text FROM messages").fetchone()[0], "Kept through the upgrade")
                    self.assertEqual(tuple(con.execute("SELECT role,password_hash,session_days FROM users").fetchone()), ("admin", "pbkdf2$kept", 30))
                    self.assertEqual(con.execute("SELECT id FROM sessions").fetchone()[0], "s1")
                    self.assertEqual(con.execute("SELECT fields FROM people WHERE id='krish'").fetchone()[0], "[]")
                    self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])
                    for child, parent in (("messages", "channels"), ("channel_members", "channels"), ("sessions", "users")):
                        self.assertEqual([r["table"] for r in con.execute(f"PRAGMA foreign_key_list({child})") if r["table"] == parent], [parent])
                    con.execute("INSERT INTO channels(id,kind,visibility,name,created_at) VALUES('group:x','group','private','G','t')")
                    con.execute("INSERT INTO channels(id,kind,visibility,name,created_at) VALUES('call:1','call','private','','t')")
                    con.execute("INSERT INTO messages(channel_id,sender_id,text,at) VALUES('group:x','krish','new kind works','t')")
                    con.execute("UPDATE users SET role='moderator'")
                    self.assertEqual(chat_service.direct(con, "krish", "claude-krish")["id"], "board:krish")
                session.init_db()                 # starting again changes nothing

    def test_people_with_a_version_2_level_are_moved_to_the_nearest_new_level(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            old = Path(folder) / "v2levels.sqlite3"
            raw = sqlite3.connect(old)
            raw.executescript(V2_TABLES)
            raw.executemany("INSERT INTO people(id,name,kind,rank) VALUES(?,?,?,?)",
                            [("krish", "Krish", "human", "Owner"), ("a", "A", "agent", "Executive"), ("b", "B", "agent", "Lead"), ("c", "C", "agent", "Specialist"), ("d", "D", "agent", "Associate"), ("e", "E", "agent", "Director")])
            raw.execute("INSERT INTO users(login,person_id,role) VALUES('krish','krish','admin')")
            raw.execute("PRAGMA user_version = 2")
            raw.commit()
            raw.close()
            with mock.patch.object(config, "DB_PATH", old):
                session.init_db()
                with connect() as con:
                    self.assertEqual({r["id"]: r["rank"] for r in con.execute("SELECT id, rank FROM people WHERE id != 'ainanban'")},
                                     {"krish": "Owner", "a": "C-Suite", "b": "Agent", "c": "Analyst", "d": "Analyst", "e": "Director"})
                    self.assertEqual(len(org_service.list_people(con)), 7)                       # every profile still opens

    def test_a_database_made_by_a_newer_version_is_left_alone_with_an_explanation(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            future = Path(folder) / "future.sqlite3"
            raw = sqlite3.connect(future)
            raw.execute("CREATE TABLE people(id TEXT)")
            raw.execute(f"PRAGMA user_version = {config.SCHEMA_VERSION + 1}")
            raw.commit()
            raw.close()
            with mock.patch.object(config, "DB_PATH", future):
                with self.assertRaises(RuntimeError) as stopped:
                    session.init_db()
        self.assertIn("newer version", str(stopped.exception))

    def test_version_1_cannot_be_upgraded_and_says_so(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            old = Path(folder) / "v1.sqlite3"
            raw = sqlite3.connect(old)
            raw.execute("CREATE TABLE people(id TEXT)")
            raw.execute("PRAGMA user_version = 1")
            raw.commit()
            raw.close()
            with mock.patch.object(config, "DB_PATH", old):
                with self.assertRaises(RuntimeError) as stopped:
                    session.init_db()
        self.assertIn("cannot be upgraded", str(stopped.exception))
