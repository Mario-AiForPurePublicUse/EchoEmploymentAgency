"""Adding agents and onboarding them, promotions and the announcement board, Autopilot, and usage.

Run from the repository root:  python -m unittest discover -s tests/integration -v
"""
import unittest
import uuid

from helpers import connect, fresh_database, sign_in, start_app

from app.core import policy
from app.core.errors import Conflict, Forbidden, Invalid
from app.services import announcement_service, autopilot_service, memory_service, model_service, onboarding_service, org_service, usage_service


def setUpModule():
    global starter, krish
    starter = start_app()
    krish = sign_in()


def tearDownModule():
    starter.__exit__(None, None, None)


def key() -> dict:
    return {"Idempotency-Key": uuid.uuid4().hex}


def new_agent(con, name="Ana Lyst", **over):
    spec = dict(name=name, job_title="Analyst", rank="Analyst", reports_to="claude-krish")
    return onboarding_service.add_agent(con, "krish", **{**spec, **over})


class AddingAgents(unittest.TestCase):
    def test_a_new_agent_gets_the_base_abilities_and_starts_offline(self):
        with fresh_database(sample=False):
            with connect() as con:
                ana = new_agent(con)
                self.assertEqual((ana["id"], ana["kind"], ana["rank"], ana["reports_to"], ana["status"]), ("ana-lyst", "agent", "Analyst", "claude-krish", "offline"))
                self.assertEqual(ana["permissions"], list(policy.BASE_ABILITIES))
                self.assertEqual(ana["model_id"], "claude-opus-5-5")                   # the same model as its manager unless another is chosen
                self.assertEqual(ana["employee_type"], "AI Agent")

    def test_a_briefing_about_the_organization_is_written_into_its_memory_from_the_real_data(self):
        with fresh_database(sample=False):
            with connect() as con:
                ana = new_agent(con)
                notes = [m["text"] for m in reversed(memory_service.list_memory(con, ana["id"], "krish"))]
                self.assertEqual(len(notes), 8)
                self.assertIn("is owned by Krish (Project Owner). Claude Krish is the project manager.", notes[0])
                self.assertIn("3 people: Krish, Project Owner (Owner, Human); Claude Krish, Project Manager (Manager, AI Agent); Ana Lyst, Analyst (Analyst, AI Agent)", notes[1])
                self.assertIn("You are Ana Lyst, Analyst (Analyst). You report to Claude Krish.", notes[3])
                self.assertIn("Ask Krish for approval before you: spend money;", notes[6])
                self.assertEqual({m["scope"] for m in memory_service.list_memory(con, ana["id"], "krish")}, {"shared"})

    def test_the_briefing_follows_the_organization_as_it_is_when_the_agent_is_added(self):
        with fresh_database(sample=False):
            with connect() as con:
                first = new_agent(con, "Ana")
                second = new_agent(con, "Bo", reports_to=first["id"], rank="Agent")
                text = " ".join(m["text"] for m in memory_service.list_memory(con, second["id"], "krish"))
                self.assertIn("4 people", text)
                self.assertIn("Bo reports to Ana", text)
                self.assertIn("You report to Ana.", text)

    def test_the_team_gets_onboarding_tasks_to_fine_tune_the_new_agent(self):
        with fresh_database(sample=False):
            with connect() as con:
                ana = new_agent(con)
                parent = con.execute("SELECT * FROM tasks WHERE id=?", (ana["onboarding_task"],)).fetchone()
                self.assertEqual((parent["title"], parent["status"], parent["owner_id"], parent["reviewer_id"]), ("Onboard Ana Lyst", "requested", "claude-krish", "krish"))
                subs = [r["title"] for r in con.execute("SELECT title FROM tasks WHERE parent_id=? ORDER BY id", (parent["id"],))]
                self.assertEqual(subs, ["Bring Ana Lyst up to date on current work and decisions", "Give Ana Lyst their abilities: edit the Abilities on their profile",
                                        "Check that Ana Lyst can do the work of a Analyst"])
                self.assertEqual(con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 4)

    def test_onboarding_is_logged_once_and_joining_is_logged(self):
        with fresh_database(sample=False):
            with connect() as con:
                new_agent(con)
                texts = [r["text"] for r in con.execute("SELECT text FROM activity_log WHERE subject_type='person' OR kind='agent_onboarded' ORDER BY id")]
                self.assertEqual(texts[0], "Ana Lyst joined as Analyst.")
                self.assertEqual(texts[-1], "Ana Lyst was onboarded: base abilities given, 8 notes on the organization added to their memory, and TSK-0001 opened for the team to fine-tune them.")
                self.assertEqual(con.execute("SELECT COUNT(*) FROM activity_log WHERE kind='memory_added'").fetchone()[0], 0)

    def test_a_chosen_model_must_be_a_claude_model(self):
        with fresh_database(sample=False):
            with connect() as con:
                model_service.add_model(con, "llama-3-local", "Llama 3 (NAS)", "Local", "", "krish")
                with self.assertRaises(Invalid) as refused:
                    new_agent(con, model_id="llama-3-local")
                self.assertIn("only Claude models", str(refused.exception))
                self.assertEqual(new_agent(con, name="Haiku Fan", model_id="claude-haiku-5-5")["model_id"], "claude-haiku-5-5")

    def test_the_checks_say_what_is_wrong(self):
        with fresh_database(sample=False):
            with connect() as con:
                new_agent(con)
                with self.assertRaises(Conflict):
                    new_agent(con, name="  ana lyst ")
                with self.assertRaises(Invalid):
                    new_agent(con, name="X", rank="Emperor")
                with self.assertRaises(Invalid) as owner:
                    new_agent(con, name="Y", rank="Owner")
                self.assertIn("one Owner", str(owner.exception))
                with self.assertRaises(Exception):
                    new_agent(con, name="Z", reports_to="nobody")

    def test_two_agents_with_similar_names_get_different_ids(self):
        with fresh_database(sample=False):
            with connect() as con:
                self.assertEqual((new_agent(con, "Ana!")["id"], new_agent(con, "Ana?")["id"]), ("ana", "ana-2"))

    def test_an_agent_can_be_added_from_the_api_once_even_when_sent_twice(self):
        headers = key()
        body = {"name": "Api Agent", "job_title": "Researcher", "rank": "Analyst", "reports_to": "claude-krish"}
        a = krish.post("/api/people", json=body, headers=headers)
        b = krish.post("/api/people", json=body, headers=headers)
        self.assertEqual((a.status_code, a.json()["id"], b.json()["id"]), (201, "api-agent", "api-agent"))
        self.assertEqual([p["id"] for p in krish.get("/api/people").json()["items"]].count("api-agent"), 1)
        self.assertEqual(krish.get("/api/org").json()["roots"][0]["reports"][0]["reports"][0]["id"], "api-agent")

    def test_a_new_agent_is_offered_in_direct_messages_and_can_be_called(self):
        with fresh_database(sample=False):
            with connect() as con:
                ana = new_agent(con)
                from app.services import call_service, chat_service
                self.assertEqual(chat_service.direct(con, "krish", ana["id"])["members"].count(ana["id"]), 1)
                group = chat_service.create_group(con, "krish", "Crew", [ana["id"]])
                self.assertEqual([p["person"] for p in call_service.start(con, group["id"], "krish")["participants"]], ["krish", "ana-lyst"])

    def test_abilities_can_be_edited_afterwards(self):
        r = krish.patch("/api/people/claude-krish", json={"permissions": ["  Plans the work  ", "", "Reports weekly"]})
        try:
            self.assertEqual(r.json()["permissions"], ["Plans the work", "Reports weekly"])
        finally:
            krish.patch("/api/people/claude-krish", json={"permissions": ["Reads and writes in conversations.", "Opens and moves tasks.", "Asks Krish before any sensitive action."]})
        self.assertIn("abilities of 200", krish.patch("/api/people/krish", json={"permissions": ["x" * 201]}).json()["detail"])


