"""Organization, the Board Room, tasks, approvals, memory, the two logs, duplicate prevention and the Home screen.

Run from the repository root:  python -m unittest discover -s tests/integration -v
"""
import base64
import sqlite3
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor

from helpers import connect, fresh_database, sign_in, start_app

from app import intelligence
from app.core.errors import Conflict, Forbidden, Invalid
from app.services import approval_service, chat_service, memory_service, org_service

# A real 1x1 PNG, so the picture check has something genuine to accept.
PNG = "data:image/png;base64," + base64.b64encode(
    bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63f8ffff3f0005fe02fea7d6054b0000000049454e44ae426082")).decode()
BOARD = "board%3Akrish"


def setUpModule():
    global starter, krish
    starter = start_app()
    krish = sign_in()


def tearDownModule():
    starter.__exit__(None, None, None)


def new_key() -> dict:
    return {"Idempotency-Key": uuid.uuid4().hex}


class Organization(unittest.TestCase):
    def test_krish_claude_krish_and_the_linked_ainanban_are_the_organization(self):
        people = krish.get("/api/people").json()
        by_id = {p["id"]: p for p in people["items"]}
        self.assertEqual(sorted(by_id), ["ainanban", "claude-krish", "krish"])
        self.assertEqual((by_id["claude-krish"]["reports_to"], by_id["krish"]["reports_to"], by_id["ainanban"]["reports_to"]), ("krish", None, None))
        self.assertEqual((by_id["krish"]["employee_type"], by_id["claude-krish"]["employee_type"], by_id["ainanban"]["employee_type"]), ("Human", "AI Agent", "External Agent"))
        self.assertEqual(by_id["ainanban"]["origin"], "external")
        self.assertEqual((people["me"], people["board"]), ("krish", "board:krish"))

    def test_each_profile_has_everything_the_organization_screen_shows(self):
        for p in krish.get("/api/people").json()["items"]:
            for field in ("name", "job_title", "rank", "employee_type", "responsibilities", "permissions", "status", "picture", "summary", "color", "fields"):
                self.assertIn(field, p)
            self.assertTrue(p["responsibilities"] and p["permissions"] and p["job_title"], p["id"])

    def test_the_chart_runs_top_down_with_krish_at_the_top(self):
        roots = krish.get("/api/org").json()["roots"]
        self.assertEqual(roots, [{"id": "krish", "reports": [{"id": "claude-krish", "reports": []}]}])

    def test_the_account_role_and_the_organizational_rank_are_separate(self):
        me = krish.get("/api/session").json()["user"]
        self.assertEqual((me["role_label"], krish.get("/api/people/krish").json()["rank"]), ("Administrator", "Owner"))
        before = me["can"]
        self.assertEqual(krish.patch("/api/people/krish", json={"rank": "Director"}).status_code, 200)
        try:
            self.assertEqual(krish.get("/api/session").json()["user"]["can"], before)      # a rank change never changes what the account may do
        finally:
            krish.patch("/api/people/krish", json={"rank": "Owner"})

    def test_a_profile_can_be_edited_and_the_change_is_logged(self):
        r = krish.patch("/api/people/claude-krish", json={"job_title": "Lead Project Manager", "status": "away", "responsibilities": ["  Keeps the plan  ", "", "Reports weekly"]})
        self.assertEqual(r.status_code, 200)
        p = r.json()
        self.assertEqual((p["job_title"], p["status"], p["status_label"], p["responsibilities"]), ("Lead Project Manager", "away", "Away", ["Keeps the plan", "Reports weekly"]))
        self.assertTrue(any("updated Claude Krish's profile" in e["text"] for e in krish.get("/api/activity?limit=5").json()["items"]))
        krish.patch("/api/people/claude-krish", json={"job_title": "Project Manager", "status": "offline"})

    def test_bad_profile_changes_are_refused_in_plain_english(self):
        self.assertIn("Rank must be one of", krish.patch("/api/people/claude-krish", json={"rank": "Emperor"}).json()["detail"])
        self.assertEqual(krish.patch("/api/people/claude-krish", json={"status": "asleep"}).json()["detail"], "Status must be Active, Away or Offline.")
        self.assertEqual(krish.patch("/api/people/claude-krish", json={"reports_to": "claude-krish"}).json()["detail"], "Nobody can report to themselves.")
        self.assertIn("loop", krish.patch("/api/people/krish", json={"reports_to": "claude-krish"}).json()["detail"])
        self.assertEqual(krish.patch("/api/people/nobody", json={"rank": "Director"}).status_code, 404)

    def test_profile_pictures_are_checked_for_what_they_really_are(self):
        ok = krish.put("/api/people/claude-krish/picture", json={"picture": PNG})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["picture"], PNG)
        for bad in ("data:text/html;base64,PGI+", "https://example.com/a.png", "data:image/png;base64," + base64.b64encode(b"not a png").decode(),
                    "data:image/png;base64," + "A" * 200_000):
            r = krish.put("/api/people/claude-krish/picture", json={"picture": bad})
            self.assertIn(r.status_code, (422,), bad[:30])
        self.assertEqual(krish.delete("/api/people/claude-krish/picture").json()["picture"], "")

    def test_the_chart_grows_when_someone_is_added_without_touching_any_screen(self):
        with fresh_database(sample=False):
            with connect() as con:
                org_service.create_person(con, id="analyst", name="An Analyst", kind="agent", job_title="Analyst", rank="Analyst", reports_to="claude-krish")
                tree = org_service.org_tree(con)
                self.assertEqual(tree, [{"id": "krish", "reports": [{"id": "claude-krish", "reports": [{"id": "analyst", "reports": []}]}]}])
                with self.assertRaises(Invalid):
                    org_service.create_person(con, id="x", name="X", kind="agent", job_title="X", rank="Emperor", reports_to="krish")


