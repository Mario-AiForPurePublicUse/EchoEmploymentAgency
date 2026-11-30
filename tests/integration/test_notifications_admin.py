"""Notifications that leave the computer say nothing private, and Administration shows every area the owner is responsible for.

Web push is prepared and not sent (no VAPID keys, no push library): these tests check what a push would carry and who may register for one.
"""
import json
import re
import unittest

import helpers  # noqa: F401
from fastapi.testclient import TestClient
from helpers import PASSWORD, connect, fresh_database, make_working, sign_in, start_app

from app.core import config, policy
from app.core.errors import Invalid
from app.services import account_service, notification_service as notes, org_service

KEY = "BEl62iUYgUivxIkv69yViEuiBIa-Ib9-SkvMeAtA3LFgDzkrxZJjSgSnfckjBJuBkr3qBUYIHBQFLXYp5Nksh8U"       # a 65-byte P-256 public key in the format browsers give (a published example, not a real subscription)
AUTH = "tBHItJI5svbpez7KI4CCXg"


class Push(unittest.TestCase):
    def test_a_push_says_that_something_of_a_kind_is_waiting_and_never_what(self):
        secrets = ["Refund for carol@customer.example", "Invoice 40213", "PhotoApp crash on iOS 18", "project-x", "TKT-0042", "Krish approved the budget"]
        for kind in policy.NOTIFICATION_KINDS:
            payload = notes.push_payload({"kind": kind, "title": secrets[0], "body": secrets[1], "subject_type": "ticket", "subject_id": "42", "product_id": "photoapp"})
            self.assertEqual(set(payload), {"title", "body", "tag", "url"})
            text = json.dumps(payload)
            for secret in secrets + ["photoapp", "42", "carol", "@"]:
                self.assertNotIn(secret, text, (kind, secret))
            self.assertEqual(payload["title"], "Echo")
            self.assertEqual(payload["url"], "./#notifications")
        self.assertEqual(notes.push_payload({"kind": "ticket"})["body"], "Customer support ticket: open Echo to read it.")

    def test_the_service_worker_shows_only_those_fields_and_opens_the_signed_in_page(self):
        sw = (config.FRONTEND_DIR / "sw.js").read_text(encoding="utf-8")
        handler = sw[sw.index('addEventListener("push"'):sw.index('addEventListener("fetch"')]
        self.assertIn('data: { url: "./#notifications" }', handler)                                       # tapping never opens an address the push supplied
        self.assertNotRegex(handler, r"data\.url|data\.link|\.icon|\.image|fetch\(")                      # and it shows nothing it was handed beyond title, body and tag
        self.assertIn(".slice(0,", handler.replace(" ", ""))

    def test_subscriptions_are_validated_belong_to_one_person_and_end_with_a_suspension(self):
        with fresh_database(sample=False), connect() as con:
            org_service.create_person(con, id="mira", name="Mira", kind="human", job_title="x", rank="Analyst", reports_to="krish")
            con.execute("INSERT INTO users(login,person_id,role) VALUES('mira','mira','user')")
            good = "https://fcm.googleapis.com/fcm/send/abc123"
            self.assertTrue(notes.subscribe(con, "mira", good, KEY, AUTH, "Safari")["subscribed"])
            for endpoint in ("http://push.example/x", "https://localhost/x", "https://127.0.0.1/x", "https://192.168.1.5/x", "https://169.254.169.254/latest", "https://user:pw@push.example/x", "ftp://push.example/x",
                             "https://[::1]/x", "javascript:alert(1)", "https://push.example/" + "a" * 600):
                with self.assertRaises(Invalid, msg=endpoint):
                    notes.subscribe(con, "mira", endpoint, KEY, AUTH)
            for keys in (("short", AUTH), (KEY, "short"), ("!!!not base64!!!", AUTH)):
                with self.assertRaises(Invalid):
                    notes.subscribe(con, "mira", "https://push.example/y", *keys)
            self.assertEqual(notes.unsubscribe(con, "krish", good), 0)                                    # nobody else can remove it
            self.assertEqual(notes.push_status(con, "mira")["subscriptions"], 1)
            self.assertFalse(notes.push_status(con, "mira")["sending"])
            self.assertIn("VAPID", notes.push_status(con, "mira")["blocked_by"])
            account_service.set_password(con, "krish", PASSWORD)
            account_service.suspend(con, "krish", "mira")
            self.assertEqual(notes.push_status(con, "mira")["subscriptions"], 0)                          # a suspended person's devices get nothing

    def test_the_routes_need_a_signed_in_person(self):
        starter = start_app()
        self.addCleanup(starter.__exit__, None, None, None)
        krish = sign_in()
        ok = krish.post("/api/notifications/push/subscribe", json={"endpoint": "https://push.example/route", "keys": {"p256dh": KEY, "auth": AUTH}})
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(krish.get("/api/notifications/push").json()["subscriptions"], 1)
        self.assertEqual(krish.post("/api/notifications/push/subscribe", json={"endpoint": "http://x", "keys": {}}).status_code, 422)
        self.assertEqual(TestClient(starter.app).post("/api/notifications/push/subscribe", json={"endpoint": "https://push.example/x", "keys": {"p256dh": KEY, "auth": AUTH}}).status_code, 401)
        self.assertEqual(krish.post("/api/notifications/push/unsubscribe", json={"endpoint": "https://push.example/route"}).json(), {"removed": 1})


class Completeness(unittest.TestCase):
    """Everything the owner answers for is on the Administration data, nothing is left to be found by hand."""

    @classmethod
    def setUpClass(cls):
        cls.starter = start_app()
        cls.krish = sign_in()

    @classmethod
    def tearDownClass(cls):
        cls.starter.__exit__(None, None, None)

    def test_each_area_the_owner_is_responsible_for_is_there(self):
        d = self.krish.get("/api/admin/overview").json()
        areas = {"employees": "employees", "devices": "resources", "models": "models", "runtimes": "providers", "sessions": "sessions", "speaking permissions and who is speaking": "calls",
                 "jobs": "jobs", "workers": "resources", "failures": "blocked", "products": "products", "support": "mailbox", "backups": "backups", "health": "health",
                 "security events": "security", "costs": "costs", "accounts": "accounts", "sandbox": "sandbox", "media": "media", "repositories": "repositories", "attachments": "attachments",
                 "approvals": "approvals", "delegations": "delegations", "usage": "usage", "employee faces": "faces"}
        for area, key in areas.items():
            self.assertIn(key, d, area)
        self.assertIn("stopped", d["jobs"])                                                              # the emergency stop
        self.assertIn("counts", d["jobs"])
        self.assertEqual({"kinds_micro", "budgets", "prices", "open_reservations"} <= set(d["costs"]), True)
        self.assertTrue({"available", "reason", "provider"} <= set(d["sandbox"]))
        self.assertTrue(all("channels" in e for e in d["employees"]) or d["employees"] == [])            # each employee's voice, text and execution state, separately
        self.assertTrue({"Database", "Emergency stop", "Backup", "Call audio", "Server restarts"} <= {c["name"] for c in d["health"]["checks"]})
        self.assertEqual(d["version"]["version"], json.loads(config.CHANGELOG_PATH.read_text(encoding="utf-8"))["entries"][0]["version"])

    def test_only_the_administrator_sees_it(self):
        from fastapi.testclient import TestClient
        self.assertEqual(TestClient(self.starter.app).get("/api/admin/overview").status_code, 401)


if __name__ == "__main__":
    unittest.main()