class Promotions(unittest.TestCase):
    def test_a_promotion_changes_the_level_and_is_announced_for_everyone(self):
        with fresh_database(sample=False):
            with connect() as con:
                new_agent(con, "Ana")
                item = announcement_service.promote(con, "ana", "Manager", "Great first month.", "krish")
                self.assertEqual((item["text"], item["note"], item["person"], item["by"], item["praised_by"]), ("Ana was promoted from Analyst to Manager.", "Great first month.", "ana", "krish", []))
                self.assertEqual(org_service.get_person(con, "ana")["rank"], "Manager")
                self.assertEqual([a["id"] for a in announcement_service.board(con, "claude-krish")], [item["id"]])          # anyone can see it
                self.assertEqual(con.execute("SELECT decision,note FROM decision_log").fetchone()[:], ("promoted", "Analyst to Manager: Great first month."))
                self.assertIn("Krish promoted Ana from Analyst to Manager.", [r["text"] for r in con.execute("SELECT text FROM activity_log")])

    def test_a_promotion_has_to_move_someone_up(self):
        with fresh_database(sample=False):
            with connect() as con:
                new_agent(con, "Ana", rank="Manager")
                for to, words in (("Analyst", "moves someone up"), ("Manager", "moves someone up"), ("Owner", "one Owner"), ("Emperor", "Level must be one of")):
                    with self.assertRaises(Invalid) as refused:
                        announcement_service.promote(con, "ana", to, "", "krish")
                    self.assertIn(words, str(refused.exception))
                with self.assertRaises(Invalid) as top:
                    announcement_service.promote(con, "krish", "C-Suite", "", "claude-krish")
                self.assertIn("Owner", str(top.exception))
                with self.assertRaises(Invalid) as me:
                    announcement_service.promote(con, "ana", "VP", "", "ana")
                self.assertIn("yourself", str(me.exception))

    def test_everyone_can_praise_once_take_it_back_but_not_praise_their_own(self):
        with fresh_database(sample=False):
            with connect() as con:
                new_agent(con, "Ana")
                item = announcement_service.promote(con, "ana", "Manager", "", "krish")
                self.assertEqual(announcement_service.set_praise(con, item["id"], "krish", True)["praised_by"], ["krish"])
                self.assertEqual(announcement_service.set_praise(con, item["id"], "krish", True)["praised_by"], ["krish"])            # twice is still once
                self.assertEqual(announcement_service.set_praise(con, item["id"], "claude-krish", True)["praised_by"], ["krish", "claude-krish"])
                self.assertEqual(announcement_service.set_praise(con, item["id"], "krish", False)["praised_by"], ["claude-krish"])
                with self.assertRaises(Invalid) as own:
                    announcement_service.set_praise(con, item["id"], "ana", True)
                self.assertIn("your own promotion", str(own.exception))

    def test_the_board_comes_newest_first_and_a_page_at_a_time(self):
        with fresh_database(sample=False):
            with connect() as con:
                new_agent(con, "Ana", rank="Analyst")
                ids = [announcement_service.promote(con, "ana", rank, "", "krish")["id"] for rank in ("Agent", "Manager", "Senior Manager")]
                self.assertEqual([a["id"] for a in announcement_service.board(con, "krish")], ids[::-1])
                self.assertEqual([a["id"] for a in announcement_service.board(con, "krish", limit=1, before=ids[2])], [ids[1]])

    def test_the_administrator_and_a_super_user_may_promote_but_others_may_not(self):
        self.assertTrue(policy.can("admin", "promote"))
        self.assertTrue(policy.can("super_user", "promote"))
        self.assertFalse(policy.can("moderator", "promote"))
        self.assertFalse(policy.can("user", "promote"))
        self.assertFalse(policy.can("super_user", "organization"))              # promoting does not let a super user edit profiles

    def test_promoting_through_the_api_posts_to_the_board_and_praise_works_there(self):
        krish.post("/api/people", json={"name": "Promo Agent", "job_title": "Analyst", "rank": "Analyst", "reports_to": "claude-krish"}, headers=key())
        headers = key()
        made = krish.post("/api/people/promo-agent/promote", json={"to_rank": "Director", "note": "  Well done  "}, headers=headers)
        self.assertEqual((made.status_code, made.json()["note"]), (201, "Well done"))
        again = krish.post("/api/people/promo-agent/promote", json={"to_rank": "Director", "note": "  Well done  "}, headers=headers)
        self.assertEqual(again.json()["id"], made.json()["id"])
        board = krish.get("/api/announcements").json()["items"]
        self.assertEqual(board[0]["text"], "Promo Agent was promoted from Analyst to Director.")
        praised = krish.put(f"/api/announcements/{board[0]['id']}/praise").json()
        self.assertEqual((praised["praised"], praised["praised_by"]), (True, ["krish"]))
        self.assertEqual(krish.delete(f"/api/announcements/{board[0]['id']}/praise").json()["praised"], False)
        self.assertEqual(krish.put("/api/announcements/99999/praise").status_code, 404)
        self.assertEqual(krish.get("/api/people/promo-agent").json()["rank"], "Director")


