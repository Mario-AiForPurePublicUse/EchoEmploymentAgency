"""Signing in, sessions, passwords and preferences.

Run from the repository root:  python -m unittest discover -s tests/integration -v
"""
import sqlite3
import unittest
from unittest import mock

from helpers import PASSWORD, TestClient, app, config, connect, fresh_database, session, sign_in, start_app

from app.core import auth
from app.services import account_service


def setUpModule():
    global starter
    starter = start_app()


def tearDownModule():
    starter.__exit__(None, None, None)


class SignIn(unittest.TestCase):
    def setUp(self):
        auth.reset_tries()
        self.client = TestClient(app)

    def login(self, login="krish", password=PASSWORD, client=None):
        return (client or self.client).post("/api/login", json={"login": login, "password": password})

    def test_the_api_refuses_a_browser_that_has_not_signed_in(self):
        for path in ("/api/people", "/api/org", "/api/home", "/api/tasks", "/api/approvals", "/api/memory", "/api/activity", "/api/channels", "/api/models", "/api/sessions"):
            r = self.client.get(path)
            self.assertEqual((r.status_code, r.json()["detail"]), (401, "Sign in first."), path)
        self.assertEqual(self.client.post("/api/tasks", json={"title": "x"}).status_code, 401)
        self.assertEqual(self.client.post("/api/channels/board%3Akrish/messages", json={"text": "hi"}).status_code, 401)

    def test_only_the_sign_in_and_the_health_check_are_open(self):
        self.assertEqual(self.client.get("/api/health").json(), {"ok": True})
        self.assertEqual(self.client.get("/api/session").json(), {"authenticated": False, "user": None})
        self.assertEqual(self.client.get("/").status_code, 200)          # the page itself is only the shell

    def test_krish_is_the_only_account_and_an_administrator(self):
        with connect() as con:
            self.assertEqual([a["login"] for a in account_service.accounts(con)], ["krish"])
        reply = self.login()
        self.assertEqual(reply.status_code, 200)
        user = reply.json()["user"]
        self.assertEqual((user["name"], user["role"], user["role_label"]), ("Krish", "admin", "Administrator"))
        self.assertIn("approvals", user["can"])

    def test_wrong_password_and_unknown_name_get_the_same_plain_answer(self):
        for login, password in (("krish", "not it"), ("nobody", PASSWORD)):
            r = self.login(login, password)
            self.assertEqual((r.status_code, r.json()["detail"]), (422, "That name or password is not right. Try again."))
        self.assertEqual(self.client.get("/api/people").status_code, 401)

    def test_the_name_ignores_capitals_and_stray_spaces(self):
        self.assertEqual(self.login("  KRISH ").status_code, 200)

    def test_the_cookie_is_private_and_the_password_is_never_stored(self):
        r = self.login()
        cookie = r.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=strict", cookie)
        token = self.client.cookies.get(auth.COOKIE)
        with connect() as con:
            stored = con.execute("SELECT password_hash FROM users WHERE login='krish'").fetchone()[0]
            hashes = [row[0] for row in con.execute("SELECT token_hash FROM sessions")]
        self.assertTrue(stored.startswith("pbkdf2_sha256$"))
        self.assertNotIn(PASSWORD, stored)
        self.assertNotIn(token, hashes)                 # only a digest of the cookie is kept

    def test_signing_out_ends_the_session_on_the_server_even_if_the_cookie_is_kept(self):
        self.login()
        token = self.client.cookies.get(auth.COOKIE)
        self.assertEqual(self.client.get("/api/people").status_code, 200)
        self.client.post("/api/logout")
        self.client.cookies.set(auth.COOKIE, token)         # someone who copied the cookie
        self.assertEqual(self.client.get("/api/people").status_code, 401)

    def test_expired_and_unknown_sessions_are_refused(self):
        self.login()
        with connect() as con:
            con.execute("UPDATE sessions SET expires_at='2000-01-01T00:00:00Z'")
        self.assertEqual(self.client.get("/api/people").status_code, 401)
        self.client.cookies.set(auth.COOKIE, "not-a-real-token")
        self.assertEqual(self.client.get("/api/people").status_code, 401)

    def test_sessions_can_be_listed_and_ended_one_by_one_or_all_at_once(self):
        a, b = TestClient(app, headers={"user-agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120"}), TestClient(app)
        self.login(client=a)
        self.login(client=b)
        listed = a.get("/api/sessions").json()["items"]
        self.assertGreaterEqual(len(listed), 2)
        self.assertEqual(sum(s["current"] for s in listed), 1)
        self.assertTrue(any(s["agent"] == "Chrome on Windows" for s in listed))
        other = next(s["id"] for s in b.get("/api/sessions").json()["items"] if s["current"])
        self.assertEqual(a.delete(f"/api/sessions/{other}").status_code, 200)
        self.assertEqual(b.get("/api/people").status_code, 401)
        self.assertEqual(a.delete(f"/api/sessions/{other}").status_code, 404)
        c = TestClient(app)
        self.login(client=c)
        self.assertGreaterEqual(a.post("/api/sessions/end-others").json()["ended"], 1)
        self.assertEqual(c.get("/api/people").status_code, 401)
        self.assertEqual(a.get("/api/people").status_code, 200)

    def test_changing_the_password(self):
        a, b = TestClient(app), TestClient(app)
        self.login(client=a)
        self.login(client=b)
        self.assertEqual(a.post("/api/password", json={"current": "wrong", "new": "another long password"}).json()["detail"], "The current password is not right.")
        self.assertEqual(a.post("/api/password", json={"current": PASSWORD, "new": "short"}).json()["detail"], "Use at least 10 characters.")
        self.assertIn("different", a.post("/api/password", json={"current": PASSWORD, "new": PASSWORD}).json()["detail"])
        try:
            self.assertEqual(a.post("/api/password", json={"current": PASSWORD, "new": "another long password"}).status_code, 200)
            self.assertEqual(a.get("/api/people").status_code, 200)         # the session that changed it stays
            self.assertEqual(b.get("/api/people").status_code, 401)         # every other one ends
            self.assertEqual(self.login(password=PASSWORD).status_code, 422)
            self.assertEqual(self.login(password="another long password").status_code, 200)
            texts = [e["text"] for e in a.get("/api/activity?limit=10").json()["items"]]
            self.assertTrue(any("changed their password" in t for t in texts))
        finally:
            with connect() as con:
                account_service.set_password(con, "krish", PASSWORD)

    def test_guessing_is_slowed_after_five_wrong_tries(self):
        for _ in range(auth.TRIES):
            self.assertEqual(self.login(password="wrong").json()["detail"], "That name or password is not right. Try again.")
        blocked = self.login()
        self.assertEqual((blocked.status_code, blocked.json()["detail"]), (422, "Too many tries. Wait a minute, then try again."))
        auth.reset_tries()
        self.assertEqual(self.login().status_code, 200)

    def test_an_account_with_no_password_says_so_and_a_damaged_one_says_so(self):
        with connect() as con:
            original = con.execute("SELECT password_hash FROM users WHERE login='krish'").fetchone()[0]
            con.execute("UPDATE users SET password_hash='' WHERE login='krish'")
        try:
            r = self.login()
            self.assertEqual(r.status_code, 422)
            self.assertIn("No password has been set", r.json()["detail"])
            with connect() as con:
                con.execute("UPDATE users SET password_hash='not-a-hash' WHERE login='krish'")
            r = self.login()
            self.assertIn("damaged", r.json()["detail"])
        finally:
            with connect() as con:
                con.execute("UPDATE users SET password_hash=? WHERE login='krish'", (original,))

    def test_sign_ins_and_failures_are_written_to_the_activity_log(self):
        self.login(password="wrong")
        self.login()
        kinds = [e["kind"] for e in self.client.get("/api/activity?limit=10").json()["items"]]
        self.assertIn("sign_in", kinds)
        self.assertIn("sign_in_failed", kinds)

    def test_an_empty_name_or_password_is_refused_before_it_is_checked(self):
        self.assertEqual(self.login("", "x").status_code, 422)
        self.assertEqual(self.login("krish", "").status_code, 422)

    def test_spaces_count_in_a_password_and_hashes_are_salted(self):
        stored = auth.hash_password("  spaced out  ")
        self.assertTrue(auth.check_password(stored, "  spaced out  "))
        self.assertFalse(auth.check_password(stored, "spaced out"))
        self.assertNotEqual(auth.hash_password("same"), auth.hash_password("same"))