class BoardRoom(unittest.TestCase):
    def test_the_board_room_is_private_and_persistent(self):
        ch = krish.get(f"/api/channels/{BOARD}").json()
        self.assertEqual((ch["visibility"], sorted(ch["members"])), ("private", ["claude-krish", "krish"]))
        sent = krish.post(f"/api/channels/{BOARD}/messages", json={"text": "  Remember this  "}, headers=new_key())
        self.assertEqual((sent.status_code, sent.json()["text"], sent.json()["from"]), (201, "Remember this", "krish"))
        again = sign_in().get(f"/api/channels/{BOARD}/messages").json()["items"]       # a different browser sees the same history
        self.assertEqual(again[-1]["text"], "Remember this")

    def test_a_message_says_plainly_that_nothing_answers_yet(self):
        sent = krish.post(f"/api/channels/{BOARD}/messages", json={"text": "Anyone there?"}, headers=new_key()).json()
        self.assertEqual(sent["delivery"]["connected"], False)
        self.assertIn("not connected", sent["delivery"]["note"])

    def test_earlier_messages_load_a_page_at_a_time(self):
        for n in range(5):
            krish.post(f"/api/channels/{BOARD}/messages", json={"text": f"paging {n}"}, headers=new_key())
        newest = krish.get(f"/api/channels/{BOARD}/messages?limit=2").json()
        self.assertEqual(([m["text"] for m in newest["items"]], newest["has_more"]), (["paging 3", "paging 4"], True))
        earlier = krish.get(f"/api/channels/{BOARD}/messages?limit=2&before={newest['items'][0]['id']}").json()
        self.assertEqual([m["text"] for m in earlier["items"]], ["paging 1", "paging 2"])
        fresh = krish.get(f"/api/channels/{BOARD}/messages?after={newest['items'][-1]['id']}").json()
        self.assertEqual(fresh["items"], [])

    def test_a_blank_message_is_refused_with_a_plain_reason(self):
        r = krish.post(f"/api/channels/{BOARD}/messages", json={"text": "   "})
        self.assertEqual((r.status_code, r.json()["detail"]), (422, "Text cannot be empty. Type something first."))

    def test_private_and_shared_conversations_are_kept_apart(self):
        with fresh_database(sample=True):
            with connect() as con:
                org_service.create_person(con, id="guest", name="A Guest", kind="human", job_title="Guest", rank="Agent", reports_to="krish")
                con.execute("INSERT INTO channels(id,kind,visibility,name,created_at) VALUES('board:team','board','shared','Team','2026-01-01T00:00:00Z')")
                con.execute("INSERT INTO channel_members(channel_id,person_id,joined_at) VALUES('board:team','krish','2026-01-01T00:00:00Z')")
                with self.assertRaises(Forbidden):
                    chat_service.get_channel(con, "board:krish", "guest")                     # private: members only
                with self.assertRaises(Forbidden):
                    chat_service.messages(con, "board:krish", "guest")
                self.assertEqual(chat_service.get_channel(con, "board:team", "guest")["visibility"], "shared")     # shared: anyone signed in
                self.assertEqual([c["id"] for c in chat_service.list_channels(con, "guest")], ["board:team"])
                with self.assertRaises(Invalid):
                    chat_service.post(con, "board:team", "guest", "I am not a member")          # reading is open, writing is for members

    def test_a_connected_intelligence_layer_is_told_about_each_message(self):
        class Spy:
            def __init__(self):
                self.seen = []

            def status(self):
                return {"connected": True, "note": "Spy"}

            def on_message(self, con, conversation_id, message):
                self.seen.append((conversation_id, message["text"]))

        spy, before = Spy(), intelligence.get_backend()
        intelligence.set_backend(spy)
        try:
            reply = krish.post(f"/api/channels/{BOARD}/messages", json={"text": "Hello layer"}, headers=new_key()).json()
        finally:
            intelligence.set_backend(before)
        self.assertEqual((spy.seen, reply["delivery"]["connected"]), ([("board:krish", "Hello layer")], True))


