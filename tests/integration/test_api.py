"""The rules behind the screens, tested through the HTTP API on a throwaway database.

Run from the repository root:  .venv/bin/python -m unittest discover -s tests/integration -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

_tmp = tempfile.TemporaryDirectory()
os.environ["ECHO_DB"] = str(Path(_tmp.name) / "test.sqlite3")     # must be set before the app is imported
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from fastapi.testclient import TestClient   # noqa: E402

from app.main import app   # noqa: E402


def setUpModule():
    global client
    client = TestClient(app)
    client.__enter__()          # runs the app's start-up, which creates and fills the database


def tearDownModule():
    client.__exit__(None, None, None)
    _tmp.cleanup()


def dm(a, b):
    return "dm%3A" + "%2B".join(sorted([a, b]))


class Team(unittest.TestCase):
    def test_krish_the_manager_and_four_role_subagents(self):
        people = client.get("/api/people").json()
        ids = [p["id"] for p in people["items"]]
        self.assertEqual(people["me"], "krish")
        self.assertEqual(people["manager"], "claude-krish")
        self.assertEqual(sorted(ids), ["claude-krish", "developer", "documenter", "implementer", "krish", "qa"])
        self.assertEqual(sum(p["role"] == "subagent" for p in people["items"]), 4)


class Conversations(unittest.TestCase):
    def test_message_is_saved_and_trimmed(self):
        m = client.post("/api/channels/board/messages", json={"text": "  hello  "})
        self.assertEqual(m.status_code, 201)
        self.assertEqual(m.json()["text"], "hello")
        newer = client.get(f"/api/channels/board/messages?after={m.json()['id'] - 1}").json()["items"]
        self.assertEqual([x["id"] for x in newer], [m.json()["id"]])

    def test_blank_message_is_refused_with_a_readable_reason(self):
        r = client.post("/api/channels/board/messages", json={"text": "   "})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["detail"], "Text cannot be empty. Type something first.")

    def test_krish_cannot_write_in_a_chat_between_agents(self):
        r = client.post(f"/api/channels/{dm('developer', 'qa')}/messages", json={"text": "hi"})
        self.assertEqual(r.status_code, 422)

    def test_group_chat_lifecycle(self):
        g = client.post("/api/channels", json={"name": "Review", "members": ["qa", "documenter"]})
        self.assertEqual(g.status_code, 201)
        gid = g.json()["id"].replace(":", "%3A")
        self.assertEqual(sorted(g.json()["members"]), ["documenter", "krish", "qa"])
        added = client.post(f"/api/channels/{gid}/members", json={"add": ["developer"]}).json()
        self.assertEqual(len(added["members"]), 4)
        self.assertEqual(client.post(f"/api/channels/{gid}/members", json={"remove": ["krish"]}).status_code, 422)
        self.assertEqual(client.post(f"/api/channels/{gid}/archive").status_code, 200)
        self.assertEqual(client.post(f"/api/channels/{gid}/messages", json={"text": "x"}).status_code, 422)

    def test_group_needs_someone_and_known_people(self):
        self.assertEqual(client.post("/api/channels", json={"name": "Empty", "members": []}).status_code, 422)
        self.assertEqual(client.post("/api/channels", json={"name": "Ghost", "members": ["kali"]}).status_code, 404)

    def test_group_size_is_capped_at_ten(self):
        r = client.post("/api/channels", json={"name": "Crowd", "members": [f"p{i}" for i in range(10)]})
        self.assertIn(r.status_code, (404, 422))


class Tickets(unittest.TestCase):
    def new(self, **fields):
        r = client.post("/api/tickets", json={"title": "A ticket", **fields})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def test_reviewer_can_never_be_the_owner(self):
        r = client.post("/api/tickets", json={"title": "x", "owner_id": "qa", "reviewer_id": "qa"})
        self.assertEqual(r.status_code, 422)
        t = self.new(owner_id="developer", reviewer_id="qa")
        self.assertEqual(client.patch(f"/api/tickets/{t['id']}", json={"owner_id": "qa"}).status_code, 422)

    def test_owner_must_be_an_agent(self):
        self.assertEqual(client.post("/api/tickets", json={"title": "x", "owner_id": "krish"}).status_code, 422)

    def test_blocked_needs_a_reason_and_clears_when_unblocked(self):
        t = self.new()
        self.assertEqual(client.patch(f"/api/tickets/{t['id']}", json={"status": "blocked"}).status_code, 422)
        b = client.patch(f"/api/tickets/{t['id']}", json={"status": "blocked", "blocker": "Waiting for a key"}).json()
        self.assertEqual((b["status"], b["blocker"]), ("blocked", "Waiting for a key"))
        w = client.patch(f"/api/tickets/{t['id']}", json={"status": "working"}).json()
        self.assertEqual(w["blocker"], "")

    def test_sub_tasks_and_history(self):
        parent = self.new(title="Parent")
        child = self.new(title="Child", parent_id=parent["id"])
        full = client.get(f"/api/tickets/{parent['id']}").json()
        self.assertEqual([c["id"] for c in full["children"]], [child["id"]])
        self.assertEqual(client.get(f"/api/tickets/{child['id']}").json()["parent"]["id"], parent["id"])
        client.patch(f"/api/tickets/{child['id']}", json={"status": "review"})
        texts = [e["text"] for e in client.get(f"/api/tickets/{child['id']}").json()["events"]]
        self.assertIn("Status: To Do → In Review", texts)
        self.assertEqual(client.post("/api/tickets", json={"title": "Orphan", "parent_id": 99999}).status_code, 404)

    def test_answering_a_question_moves_it_on_and_tells_the_board(self):
        t = self.new()
        client.patch(f"/api/tickets/{t['id']}", json={"status": "waiting", "ask": "Which one?", "ask_kind": "decide"})
        self.assertEqual(client.post(f"/api/tickets/{t['id']}/decision", json={"decision": "approve"}).status_code, 422)   # no answer given
        done = client.post(f"/api/tickets/{t['id']}/decision", json={"decision": "approve", "note": "The first"}).json()
        self.assertEqual((done["status"], done["ask"]), ("working", ""))
        last = client.get("/api/channels/board/messages?limit=1").json()["items"][0]
        self.assertEqual(last["text"], f"{t['key']}: The first")
        self.assertEqual(client.post(f"/api/tickets/{t['id']}/decision", json={"decision": "approve", "note": "x"}).status_code, 422)  # no longer waiting

    def test_accepting_finished_work_closes_it(self):
        t = self.new()
        client.patch(f"/api/tickets/{t['id']}", json={"status": "waiting", "ask": "Please accept", "ask_kind": "accept"})
        self.assertEqual(client.post(f"/api/tickets/{t['id']}/decision", json={"decision": "approve"}).json()["status"], "done")

    def test_table_lists_what_needs_krish(self):
        t = self.new(priority="critical")
        table = client.get("/api/board/table").json()
        self.assertEqual(set(table), {"decisions", "blocked", "working", "next_up"})
        self.assertEqual(table["next_up"][0]["id"], t["id"])       # critical goes first


class Models(unittest.TestCase):
    def test_model_changes_are_all_or_nothing(self):
        before = {p["id"]: p["model_id"] for p in client.get("/api/people").json()["items"]}
        r = client.put("/api/agents/models", json={"assignments": {"qa": "claude-opus-5-5", "developer": "no-such-model"}})
        self.assertEqual(r.status_code, 422)
        after = {p["id"]: p["model_id"] for p in client.get("/api/people").json()["items"]}
        self.assertEqual(before, after)

    def test_only_agents_have_models(self):
        self.assertEqual(client.put("/api/agents/models", json={"assignments": {"krish": "claude-opus-5-5"}}).status_code, 422)

    def test_add_use_and_remove_a_model(self):
        self.assertEqual(client.post("/api/models", json={"id": "gemma3:27b", "label": "Gemma 3 27B"}).status_code, 201)
        self.assertEqual(client.post("/api/models", json={"id": "gemma3:27b"}).status_code, 409)
        self.assertEqual(client.post("/api/models", json={"id": "has space"}).status_code, 422)
        client.put("/api/agents/models", json={"assignments": {"documenter": "gemma3:27b"}})
        self.assertEqual(client.delete("/api/models/gemma3:27b").status_code, 409)     # in use
        client.put("/api/agents/models", json={"assignments": {"documenter": "claude-haiku-5-5"}})
        self.assertEqual(client.delete("/api/models/gemma3:27b").status_code, 200)


class UsageAndHelp(unittest.TestCase):
    def test_usage_shape(self):
        u = client.get("/api/usage").json()
        self.assertEqual(len(u["daily"]), 14)
        self.assertEqual(len(u["weekly"]), 8)
        self.assertEqual(len(u["agents"]), 5)
        self.assertTrue(u["sample"])
        self.assertEqual(u["totals"]["runs"], sum(a["runs"] for a in u["agents"]))

    def test_changelog_has_a_current_version(self):
        c = client.get("/api/changelog").json()
        self.assertRegex(c["version"], r"^\d+\.\d+\.\d+$")
        self.assertTrue(c["entries"][0]["items"])

    def test_front_end_is_served(self):
        page = client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Echo Employment Agency", page.text)


if __name__ == "__main__":
    unittest.main()