class Preferences(unittest.TestCase):
    def setUp(self):
        auth.reset_tries()
        self.client = sign_in()

    def tearDown(self):
        self.client.put("/api/preferences", json={"session_days": 7, "enter_sends": True})

    def test_preferences_are_saved_per_account(self):
        user = self.client.put("/api/preferences", json={"session_days": 30, "enter_sends": False}).json()["user"]
        self.assertEqual(user["preferences"], {"session_days": 30, "enter_sends": False})
        self.assertEqual(self.client.get("/api/session").json()["user"]["preferences"]["session_days"], 30)

    def test_the_session_length_sets_how_long_the_next_sign_in_lasts(self):
        self.client.put("/api/preferences", json={"session_days": 1})
        fresh = TestClient(app)
        r = fresh.post("/api/login", json={"login": "krish", "password": PASSWORD})
        self.assertIn(f"max-age={86400}", r.headers["set-cookie"].lower())

    def test_only_one_seven_or_thirty_days_are_allowed(self):
        r = self.client.put("/api/preferences", json={"session_days": 5})
        self.assertEqual((r.status_code, r.json()["detail"]), (422, "Choose 1, 7 or 30 days."))


class Upgrading(unittest.TestCase):
    def test_a_database_from_an_earlier_version_stops_with_an_explanation(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            old = Path(folder) / "old.sqlite3"
            raw = sqlite3.connect(old)
            raw.execute("CREATE TABLE people(id TEXT)")
            raw.execute("PRAGMA user_version = 1")
            raw.commit()
            raw.close()
            with mock.patch.object(config, "DB_PATH", old):
                with self.assertRaises(RuntimeError) as stopped:
                    session.init_db()
        self.assertIn("earlier version", str(stopped.exception))
        self.assertIn("Delete that file and start again", str(stopped.exception))

    def test_a_new_database_has_krish_claude_krish_and_the_unlinked_ainanban(self):
        with fresh_database(sample=False):
            with connect() as con:
                self.assertEqual([r[0] for r in con.execute("SELECT id FROM people ORDER BY id")], ["ainanban", "claude-krish", "krish"])
                self.assertEqual([r[0] for r in con.execute("SELECT login FROM users")], ["krish"])
                self.assertEqual(tuple(con.execute("SELECT id,status,owner_id FROM assistants").fetchone()), ("ainanban", "unlinked", "krish"))


if __name__ == "__main__":
    unittest.main()
