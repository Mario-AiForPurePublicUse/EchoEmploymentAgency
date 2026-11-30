"""The face of an AI employee: it is made once, it is the same everywhere and for good, and only an approved decision by a person changes it.

Every test uses a scratch database. No employee is activated for real, no model is called and no device exists.
"""
import json
import multiprocessing
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from helpers import connect, fresh_database, scratch_app, sign_in

from app.core import config, policy
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.db import session
from app.services import approval_service, employee_service, face_service, org_service

ON = {"ECHO_ALLOW_ACTIVATION": "1"}


def draft(con, name="Ana Lyst", **extra):
    data = {"name": name, "job_title": "Analyst", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["Analyse requests."], "provider": "mock",
            "model_id": "claude-haiku-5-5", "tools": ["send_message", "read_knowledge"], **extra}
    return employee_service.create_draft(con, "krish", data)["id"]


def face(con, pid):
    row = con.execute("SELECT * FROM visual_identities WHERE person_id=?", (pid,)).fetchone()
    return dict(row) if row else None


def approved_replacement(con, pid):
    a = face_service.request_replacement(con, "krish", pid, "Krish wants a different one")
    approval_service.decide(con, a["id"], "approve", "ok", "krish")
    return a["id"]


def worker_make_face(path: str, pid: str, queue) -> None:
    """In a process of its own: start-up and provisioning against the same database file."""
    os.environ["ECHO_DB"] = path
    from app.core import config as cfg
    cfg.DB_PATH = Path(path)
    from app.db.session import connect as c
    from app.services import face_service as fs
    try:
        with c() as con:
            queue.put(("ok", fs.provision(con, pid, "approved")["integrity"]))
    except Exception as err:                                                       # the real error goes back to the test, not a summary of it
        queue.put(("error", f"{type(err).__name__}: {err}"))