class Tasks(unittest.TestCase):
    def new(self, **fields):
        r = krish.post("/api/tasks", json={"title": "A task", **fields}, headers=new_key())
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def move(self, task, **fields):
        return krish.patch(f"/api/tasks/{task['id']}", json=fields)

    def test_a_new_task_has_a_unique_id_and_starts_as_requested(self):
        a, b = self.new(), self.new()
        self.assertRegex(a["key"], r"^TSK-\d{4}$")
        self.assertNotEqual(a["key"], b["key"])
        self.assertEqual((a["status"], a["created_by"]), ("requested", "krish"))

    def test_work_moves_through_review_before_it_is_completed(self):
        t = self.new(owner_id="claude-krish")
        self.assertEqual(self.move(t, status="active").json()["status"], "active")
        skip = self.move(t, status="completed")
        self.assertEqual((skip.status_code, skip.json()["detail"]), (422, "A task has to be reviewed before it is completed. Move it to In Review first."))
        review = self.move(t, status="in_review").json()
        self.assertEqual(review["reviewer_id"], "krish")              # the owner's manager reviews unless someone else is chosen
        done = self.move(t, status="completed").json()
        self.assertEqual(done["status"], "completed")
        self.assertTrue(any(d["subject_id"] == str(t["id"]) and d["decision"] == "completed" for d in krish.get("/api/decisions").json()["items"]))

    def test_review_needs_a_reviewer_who_is_not_the_owner(self):
        t = self.new(owner_id="krish")
        self.assertEqual(self.move(t, status="in_review").json()["detail"], "Choose who reviews it first.")
        self.assertEqual(self.move(t, reviewer_id="krish").json()["detail"], "The reviewer cannot be the owner. Someone else checks the work.")
        self.assertEqual(krish.post("/api/tasks", json={"title": "x", "owner_id": "krish", "reviewer_id": "krish"}, headers=new_key()).status_code, 422)

    def test_blocked_needs_a_reason_and_the_reason_clears_when_unblocked(self):
        t = self.new(owner_id="claude-krish")
        self.assertEqual(self.move(t, status="blocked").json()["detail"], "Say what is blocking it.")
        blocked = self.move(t, status="blocked", blocker="Waiting for a decision").json()
        self.assertEqual((blocked["status"], blocked["blocker"]), ("blocked", "Waiting for a decision"))
        self.assertEqual(self.move(t, status="active").json()["blocker"], "")

    def test_sub_tasks_and_a_history_built_from_the_activity_log(self):
        parent = self.new(title="Parent")
        child = self.new(title="Child", parent_id=parent["id"])
        full = krish.get(f"/api/tasks/{parent['id']}").json()
        self.assertEqual([c["id"] for c in full["children"]], [child["id"]])
        self.assertEqual(krish.get(f"/api/tasks/{child['id']}").json()["parent"]["id"], parent["id"])
        self.move(child, status="active", priority="high")
        krish.post(f"/api/tasks/{child['id']}/comments", json={"text": "Started"}, headers=new_key())
        kinds = [e["kind"] for e in krish.get(f"/api/tasks/{child['id']}").json()["events"]]
        self.assertEqual(kinds, ["task_created", "task_status", "task_edit", "task_comment"])
        self.assertEqual(krish.post("/api/tasks", json={"title": "Orphan", "parent_id": 99999}, headers=new_key()).status_code, 404)
        self.assertEqual(krish.post("/api/tasks", json={"title": "x", "owner_id": "nobody"}, headers=new_key()).status_code, 404)

    def test_the_same_request_id_creates_one_task_even_when_sent_twice_at_once(self):
        key = uuid.uuid4().hex

        def send(_):
            return krish.post("/api/tasks", json={"title": "Only once"}, headers={"Idempotency-Key": key})

        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(send, range(4)))
        self.assertTrue(all(r.status_code == 201 for r in replies), [r.text for r in replies])
        self.assertEqual({r.json()["id"] for r in replies}, {replies[0].json()["id"]})
        self.assertEqual(sum(t["title"] == "Only once" for t in krish.get("/api/tasks").json()["items"]), 1)
        twice = krish.post("/api/tasks", json={"title": "Only once"}, headers=new_key())      # a new request ID is a new request
        self.assertNotEqual(twice.json()["id"], replies[0].json()["id"])

    def test_a_request_id_cannot_be_reused_for_something_else(self):
        key = uuid.uuid4().hex
        self.assertEqual(krish.post("/api/tasks", json={"title": "First"}, headers={"Idempotency-Key": key}).status_code, 201)
        clash = krish.post(f"/api/channels/{BOARD}/messages", json={"text": "Second"}, headers={"Idempotency-Key": key})
        self.assertEqual((clash.status_code, clash.json()["detail"]), (409, "That request ID was already used for something else. Start again to get a new one."))
        self.assertIn("not valid", krish.post("/api/tasks", json={"title": "x"}, headers={"Idempotency-Key": "no"}).json()["detail"])