class Autopilot(unittest.TestCase):
    def test_autopilot_starts_off_and_can_be_turned_on_and_off_with_a_record(self):
        with fresh_database(sample=False):
            with connect() as con:
                self.assertEqual(autopilot_service.state(con)["on"], False)
                on = autopilot_service.set_on(con, True, "krish")
                self.assertEqual((on["on"], on["by"], on["running"]), (True, "krish", False))
                self.assertIn("No model is connected", on["note"])
                autopilot_service.set_on(con, True, "krish")                                  # no change, so nothing more is written
                autopilot_service.set_on(con, False, "krish")
                logged = [r["text"] for r in con.execute("SELECT text FROM activity_log WHERE subject_type='autopilot'")]
                self.assertEqual(logged, ["Krish turned Autopilot on.", "Krish turned Autopilot off."])
                self.assertEqual([r["decision"] for r in con.execute("SELECT decision FROM decision_log")], ["on", "off"])

    def test_the_intelligence_layer_is_told_when_autopilot_changes(self):
        from app import intelligence
        told = []

        class Spy(intelligence.NotConnected):
            def on_autopilot(self, con, on):
                told.append(on)

        before = intelligence.get_backend()
        intelligence.set_backend(Spy())
        try:
            with fresh_database(sample=False):
                with connect() as con:
                    autopilot_service.set_on(con, True, "krish")
                    autopilot_service.set_on(con, True, "krish")
                    autopilot_service.set_on(con, False, "krish")
        finally:
            intelligence.set_backend(before)
        self.assertEqual(told, [True, False])

    def test_autopilot_is_on_the_home_overview_and_works_through_the_api(self):
        self.assertEqual(krish.get("/api/autopilot").json()["on"], False)
        self.assertEqual(krish.put("/api/autopilot", json={"on": True}).json()["on"], True)
        try:
            self.assertEqual(krish.get("/api/home").json()["autopilot"]["on"], True)
        finally:
            krish.put("/api/autopilot", json={"on": False})
        self.assertEqual(krish.get("/api/home").json()["autopilot"]["on"], False)

    def test_only_an_account_with_the_autopilot_ability_can_change_it(self):
        self.assertTrue(policy.can("admin", "autopilot"))
        self.assertFalse(any(policy.can(r, "autopilot") for r in ("user", "moderator", "super_user")))