class Provisioning(unittest.TestCase):
    def test_every_employee_has_a_face_and_an_older_one_is_only_proposed(self):
        with fresh_database():
            with connect() as con:
                self.assertEqual({r["person_id"] for r in con.execute("SELECT person_id FROM employees")}, {r["person_id"] for r in con.execute("SELECT person_id FROM visual_identities")})
                krish = face(con, "claude-krish")
                self.assertEqual(krish["status"], "proposed", "Claude Krish already has an identity people know; the new face waits for a person to approve it")
                self.assertIsNone(krish["approved_by"])
                self.assertEqual(face_service.verify(con, "claude-krish"), {"ok": True, "problems": []})

    def test_a_new_employee_gets_an_approved_face_with_its_record_and_it_is_the_same_whatever_the_name(self):
        with fresh_database(sample=False), connect() as con:
            pid = draft(con)
            first = face(con, pid)
            self.assertEqual(first["status"], "approved")
            self.assertEqual(first["seed"], con.execute("SELECT uid FROM employees WHERE person_id=?", (pid,)).fetchone()["uid"], "the face comes from the permanent identifier, not the name")
            con.execute("UPDATE people SET name='Someone Else' WHERE id=?", (pid,))
            self.assertEqual(face_service.provision(con, pid, "approved")["integrity"], first["integrity"])

    def test_a_face_is_never_made_a_second_time(self):
        with fresh_database(sample=False), connect() as con:
            pid = draft(con)
            before = face(con, pid)
            for _ in range(5):
                face_service.provision(con, pid, "proposed")
                face_service.ensure_all(con)
            self.assertEqual(face(con, pid), before)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM visual_history WHERE person_id=? AND event='created'", (pid,)).fetchone()[0], 1)

    def test_faces_made_for_several_employees_are_all_different(self):
        with fresh_database(sample=False), connect() as con:
            pids = [draft(con, f"Employee {i}") for i in range(14)] + ["claude-krish"]
            rows = [face(con, p) for p in pids]
            self.assertEqual(len({r["signature"] for r in rows}), 15)
            self.assertEqual(len({r["definition"] for r in rows}), 15)

    def test_a_person_added_without_being_an_employee_has_no_face(self):
        with fresh_database(sample=False), connect() as con:
            with self.assertRaises(NotFound):
                face_service.provision(con, "krish", "approved")

    def test_two_requests_at_the_same_moment_make_one_face(self):
        with fresh_database(sample=False):
            with connect() as con:
                pid = draft(con)
                con.execute("DELETE FROM visual_prefs WHERE person_id=?", (pid,))
                con.execute("DROP TRIGGER visual_history_no_delete")
                con.execute("DELETE FROM visual_history WHERE person_id=?", (pid,))
                con.execute("DELETE FROM visual_identities WHERE person_id=?", (pid,))
            results, errors = [], []

            def make():
                try:
                    with connect() as con:
                        results.append(face_service.provision(con, pid, "approved")["integrity"])
                except Exception as err:                                                  # recorded as it is: a lock error must not hide behind "it failed"
                    errors.append(f"{type(err).__name__}: {err}")
            threads = [threading.Thread(target=make) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            self.assertEqual(len(set(results)), 1, "every request was given the same face")
            with connect() as con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM visual_identities WHERE person_id=?", (pid,)).fetchone()[0], 1)

    def test_two_processes_starting_at_the_same_moment_make_one_face(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, mock.patch.object(config, "DB_PATH", Path(folder) / "p.sqlite3"), mock.patch.dict(os.environ, {"ECHO_SAMPLE": "0"}):
            session.init_db()
            with connect() as con:
                pid = draft(con)
                con.execute("DROP TRIGGER visual_history_no_delete")
                con.execute("DELETE FROM visual_history WHERE person_id=?", (pid,))
                con.execute("DELETE FROM visual_prefs WHERE person_id=?", (pid,))
                con.execute("DELETE FROM visual_identities WHERE person_id=?", (pid,))
            ctx = multiprocessing.get_context("spawn")
            queue = ctx.Queue()
            procs = [ctx.Process(target=worker_make_face, args=(str(config.DB_PATH), pid, queue)) for _ in range(4)]
            for p in procs:
                p.start()
            for p in procs:
                p.join(60)
            answers = [queue.get(timeout=10) for _ in procs]
            self.assertEqual([a for a in answers if a[0] != "ok"], [])
            self.assertEqual(len({a[1] for a in answers}), 1)
            with connect() as con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM visual_identities WHERE person_id=?", (pid,)).fetchone()[0], 1)


class Permanence(unittest.TestCase):
    """Nothing that happens to an employee in the ordinary course changes its face."""

    def test_the_face_survives_everything_an_employee_goes_through(self):
        with scratch_app() as client:
            k = sign_in()
            with connect() as con:
                pid = draft(con)
                before = face(con, pid)
            steps = []
            with connect() as con:
                employee_service.configure(con, "krish", pid, {"model_id": "claude-sonnet-5-5"}); steps.append("model")
                org_service.update_profile(con, pid, "krish", {"voice": {"voice": "Daniel", "language": "en-GB", "speed": 1.1, "tone": "warm"}}); steps.append("voice")
                employee_service.configure(con, "krish", pid, {"personality": "Calm and precise.", "department": "Research"}); steps.append("profile")
                con.execute("UPDATE people SET name='Ana Lytics', job_title='Senior Analyst' WHERE id=?", (pid,)); steps.append("rename and promotion")
            k.post("/api/logout"); k = sign_in(); steps.append("sign in again")
            with connect() as con:
                for to in ("awaiting_qualification",):
                    employee_service.transition(con, "krish", pid, to)
                for t in policy.QUALIFICATION_TESTS:
                    employee_service.record_qualification(con, "krish", pid, t, "passed", "manual")
                employee_service.transition(con, "krish", pid, "awaiting_approval")
                employee_service.transition(con, "krish", pid, "approved"); steps.append("approved")
                with mock.patch.dict(os.environ, ON):
                    employee_service.transition(con, "krish", pid, "active"); steps.append("active")
                    employee_service.transition(con, "krish", pid, "paused"); steps.append("paused")
                    employee_service.transition(con, "krish", pid, "active"); steps.append("returned")
                    employee_service.transition(con, "krish", pid, "suspended"); steps.append("suspended")
                    employee_service.transition(con, "krish", pid, "approved"); steps.append("returned from suspension")
            for action in ("mute", "unmute", "pause", "resume", "stop", "clear_stop"):
                reply = k.post(f"/api/employees/{pid}/controls", json={"action": action})
                self.assertEqual(reply.status_code, 200, f"{action}: {reply.text}")
                steps.append(f"control {action}")
            self.assertEqual(k.post("/api/controls/emergency-stop", json={}).status_code, 200); steps.append("emergency stop")
            self.assertEqual(k.post("/api/controls/emergency-stop", json={"clear": True}).status_code, 200)
            session.init_db(); steps.append("restart")
            with connect() as con:
                self.assertEqual(face(con, pid), before, f"the face changed somewhere in: {steps}")
                self.assertEqual(con.execute("SELECT COUNT(*) FROM visual_history WHERE person_id=?", (pid,)).fetchone()[0], 1, "and nothing was recorded as a change")

    def test_a_restart_on_an_existing_database_keeps_every_face(self):
        with fresh_database():
            with connect() as con:
                before = {r["person_id"]: dict(r) for r in con.execute("SELECT * FROM visual_identities")}
            for _ in range(3):
                session.init_db()
            with connect() as con:
                self.assertEqual({r["person_id"]: dict(r) for r in con.execute("SELECT * FROM visual_identities")}, before)

    def test_a_restored_backup_brings_the_same_face_back(self):
        with fresh_database(sample=False):
            with connect() as con:
                pid = draft(con)
                before = face(con, pid)
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                copy = Path(folder) / "copy.sqlite3"
                src = sqlite3.connect(config.DB_PATH)
                dst = sqlite3.connect(copy)
                src.backup(dst)
                src.close(); dst.close()
                with mock.patch.object(config, "DB_PATH", copy):
                    session.init_db()
                    with connect() as con:
                        self.assertEqual(face(con, pid), before)
                        self.assertEqual(face_service.verify(con, pid)["ok"], True)

    def test_the_history_and_the_portrait_are_part_of_the_stored_face(self):
        with fresh_database(sample=False), connect() as con:
            pid = draft(con)
            row = face(con, pid)
            self.assertTrue(row["portrait"].startswith("<svg"))
            self.assertEqual(len(row["integrity"]), 64)
            self.assertEqual((row["face_engine"], row["contract"], row["generator_revision"]), ("0.1.0", 1, "echo-face-gen/1"))
            self.assertTrue(json.loads(row["definition"])["body"]["path"])
            self.assertIsNotNone(row["created_at"])

    def test_the_history_cannot_be_edited_or_removed(self):
        with fresh_database(sample=False), connect() as con:
            pid = draft(con)
            with self.assertRaisesRegex(sqlite3.DatabaseError, "can only be added to"):
                con.execute("UPDATE visual_history SET detail='x' WHERE person_id=?", (pid,))
            with self.assertRaisesRegex(sqlite3.DatabaseError, "can only be added to"):
                con.execute("DELETE FROM visual_history WHERE person_id=?", (pid,))


class Safety(unittest.TestCase):
    def test_a_new_generator_revision_does_not_change_a_face_that_exists(self):
        """Generator updates change what NEW employees get. A face already made is stored in full and is never made again by start-up or by provisioning."""
        from app.face import generator
        with fresh_database():
            with connect() as con:
                before = {r["person_id"]: dict(r) for r in con.execute("SELECT * FROM visual_identities")}
                pid = draft(con, "Before Update")
                before[pid] = face(con, pid)
            changed = lambda seed, nonce: None                                       # a generator that would now make something else (here: nothing)
            with mock.patch.object(generator, "GENERATOR_REVISION", "echo-face-gen/2"), mock.patch.object(generator, "character_from", changed):
                session.init_db()
                with connect() as con:
                    face_service.ensure_all(con)
                    face_service.provision(con, pid, "proposed")
                    after = {r["person_id"]: dict(r) for r in con.execute("SELECT * FROM visual_identities")}
            self.assertEqual(after, before, "every stored face is exactly as it was")
            with connect() as con:
                self.assertEqual(face_service.verify(con, pid)["ok"], True)

    def test_the_face_engine_creates_no_employee_and_activates_nobody(self):
        with fresh_database():
            with connect() as con:
                state = lambda: ([tuple(r) for r in con.execute("SELECT id, kind, name, picture FROM people ORDER BY id")],
                                 [tuple(r) for r in con.execute("SELECT person_id, uid, lifecycle, activated_at, tools, provider FROM employees ORDER BY person_id")],
                                 con.execute("SELECT COUNT(*) FROM memory").fetchone()[0], con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])
                before = state()
                face_service.ensure_all(con)
                face_service.approve(con, "krish", "claude-krish")
                face_service.set_preferences(con, "krish", "claude-krish", {"quality": "static"})
                face_service.set_material(con, "krish", "claude-krish", "glass")
                approved_replacement(con, "claude-krish")
                self.assertEqual(state(), before, "no person, employee, picture, memory or job changed")
                self.assertTrue(all(e[2] != "active" and e[3] is None for e in before[1]), "and nobody is active")

    def test_a_person_adding_an_agent_by_the_older_route_gives_it_an_approved_face(self):
        from app.services import onboarding_service
        with fresh_database(sample=False), connect() as con:
            onboarding_service.add_agent(con, "krish", name="Quick Added", job_title="Analyst", rank="Analyst", reports_to="claude-krish")
            pid = con.execute("SELECT id FROM people WHERE name='Quick Added'").fetchone()["id"]
            self.assertEqual(face(con, pid)["status"], "approved")

    def test_the_companion_page_is_served_with_a_policy_that_allows_nothing_from_another_site(self):
        with scratch_app() as client:
            k = sign_in()
            page = k.get("/face/companion.html")
            self.assertEqual(page.status_code, 200)
            policy_header = page.headers["content-security-policy"]
            for directive in ("default-src 'self'", "script-src 'self'", "object-src 'none'", "base-uri 'none'", "frame-ancestors 'self'"):
                self.assertIn(directive, policy_header)
            connect_src = [d for d in policy_header.split(";") if d.strip().startswith("connect-src")][0]
            self.assertEqual(sorted(connect_src.split()[1:]), sorted(["'self'", "http://127.0.0.1:*", "http://localhost:*"]), "this server and a model on this computer, nothing else")
            self.assertNotIn("unsafe-eval", policy_header)
            self.assertNotRegex(policy_header.split("script-src")[1].split(";")[0], "unsafe-inline")
            self.assertEqual(page.headers["x-content-type-options"], "nosniff")
            self.assertIsNone(client.get("/api/face/portrait/claude-krish.svg").headers.get("set-cookie"))

    def test_the_companion_files_name_no_other_site_and_load_only_their_own_scripts(self):
        import re
        web = Path(__file__).resolve().parents[2] / "face-engine" / "web"
        for name in ("companion.html", "companion.js", "companion.css", "face.css", "theme.js"):
            text = (web / name).read_text(encoding="utf-8")
            found = re.findall(r"https?://[^\s\"'`)<>]+", text)
            self.assertEqual([u for u in found if not re.match(r"https?://(127\.0\.0\.1|localhost|www\.w3\.org)", u)], [], name)
        html = (web / "companion.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html), [], "no inline script")
        for src in re.findall(r'(?:src|href)="([^"]+)"', html):
            self.assertFalse(src.startswith(("http:", "https:", "//")), src)


class Changing(unittest.TestCase):
    def test_the_proposed_face_is_seen_only_by_the_administrator_until_it_is_approved(self):
        with scratch_app() as client:
            owner = sign_in()
            with connect() as con:
                org_service.create_person(con, id="mira", name="Mira Colleague", kind="human", job_title="Colleague", rank="Analyst", reports_to="krish", actor="system", register_employee=False)
                con.execute("INSERT INTO users(login,person_id,role) VALUES('mira','mira','user')")
                from app.services import account_service
                account_service.set_password(con, "mira", "mira test password")
            colleague = sign_in("mira", "mira test password")
            seen = owner.get("/api/face/identities").json()["items"]
            self.assertEqual([i["status"] for i in seen], ["proposed"])
            self.assertIn("seed", seen[0], "the administrator sees how it was made")
            self.assertEqual(colleague.get("/api/face/identities").json()["items"], [], "a colleague sees no face until it is approved")
            self.assertEqual(colleague.get("/api/face/identities/claude-krish").status_code, 404)
            self.assertEqual(colleague.get("/api/face/portrait/claude-krish.svg").status_code, 404)
            self.assertEqual(owner.get("/api/face/portrait/claude-krish.svg").status_code, 200)
            for method, path, body in (("post", "/api/face/identities/claude-krish/approve", None), ("put", "/api/face/identities/claude-krish/preferences", {"quality": "static"}),
                                       ("post", "/api/face/identities/claude-krish/material", {"material": "glass"}), ("post", "/api/face/identities/claude-krish/replacement", {"reason": "x"}),
                                       ("get", "/api/face/identities/claude-krish/history", None), ("post", "/api/face/identities/claude-krish/repair", None)):
                reply = getattr(colleague, method)(path, **({"json": body} if body is not None else {}))
                self.assertEqual(reply.status_code, 403, f"{method} {path}: {reply.text}")
            self.assertEqual(owner.post("/api/face/identities/claude-krish/approve").json()["status"], "approved")
            shown = colleague.get("/api/face/identities").json()["items"]
            self.assertEqual([i["status"] for i in shown], ["approved"])
            self.assertNotIn("seed", shown[0], "what a colleague sees is the face, not how it was made")
            self.assertEqual(colleague.get("/api/face/portrait/claude-krish.svg").status_code, 200)

    def test_approving_is_a_persons_decision_and_is_recorded(self):
        with fresh_database():
            with connect() as con:
                with self.assertRaises(Forbidden):
                    face_service.approve(con, "claude-krish", "claude-krish")
                shown = face_service.approve(con, "krish", "claude-krish")
                self.assertEqual((shown["status"], shown["approved_by"]), ("approved", "krish"))
                self.assertEqual([h["event"] for h in face_service.history(con, "claude-krish")], ["approved", "created"])
                self.assertEqual(face_service.approve(con, "krish", "claude-krish")["approved_at"], shown["approved_at"], "approving again changes nothing")

    def test_an_employee_cannot_change_its_own_face_or_anyone_elses(self):
        with fresh_database():
            with connect() as con:
                for call in (lambda: face_service.approve(con, "claude-krish", "claude-krish"), lambda: face_service.set_material(con, "claude-krish", "claude-krish", "glass"),
                             lambda: face_service.request_replacement(con, "claude-krish", "claude-krish", "I want a new one"), lambda: face_service.set_preferences(con, "claude-krish", "claude-krish", {"quality": "static"})):
                    with self.assertRaises(Forbidden):
                        call()

    def test_a_replacement_needs_a_reason_an_approval_and_uses_it_up(self):
        with fresh_database():
            with connect() as con:
                face_service.approve(con, "krish", "claude-krish")
                old = face(con, "claude-krish")
                with self.assertRaises(Invalid):
                    face_service.request_replacement(con, "krish", "claude-krish", "  ")
                a = face_service.request_replacement(con, "krish", "claude-krish", "A different look")
                with self.assertRaisesRegex(Invalid, "not been approved"):
                    face_service.replace(con, "krish", "claude-krish", a["id"])
                self.assertEqual(face(con, "claude-krish"), old, "an unapproved request changed nothing")
                approval_service.decide(con, a["id"], "approve", "yes", "krish")
                new = face_service.replace(con, "krish", "claude-krish", a["id"])
                self.assertEqual(new["revision"], 2)
                self.assertNotEqual(new["definition"], json.loads(old["definition"]))
                self.assertTrue(new["family"] != old["family"] or face_service.generator.delta_e(new["body_color"], old["body_color"]) >= 25, "the new face does not look like the old one")
                with self.assertRaises((Invalid, Conflict)):
                    face_service.replace(con, "krish", "claude-krish", a["id"])
                history = face_service.history(con, "claude-krish")
                self.assertEqual([h["event"] for h in history], ["replaced", "approved", "created"])
                self.assertEqual(history[0]["before"]["definition"], old["definition"], "the old face is kept in the history")
                self.assertEqual(face_service.verify(con, "claude-krish")["ok"], True)

    def test_an_approval_is_for_one_employee_and_one_face(self):
        with fresh_database(sample=False):
            with connect() as con:
                a_id, b_id = draft(con, "Ann A"), draft(con, "Bea B")
                ok = approved_replacement(con, a_id)
                with self.assertRaisesRegex(Invalid, "specific target"):
                    face_service.replace(con, "krish", b_id, ok)
                face_service.replace(con, "krish", a_id, ok)
                again = face_service.request_replacement(con, "krish", a_id, "again")
                approval_service.decide(con, again["id"], "approve", "", "krish")
                stale = ok
                with self.assertRaises((Invalid, Conflict)):
                    face_service.replace(con, "krish", a_id, stale)

    def test_a_declined_replacement_changes_nothing(self):
        with fresh_database(sample=False):
            with connect() as con:
                pid = draft(con)
                before = face(con, pid)
                a = face_service.request_replacement(con, "krish", pid, "no thanks")
                approval_service.decide(con, a["id"], "decline", "", "krish")
                with self.assertRaises(Invalid):
                    face_service.replace(con, "krish", pid, a["id"])
                self.assertEqual(face(con, pid), before)

    def test_ordinary_settings_cannot_change_the_face(self):
        with fresh_database(sample=False):
            with connect() as con:
                pid = draft(con)
                before = face(con, pid)
                for field in ("definition", "seed", "body_color", "eye_color", "family", "regenerate", "replace", "nonce", "signature"):
                    with self.assertRaisesRegex(Invalid, "do not exist"):
                        face_service.set_preferences(con, "krish", pid, {field: "x"})
                self.assertEqual(face(con, pid), before)
                updated = face_service.set_preferences(con, "krish", pid, {"quality": "power-efficient", "video": "off", "reduced_motion": "on", "provider": "static-portrait", "auto_resource": False})
                self.assertEqual(updated, {"provider": "static-portrait", "video": "off", "quality": "power-efficient", "reduced_motion": "on", "auto_resource": False})
                self.assertEqual(face(con, pid), before, "how a face is shown is not which face it is")
                with self.assertRaisesRegex(Invalid, "not a choice for quality"):
                    face_service.set_preferences(con, "krish", pid, {"quality": "ultra"})
                with self.assertRaises(Invalid):
                    face_service.set_preferences(con, "krish", pid, {"auto_resource": "yes"})

    def test_audio2face_is_prepared_and_refused_with_its_real_reason(self):
        with fresh_database(sample=False):
            with connect() as con:
                pid = draft(con)
                with self.assertRaisesRegex(Invalid, "NVIDIA GPU computing resource"):
                    face_service.set_preferences(con, "krish", pid, {"provider": "audio2face"})
        self.assertEqual([p["id"] for p in face_service.PROVIDERS if not p["available"]], ["audio2face"])

    def test_the_material_can_change_but_it_is_the_same_face(self):
        with fresh_database(sample=False):
            with connect() as con:
                pid = draft(con)
                before = face(con, pid)
                with self.assertRaises(Invalid):
                    face_service.set_material(con, "krish", pid, "chrome")
                changed = face_service.set_material(con, "krish", pid, "glass")
                after = face(con, pid)
                self.assertEqual((after["definition"], after["body_color"], after["eye_color"], after["seed"], after["revision"]), (before["definition"], before["body_color"], before["eye_color"], before["seed"], before["revision"]))
                self.assertEqual(changed["material"], "glass")
                self.assertNotEqual(after["integrity"], before["integrity"])
                self.assertEqual(face_service.verify(con, pid)["ok"], True)
                self.assertEqual(face_service.history(con, pid)[0]["event"], "material_changed")


class Recovery(unittest.TestCase):
    def hurt(self, con, pid, sql, *args):
        con.execute(sql, args)
        return face_service.verify(con, pid)

    def test_a_missing_portrait_is_redrawn_and_it_is_the_same_face(self):
        with fresh_database(sample=False), connect() as con:
            pid = draft(con)
            before = face(con, pid)
            self.assertFalse(self.hurt(con, pid, "UPDATE visual_identities SET portrait='' WHERE person_id=?", pid)["ok"])
            repaired = face_service.repair(con, "krish", pid)
            self.assertEqual((repaired["ok"], repaired["repaired"]), (True, True))
            self.assertEqual(face(con, pid)["portrait"], before["portrait"])
            self.assertEqual(face(con, pid)["definition"], before["definition"])

    def test_a_damaged_definition_is_made_again_from_its_seed_and_matches(self):
        with fresh_database(sample=False), connect() as con:
            pid = draft(con)
            before = face(con, pid)
            self.assertFalse(self.hurt(con, pid, "UPDATE visual_identities SET definition='{broken' WHERE person_id=?", pid)["ok"])
            repaired = face_service.repair(con, "krish", pid)
            self.assertTrue(repaired["repaired"], repaired)
            self.assertEqual(face(con, pid)["definition"], before["definition"])

    def test_a_face_that_was_altered_is_not_quietly_accepted(self):
        with fresh_database(sample=False), connect() as con:
            pid = draft(con)
            con.execute("UPDATE visual_identities SET generator_revision='someone-elses' WHERE person_id=?", (pid,))
            self.hurt(con, pid, "UPDATE visual_identities SET body_color='#123456', portrait='' WHERE person_id=?", pid)
            outcome = face_service.repair(con, "krish", pid)
            self.assertFalse(outcome["ok"])
            self.assertFalse(outcome["repaired"])
            self.assertTrue(any("fingerprint" in p for p in outcome["problems"]), outcome["problems"])
            self.assertTrue(any("backup" in p for p in outcome["problems"]))
            self.assertEqual(face(con, pid)["body_color"], "#123456", "nothing was rewritten")

    def test_verify_names_every_problem(self):
        with fresh_database(sample=False), connect() as con:
            pid = draft(con)
            for sql, expect in (("UPDATE visual_identities SET body_color='red' WHERE person_id=?", "body colour"), ("UPDATE visual_identities SET eye_color='#FFF' WHERE person_id=?", "eye colour")):
                con.execute(sql, (pid,))
                self.assertTrue(any(expect in p for p in face_service.verify(con, pid)["problems"]), expect)
                face_service.repair(con, "krish", pid)
            con.execute("DELETE FROM visual_prefs WHERE person_id=?", (pid,))
            self.assertEqual(face_service.preferences(con, pid)["quality"], "automatic", "a missing settings row means the defaults, not an error")
            face_service.ensure_all(con)
            self.assertIsNotNone(con.execute("SELECT 1 FROM visual_prefs WHERE person_id=?", (pid,)).fetchone(), "start-up puts it back")


class OverHttp(unittest.TestCase):
    def test_the_routes_and_who_may_use_them(self):
        with scratch_app() as client:
            k = sign_in()
            with connect() as con:
                pid = draft(con, "Http Test")
            self.assertEqual(k.get("/api/face/providers").json()["upstream"]["version"], "0.5.2")
            self.assertEqual(k.get(f"/api/face/identities/{pid}").json()["status"], "approved")
            svg = k.get(f"/api/face/portrait/{pid}.svg")
            self.assertEqual((svg.status_code, svg.headers["content-type"], svg.headers["x-content-type-options"]), (200, "image/svg+xml", "nosniff"))
            self.assertIn("sandbox", svg.headers["content-security-policy"])
            self.assertEqual(k.get("/api/face/portrait/nobody.svg").status_code, 404)
            self.assertEqual(k.get("/api/face/portrait/..%2F..%2Fetc%2Fpasswd.svg").status_code, 404)
            self.assertEqual(k.put(f"/api/face/identities/{pid}/preferences", json={"quality": "static"}).json()["quality"], "static")
            self.assertEqual(k.put(f"/api/face/identities/{pid}/preferences", json={"definition": {}}).status_code, 422)
            self.assertEqual(k.get(f"/api/face/identities/{pid}/verify").json(), {"ok": True, "problems": []})
            anonymous = type(k)(k.app)
            for method, path in (("get", "/api/face/identities"), ("get", f"/api/face/portrait/{pid}.svg"), ("put", f"/api/face/identities/{pid}/preferences"), ("post", f"/api/face/identities/{pid}/replace")):
                self.assertEqual(getattr(anonymous, method)(path).status_code, 401, path)

    def test_the_static_files_are_served_with_the_right_types(self):
        with scratch_app() as client:
            k = sign_in()
            for path, kind in (("/face/engine/index.js", "javascript"), ("/face/vendor/open-bot-avatar/dom/index.js", "javascript"), ("/face/vendor/open-bot-avatar/LICENSE", "")):
                r = k.get(path)
                self.assertEqual(r.status_code, 200, path)
                self.assertIn(kind, r.headers["content-type"], path)
            self.assertEqual(k.get("/face/../backend/app/main.py").status_code, 404)


if __name__ == "__main__":
    unittest.main()