class Approvals(unittest.TestCase):
    def ask(self, **fields):
        with connect() as con:
            return approval_service.request(con, fields.get("action", "spend_money"), "Buy a licence", "Fifty dollars for a year.", "claude-krish")

    def decide(self, approval, decision="approve", **kwargs):
        return krish.post(f"/api/approvals/{approval['id']}/decision", json={"decision": decision, "note": "Fine"}, **kwargs)

    def test_a_sensitive_request_waits_for_krish(self):
        a = self.ask()
        self.assertRegex(a["key"], r"^APR-\d{4}$")
        self.assertEqual((a["status"], a["action_label"]), ("pending", "Spend money"))
        self.assertIn(a["id"], [x["id"] for x in krish.get("/api/home").json()["attention"]["approvals"]])

    def test_only_listed_actions_count_as_sensitive(self):
        with connect() as con:
            with self.assertRaises(Invalid) as stopped:
                approval_service.request(con, "make_coffee", "x", "", "claude-krish")
        self.assertIn("not a sensitive action", str(stopped.exception))

    def test_approving_is_written_to_both_logs_and_can_only_happen_once(self):
        a = self.ask()
        ok = self.decide(a)
        self.assertEqual((ok.status_code, ok.json()["status"], ok.json()["decided_by"]), (200, "approved", "krish"))
        again = self.decide(a, "decline")
        self.assertEqual((again.status_code, again.json()["detail"]), (409, "This request was already decided. Nothing was changed."))
        self.assertEqual(krish.get("/api/approvals?status=approved").json()["items"][0]["status"], "approved")
        self.assertTrue(any(d["subject_id"] == str(a["id"]) and d["decision"] == "approved" and d["note"] == "Fine" for d in krish.get("/api/decisions").json()["items"]))
        self.assertTrue(any(e["subject_id"] == str(a["id"]) and e["kind"] == "approval_decided" for e in krish.get("/api/activity?limit=50").json()["items"]))

    def test_declining_works_and_the_same_request_id_replays_instead_of_repeating(self):
        a = self.ask()
        headers = new_key()
        first, second = self.decide(a, "decline", headers=headers), self.decide(a, "decline", headers=headers)
        self.assertEqual((first.status_code, second.status_code, second.json()["status"]), (200, 200, "declined"))
        self.assertEqual(first.json(), second.json())

    def test_an_approved_action_can_be_carried_out_once_and_only_once(self):
        a = self.ask()
        with connect() as con:
            with self.assertRaises(Invalid):
                approval_service.consume(con, a["id"], "spend_money")              # not approved yet
        self.decide(a)
        with connect() as con:
            with self.assertRaises(Invalid):
                approval_service.consume(con, a["id"], "delete_data")              # approved for something else
            self.assertIsNotNone(approval_service.consume(con, a["id"], "spend_money")["consumed_at"])
            with self.assertRaises(Conflict) as stopped:
                approval_service.consume(con, a["id"], "spend_money")
        self.assertIn("already used", str(stopped.exception))

    def test_a_declined_request_can_never_be_carried_out(self):
        a = self.ask()
        self.decide(a, "decline")
        with connect() as con:
            with self.assertRaises(Invalid):
                approval_service.consume(con, a["id"], "spend_money")


