"""Gates C and D (Concurrent Execution; Security and Isolation): the emergency stop does exactly what it says, across channels, jobs, devices, the model backend and a restart.

Scratch databases only. The "worker" is a function call, the device is a simulated phone that was paired through the real pairing steps, and the model backend is a test double.
"""
import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient
from helpers import PASSWORD, connect, fresh_database, make_working

from app import intelligence
from app.core import config
from app.core.errors import Conflict, Failure, Forbidden, Invalid
from app.main import app
from app.services import (account_service, call_service, channel_service, chat_service, delegation_service, device_service, employee_service, inference_service, job_service,
                          meeting_service)


def worker(con, name):
    pid = employee_service.create_draft(con, "krish", {"name": name, "job_title": "Analyst", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["Analyse."],
                                                         "provider": "mock", "model_id": "claude-haiku-5-5", "tools": ["send_message"]})["id"]
    make_working(con, pid)
    return pid


def job(con, pid, **kw):
    return job_service.enqueue(con, employee_id=pid, channel=kw.pop("channel", "execution"), kind=kw.pop("kind", "synthetic"), created_by="krish", **kw)


def paired_device(con):
    invite = device_service.create_invite(con, "krish")
    out = device_service.pair(con, invite["code"], "100.64.0.9", {"name": "Test phone", "kind": "iphone", "simulated": True}, {"ram_mb": 8000, "runtimes": ["mlx"]})
    device_service.approve(con, "krish", out["pairing_id"])
    return device_service.collect_credential(con, out["pairing_id"], out["claim_secret"])


class Semantics(unittest.TestCase):
    def test_running_work_is_cancelled_uncertain_work_is_listed_and_queued_work_is_held(self):
        with fresh_database(sample=False), connect() as con:
            ana = worker(con, "Ana Lyst")
            plain, risky = job(con, ana, title="plain"), job(con, ana, title="risky", external_effect=True)
            a, b = job_service.claim(con, "w1"), job_service.claim(con, "w1")
            queued, later = job(con, ana, title="queued"), job(con, ana, title="later", not_before="2099-01-01T00:00:00Z")
            out = channel_service.emergency_stop(con, "krish")
            self.assertEqual((out["cancelled"], out["uncertain"], out["held"]), (1, [job_service.get(con, risky["id"])["key"]], 2))
            self.assertEqual(out["ended"], 2)
            self.assertEqual(len(out["not_stopped"]), 1)                                              # it says what it could not stop
            self.assertEqual(job_service.get(con, plain["id"])["state"], "cancelled")
            self.assertEqual(job_service.get(con, risky["id"])["state"], "uncertain")                 # not "cancelled": it may have changed something outside Echo
            self.assertEqual(job_service.get(con, risky["id"])["error_code"], "emergency_stop_outcome_unknown")
            self.assertEqual({job_service.get(con, j["id"])["state"] for j in (queued, later)}, {"queued"})       # held, not destroyed
            for lease in (a, b):
                with self.assertRaises(Conflict):
                    job_service.complete(con, lease["id"], lease["lease_token"], {})                  # a worker still running cannot hand in a result
            self.assertIsNone(job_service.claim(con, "w2"))
            with self.assertRaises(Forbidden):
                job(con, ana)
            with self.assertRaises(Forbidden):
                delegation_service.delegate(con, "krish", ana, "Do something")
            with self.assertRaises(Forbidden):
                inference_service.invoke(con, ana, "hello")
            self.assertEqual(employee_service.work_blocker(con, ana).split(",")[0], "The emergency stop is on")

    def test_resuming_is_explicit_and_says_what_happens_to_the_held_work(self):
        with fresh_database(sample=False), connect() as con:
            ana = worker(con, "Ana Lyst")
            kept, dropped = job(con, ana), job(con, ana)
            channel_service.emergency_stop(con, "krish")
            with self.assertRaises(Forbidden):
                channel_service.clear_emergency_stop(con, ana)                                        # an employee cannot resume itself
            with self.assertRaises(Invalid) as e:
                channel_service.clear_emergency_stop(con, "krish")                                    # it does not guess
            self.assertIn("release", str(e.exception))
            self.assertTrue(job_service.stopped(con))
            out = channel_service.clear_emergency_stop(con, "krish", held="cancel")
            self.assertEqual((out["stopped"], out["held_cancelled"]), (False, 2))
            self.assertEqual({job_service.get(con, j["id"])["state"] for j in (kept, dropped)}, {"cancelled"})
            self.assertEqual(job_service.get(con, kept["id"])["error_code"], "cancelled_at_resume")
            fresh = job(con, ana)
            self.assertEqual(job_service.claim(con, "w3")["id"], fresh["id"])                         # and then work runs again
            channel_service.emergency_stop(con, "krish")
            self.assertEqual(channel_service.clear_emergency_stop(con, "krish", held="release")["held_released"], 0)      # nothing queued after the first claim: nothing to release

    def test_released_work_runs_again(self):
        with fresh_database(sample=False), connect() as con:
            ana = worker(con, "Ana Lyst")
            held = job(con, ana)
            channel_service.emergency_stop(con, "krish")
            channel_service.clear_emergency_stop(con, "krish", held="release")
            self.assertEqual(job_service.claim(con, "w")["id"], held["id"])

    def test_stopping_one_employee_cuts_only_their_voice_and_work(self):
        with fresh_database(sample=False), connect() as con:
            make_working(con, "claude-krish")
            ana = worker(con, "Ana Lyst")
            call = call_service.start(con, "board:krish", "krish")
            mid = call["meeting_id"]
            call_service.agent_state(con, call["id"], "claude-krish", "joined")
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you there?")
            meeting_service.agent_speak(con, mid, "claude-krish", "Yes, I am here.", meeting_service.state(con, mid, "krish")["turn"])
            self.assertEqual(meeting_service.state(con, mid, "krish")["speaker"], "claude-krish")
            job(con, ana)
            out = channel_service.emergency_stop(con, "krish", "claude-krish")
            self.assertEqual(out["speakers_cut_off"], ["claude-krish"])
            self.assertIsNone(meeting_service.state(con, mid, "krish")["speaker"])
            self.assertEqual(job_service.claim(con, "w")["employee_id"], ana)                         # someone else's work carries on
            self.assertEqual(out["devices_suspended"], 0)