class Usage(unittest.TestCase):
    def test_usage_ranks_the_agents_by_what_they_use(self):
        with fresh_database(sample=False):
            with connect() as con:
                new_agent(con, "Ana")
                usage_service.record(con, "claude-krish", "claude-opus-5-5", "message", 1000, 500)
                usage_service.record(con, "claude-krish", "claude-opus-5-5", "task", 2000, 500)
                usage_service.record(con, "ana", "claude-opus-5-5", "message", 300, 200)
                s = usage_service.summary(con, 7)
                self.assertEqual([(a["id"], a["runs"], a["input"], a["output"], a["total"], a["share"]) for a in s["agents"]],
                                 [("claude-krish", 2, 3000, 1000, 4000, 89), ("ana", 1, 300, 200, 500, 11)])
                self.assertEqual((s["totals"], s["daily"][-1]["tokens"], len(s["daily"])), ({"runs": 3, "tokens": 4500}, 4500, 7))

    def test_an_agent_with_no_usage_is_listed_with_zeros_and_nothing_is_made_up(self):
        with fresh_database(sample=False):
            with connect() as con:
                s = usage_service.summary(con, 30)
                self.assertEqual([(a["id"], a["runs"], a["total"], a["share"], a["last_at"]) for a in s["agents"]], [("claude-krish", 0, 0, 0, None)])
                self.assertEqual((s["totals"], len(s["daily"]), sum(d["tokens"] for d in s["daily"])), ({"runs": 0, "tokens": 0}, 30, 0))

    def test_old_usage_falls_outside_the_period(self):
        with fresh_database(sample=False):
            with connect() as con:
                usage_service.record(con, "claude-krish", "claude-opus-5-5", "message", 10, 10, at="2000-01-01T00:00:00Z")
                self.assertEqual(usage_service.summary(con, 30)["totals"]["tokens"], 0)

    def test_only_seven_or_thirty_days_and_no_negative_counts(self):
        with fresh_database(sample=False):
            with connect() as con:
                with self.assertRaises(Invalid):
                    usage_service.summary(con, 5)
                with self.assertRaises(Invalid):
                    usage_service.record(con, "claude-krish", "m", "message", -1, 0)
        self.assertEqual(krish.get("/api/usage?days=5").status_code, 422)

    def test_the_sample_database_has_a_week_of_sample_usage_and_says_so(self):
        with fresh_database(sample=True):
            with connect() as con:
                s = usage_service.summary(con, 7)
                self.assertGreater(s["totals"]["tokens"], 0)
                self.assertEqual(s["agents"][0]["id"], "claude-krish")
        r = krish.get("/api/usage").json()
        self.assertEqual((r["days"], r["sample"]), (7, True))

    def test_only_claude_models_can_be_chosen_for_an_agent_for_now(self):
        with fresh_database(sample=False):
            with connect() as con:
                model_service.add_model(con, "gemma3:27b", "Gemma 3 27B (NAS)", "Local (NAS)", "", "krish")
                listed = {m["id"]: m["selectable"] for m in model_service.list_models(con)}
                self.assertEqual((listed["claude-opus-5-5"], listed["gemma3:27b"]), (True, False))
                model_service.assign_models(con, {"claude-krish": "claude-sonnet-5-5"}, "krish")
                with self.assertRaises(Invalid) as local:
                    model_service.assign_models(con, {"claude-krish": "gemma3:27b"}, "krish")
                self.assertIn("local models on the NAS will be added later", str(local.exception))
                self.assertEqual(org_service.get_person(con, "claude-krish")["model_id"], "claude-sonnet-5-5")