class Memory(unittest.TestCase):
    def test_memory_can_be_added_and_forgotten_and_both_are_logged(self):
        added = krish.post("/api/memory", json={"text": "Prefers mornings", "kind": "preference"})
        self.assertEqual((added.status_code, added.json()["scope"]), (201, "private"))
        mid = added.json()["id"]
        self.assertIn(mid, [m["id"] for m in krish.get("/api/memory").json()["items"]])
        self.assertEqual(krish.delete(f"/api/memory/{mid}").status_code, 200)
        self.assertNotIn(mid, [m["id"] for m in krish.get("/api/memory").json()["items"]])
        self.assertEqual(krish.delete(f"/api/memory/{mid}").status_code, 404)
        kinds = [e["kind"] for e in krish.get("/api/activity?limit=10").json()["items"]]
        self.assertTrue({"memory_added", "memory_forgotten"} <= set(kinds))

    def test_private_memory_is_only_for_its_owner_and_their_manager_while_shared_memory_is_open(self):
        with fresh_database(sample=True):
            with connect() as con:
                org_service.create_person(con, id="guest", name="A Guest", kind="human", job_title="Guest", rank="Agent", reports_to="krish")
                memory_service.add(con, "claude-krish", "shared", "fact", "The office is in Ohio.", "krish")
                seen_by = lambda who: {m["scope"] for m in memory_service.list_memory(con, "claude-krish", who)}
                self.assertEqual(seen_by("krish"), {"private", "shared"})
                self.assertEqual(seen_by("claude-krish"), {"private", "shared"})
                self.assertEqual(seen_by("guest"), {"shared"})
                private = next(m for m in memory_service.list_memory(con, "claude-krish", "krish") if m["scope"] == "private")
                with self.assertRaises(Forbidden):
                    memory_service.forget(con, private["id"], "guest")


class Logs(unittest.TestCase):
    def test_the_activity_and_decision_logs_can_only_be_added_to(self):
        with connect() as con:
            for table in ("activity_log", "decision_log"):
                with self.assertRaises(sqlite3.IntegrityError) as stopped:
                    con.execute(f"UPDATE {table} SET at='2000-01-01T00:00:00Z'")
                self.assertIn("can only be added to", str(stopped.exception))
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute(f"DELETE FROM {table}")

    def test_the_log_comes_back_newest_first(self):
        items = krish.get("/api/activity?limit=30").json()["items"]
        self.assertEqual([i["id"] for i in items], sorted((i["id"] for i in items), reverse=True))
        older = krish.get(f"/api/activity?limit=3&before={items[2]['id']}").json()["items"]
        self.assertEqual(older[0]["id"], items[3]["id"])