class Everywhere(unittest.TestCase):
    def test_voice_text_and_the_model_backend_all_stop_and_come_back_on_resume(self):
        class Brain(intelligence.NotConnected):
            heard: list = []

            def status(self):
                return {"connected": True, "note": "test brain"}

            def on_meeting_event(self, con, meeting, event):
                Brain.heard.append(event["type"])

            def on_message(self, con, conversation_id, message):
                Brain.heard.append("message")

        with fresh_database(sample=False), connect() as con:
            make_working(con, "claude-krish")
            call = call_service.start(con, "board:krish", "krish")
            mid = call["meeting_id"]
            call_service.agent_state(con, call["id"], "claude-krish", "joined")
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you there?")
            turn = meeting_service.state(con, mid, "krish")["turn"]
            speak = meeting_service.agent_speak(con, mid, "claude-krish", "Yes, I am here.", turn)
            self.assertEqual(speak[0]["do"], "speak")
            previous = intelligence.get_backend()
            intelligence.set_backend(Brain())
            try:
                self.assertTrue(intelligence.get_backend().status()["connected"])
                out = channel_service.emergency_stop(con, "krish")
                con.commit()
                self.assertEqual(out["speakers_cut_off"], ["claude-krish"])                           # whoever was speaking is cut off at once
                self.assertIsNone(meeting_service.state(con, mid, "krish")["speaker"])
                self.assertFalse(intelligence.get_backend().status()["connected"])                    # the backend is not reached
                self.assertIn("emergency stop", intelligence.get_backend().status()["note"])
                Brain.heard.clear()
                self.assertEqual(meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you still there?")["woke"], [])
                late = meeting_service.agent_speak(con, mid, "claude-krish", "More.", meeting_service.state(con, mid, "krish")["turn"])
                self.assertEqual([a["do"] for a in late], ["drop"])                                   # voice: nothing is said
                self.assertEqual(Brain.heard, [])                                                     # text and voice: the backend heard nothing
                chat_service.post(con, "board:krish", "krish", "I can still write.")                  # a person's own text is not blocked
                channel_service.clear_emergency_stop(con, "krish", held="release")
                con.commit()
                self.assertTrue(intelligence.get_backend().status()["connected"])
                self.assertEqual(meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you back?")["woke"], ["claude-krish"])
            finally:
                intelligence.set_backend(previous)

    def test_a_device_may_report_in_but_takes_and_reports_no_work_until_resume(self):
        with fresh_database(sample=False):
            with connect() as con:
                ana = worker(con, "Ana Lyst")
                cred = paired_device(con)
                rid = device_service.authenticate(con, "Bearer " + cred["token"])["resource"]["id"]
                con.execute("UPDATE employees SET resources=? WHERE person_id=?", (f'["{rid}"]', ana))
                job(con, ana, kind="inference")
            header = {"Authorization": "Bearer " + cred["token"]}
            with TestClient(app) as client:
                self.assertEqual(client.post("/api/device/v1/heartbeat", json={}, headers=header).json()["stopped"], False)
                with connect() as con:
                    self.assertEqual(channel_service.emergency_stop(con, "krish")["devices_suspended"], 1)
                beat = client.post("/api/device/v1/heartbeat", json={"load": 1}, headers=header)
                self.assertEqual((beat.status_code, beat.json()["stopped"]), (200, True))             # it can still say it is there, and it is told to stop
                for path in ("/api/device/v1/work/claim",):
                    reply = client.post(path, headers=header)
                    self.assertEqual((reply.status_code, reply.json()["code"]), (423, "emergency_stop"))
                reply = client.post("/api/device/v1/work/1/complete", json={"lease_token": "x"}, headers=header)
                self.assertEqual((reply.status_code, reply.json()["code"]), (423, "emergency_stop"))   # and it cannot hand in a result, with a stale or any lease
                with connect() as con:
                    channel_service.clear_emergency_stop(con, "krish", held="release")
                self.assertEqual(client.post("/api/device/v1/work/claim", headers=header).status_code, 200)      # restored without pairing again

    def test_a_revoked_device_stays_revoked_through_stop_and_resume(self):
        with fresh_database(sample=False), connect() as con:
            cred = paired_device(con)
            rid = device_service.authenticate(con, "Bearer " + cred["token"])["resource"]["id"]
            device_service.revoke(con, "krish", rid)
            channel_service.emergency_stop(con, "krish")
            channel_service.clear_emergency_stop(con, "krish", held="release")
            with self.assertRaises(Failure):
                device_service.authenticate(con, "Bearer " + cred["token"])


class Restart(unittest.TestCase):
    def test_a_restart_does_not_clear_the_stop_and_the_administrator_can_still_resume(self):
        with fresh_database(sample=False):
            with connect() as con:
                account_service.set_password(con, "krish", PASSWORD)
                ana = worker(con, "Ana Lyst")
                job(con, ana)
                channel_service.emergency_stop(con, "krish")
            with TestClient(app) as first:                                                            # the server starts: this is a restart with the stop engaged
                pass
            with TestClient(app) as client:                                                           # and again
                self.assertEqual(client.post("/api/login", json={"login": "krish", "password": PASSWORD}).status_code, 200)         # sign-in works
                with connect() as con:
                    self.assertTrue(job_service.stopped(con))
                    self.assertIsNone(job_service.claim(con, "w"))
                admin = client.get("/api/admin/overview")
                self.assertEqual(admin.status_code, 200)                                              # administration is reachable
                self.assertTrue(admin.json()["jobs"]["stopped"])
                no_choice = client.post("/api/controls/emergency-stop", json={"clear": True})
                self.assertEqual(no_choice.status_code, 422)                                          # the resume asks what to do with the held work
                with connect() as con:
                    self.assertTrue(job_service.stopped(con))
                done = client.post("/api/controls/emergency-stop", json={"clear": True, "held": "release"})
                self.assertEqual((done.status_code, done.json()["stopped"]), (200, False))
                with connect() as con:
                    self.assertIsNotNone(job_service.claim(con, "w"))
            self.assertIsNotNone(first)

    def test_the_health_check_says_the_stop_is_engaged(self):
        from app import ops
        with fresh_database(sample=False), connect() as con:
            channel_service.emergency_stop(con, "krish")
            check = [c for c in ops.health(con)["checks"] if c["name"] == "Emergency stop"][0]
            self.assertEqual((check["ok"], check["detail"]), (False, "Execution is stopped."))


if __name__ == "__main__":
    unittest.main()