class Home(unittest.TestCase):
    def test_home_shows_how_work_stands_and_what_needs_krish(self):
        h = krish.get("/api/home").json()
        self.assertEqual(set(h["counts"]), {"requested", "active", "blocked", "in_review", "completed", "cancelled"})
        self.assertEqual(set(h["attention"]), {"approvals", "blocked", "in_review"})
        self.assertLessEqual(len(h["activity"]), 12)
        self.assertEqual((h["manager"]["connected"], h["sample"]), (False, True))

    def test_a_blocked_task_appears_on_home_until_it_is_unblocked(self):
        t = krish.post("/api/tasks", json={"title": "Stuck thing", "owner_id": "claude-krish"}, headers=new_key()).json()
        krish.patch(f"/api/tasks/{t['id']}", json={"status": "blocked", "blocker": "Needs a login"})
        self.assertIn(t["id"], [x["id"] for x in krish.get("/api/home").json()["attention"]["blocked"]])
        krish.patch(f"/api/tasks/{t['id']}", json={"status": "active"})
        self.assertNotIn(t["id"], [x["id"] for x in krish.get("/api/home").json()["attention"]["blocked"]])

    def test_an_empty_start_has_no_tasks_messages_or_approvals_but_still_works(self):
        with fresh_database(sample=False):
            from app.services import home_service
            with connect() as con:
                h = home_service.overview(con)
                self.assertEqual(sum(h["counts"].values()), 0)
                self.assertEqual((h["attention"]["approvals"], h["sample"]), ([], False))
                self.assertEqual(chat_service.messages(con, "board:krish", "krish"), {"items": [], "has_more": False})


class Models(unittest.TestCase):
    def test_the_brain_can_be_changed_and_the_change_is_logged(self):
        self.assertEqual(krish.put("/api/agents/models", json={"assignments": {"claude-krish": "claude-sonnet-5-5"}}).status_code, 200)
        try:
            self.assertEqual(krish.get("/api/people/claude-krish").json()["model_id"], "claude-sonnet-5-5")
            self.assertTrue(any("now runs on claude-sonnet-5-5" in e["text"] for e in krish.get("/api/activity?limit=5").json()["items"]))
        finally:
            krish.put("/api/agents/models", json={"assignments": {"claude-krish": "claude-opus-5-5"}})

    def test_a_change_is_all_or_nothing_and_only_agents_have_models(self):
        bad = krish.put("/api/agents/models", json={"assignments": {"claude-krish": "no-such-model"}})
        self.assertEqual((bad.status_code, bad.json()["detail"]), (422, "no-such-model is not in the model list. Add it first."))
        self.assertEqual(krish.get("/api/people/claude-krish").json()["model_id"], "claude-opus-5-5")
        self.assertIn("not an AI agent", krish.put("/api/agents/models", json={"assignments": {"krish": "claude-opus-5-5"}}).json()["detail"])

    def test_models_can_be_added_and_removed_unless_in_use(self):
        self.assertEqual(krish.post("/api/models", json={"id": "gemma3:27b", "label": "Gemma 3 27B"}).status_code, 201)
        self.assertEqual(krish.post("/api/models", json={"id": "gemma3:27b"}).status_code, 409)
        self.assertEqual(krish.post("/api/models", json={"id": "has space"}).status_code, 422)
        self.assertEqual(krish.delete("/api/models/claude-opus-5-5").status_code, 409)          # in use
        self.assertEqual(krish.delete("/api/models/gemma3:27b").status_code, 200)


class Basics(unittest.TestCase):
    def test_the_update_log_has_a_semantic_version(self):
        c = krish.get("/api/changelog").json()
        self.assertRegex(c["version"], r"^\d+\.\d+\.\d+$")
        self.assertTrue(c["entries"][0]["items"])

    def test_the_front_end_scripts_are_served_as_javascript(self):
        page = krish.get("/")
        self.assertIn("Echo Employment Agency", page.text)
        self.assertIn("javascript", krish.get("/js/main.js").headers["content-type"])
        self.assertIn("css", krish.get("/css/app.css").headers["content-type"])

    def test_errors_are_plain_english_not_codes(self):
        for r in (krish.get("/api/tasks/999"), krish.get("/api/channels/nothing"), krish.post("/api/tasks", json={}), krish.get("/api/people/nobody")):
            detail = r.json()["detail"]
            self.assertTrue(detail[0].isupper() and detail.rstrip().endswith((".", "?")), detail)


if __name__ == "__main__":
    unittest.main()
