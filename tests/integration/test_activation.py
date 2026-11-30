"""Gate D (Security and Isolation): ECHO_ALLOW_ACTIVATION is enforced at every place an AI employee could act, not only at the lifecycle step.

The test run turns activation on (helpers.py) so employees can be made to work on scratch databases. Each test here turns it off again for the part that matters, which is
what production does: an employee who is Active in the database (an older database, a restore, a direct edit) still does nothing, in every entry point.
Everything is a scratch database; no model, device, mailbox or account is contacted.
"""
import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient
from helpers import connect, fresh_database, make_working

from app import background, intelligence
from app.core import config
from app.core.errors import Conflict, Forbidden
from app.main import app
from app.services import (call_service, chat_service, delegation_service, device_service, employee_service, harness_service, inference_service, job_service, meeting_service,
                          scheduler_service)

OFF = {"ECHO_ALLOW_ACTIVATION": "0"}
FIXTURE = "Fixture Ana"


def worker(con, name="Ana Lyst", **extra):
    """An employee the database holds as Active, with a model and a provider, the way an older database or a restore could."""
    pid = employee_service.create_draft(con, "krish", {"name": name, "job_title": "Analyst", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["Analyse."],
                                                         "provider": "mock", "model_id": "claude-haiku-5-5", "tools": ["send_message", "read_knowledge"], **extra})["id"]
    make_working(con, pid)
    return pid


class Default(unittest.TestCase):
    def test_activation_is_off_unless_it_is_explicitly_switched_on(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("ECHO_ALLOW_ACTIVATION", None)
            self.assertFalse(config.activation_enabled())
        for value in ("0", "", "true", "yes", "2"):
            with mock.patch.dict(os.environ, {"ECHO_ALLOW_ACTIVATION": value}):
                self.assertFalse(config.activation_enabled(), value)                                 # only the exact value 1 turns it on
        with mock.patch.dict(os.environ, {"ECHO_ALLOW_ACTIVATION": "1"}):
            self.assertTrue(config.activation_enabled())


class EveryEntryPoint(unittest.TestCase):
    def test_an_active_employee_does_nothing_while_activation_is_off(self):
        with fresh_database(sample=False), connect() as con:
            pid = worker(con)
            running = job_service.enqueue(con, employee_id=pid, channel="execution", kind="synthetic", created_by="krish", title="running before")
            leased = job_service.claim(con, "w1", kinds=("synthetic",))
            self.assertEqual(leased["id"], running["id"])
            queued = job_service.enqueue(con, employee_id=pid, channel="execution", kind="synthetic", created_by="krish", title="queued before")
            con.commit()
            with mock.patch.dict(os.environ, OFF):
                for what, call in {
                    "queue work": lambda: job_service.enqueue(con, employee_id=pid, channel="execution", kind="synthetic", created_by="krish"),
                    "be delegated to": lambda: delegation_service.delegate(con, "krish", pid, "Do the analysis"),
                    "be placed on a computer": lambda: scheduler_service.place(con, pid),
                    "have a queued job assigned": lambda: scheduler_service.assign(con, queued["id"]),
                    "use a tool": lambda: harness_service.authorize(con, pid, "send_message"),
                    "call a model": lambda: inference_service.invoke(con, pid, "hello"),
                }.items():
                    with self.assertRaises(Forbidden, msg=what) as e:
                        call()
                    self.assertIn("switched off", str(e.exception), what)                            # the refusal names the real reason
                self.assertIsNone(job_service.claim(con, "w2"))                                      # nothing is handed to a worker
                self.assertIsNone(device_service.bridge_claim(con, {"resource": {"id": "any", "work_kinds": ["inference"]}, "scopes": ["work:claim"]}))      # nor to a paired device
                self.assertEqual(con.execute("SELECT state FROM jobs WHERE id=?", (queued["id"],)).fetchone()[0], "queued")      # still waiting, untouched, not cancelled
                with self.assertRaises(Conflict):
                    job_service.heartbeat(con, leased["id"], leased["lease_token"])                  # a worker that already holds a lease loses it at its next report
                self.assertEqual(job_service.get(con, leased["id"])["error_code"], "revoked")
                self.assertEqual(job_service.get(con, leased["id"])["state"], "cancelled")
                chat_service.post(con, "board:krish", "krish", "People can still talk.")            # a person is not run by Echo and is not affected
            with mock.patch.dict(os.environ, {"ECHO_ALLOW_ACTIVATION": "1"}):                         # and when the owner switches it on, the employee can work again
                self.assertEqual(job_service.claim(con, "w3")["id"], queued["id"])

    def test_voice_and_the_model_backend_are_closed_too(self):
        class Brain(intelligence.NotConnected):
            heard: list = []

            def status(self):
                return {"connected": True, "note": "a test brain"}

            def on_meeting_event(self, con, meeting, event):
                Brain.heard.append(event)

        with fresh_database(sample=False), connect() as con:
            make_working(con, "claude-krish")
            call = call_service.start(con, "board:krish", "krish")
            mid = call["meeting_id"]
            call_service.agent_state(con, call["id"], "claude-krish", "joined")
            previous = intelligence.get_backend()
            intelligence.set_backend(Brain())
            try:
                woke = meeting_service.add_segment(con, mid, "krish", "Claude Krish, what is the status?")
                self.assertEqual(woke["woke"], ["claude-krish"])                                     # with activation on it is woken
                turn = meeting_service.state(con, mid, "krish")["turn"]
                with mock.patch.dict(os.environ, OFF):
                    self.assertFalse(intelligence.get_backend().status()["connected"])               # a connected model is not reached
                    self.assertIn("switched off", intelligence.get_backend().status()["note"])
                    before = len(Brain.heard)
                    self.assertEqual(meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you still there?")["woke"], [])
                    self.assertEqual(meeting_service.attention(con, mid, "krish", "claude-krish")["requested"], False)
                    spoken = meeting_service.agent_speak(con, mid, "claude-krish", "I will answer anyway.", turn + 1)
                    self.assertEqual([(a["do"], a["reason"]) for a in spoken], [("drop", "not active")])      # it cannot speak
                    self.assertEqual(len(Brain.heard), before)                                       # and nothing was sent to the backend
                    self.assertEqual([e for e in meeting_service.events(mid)["events"] if e["text"] == "I will answer anyway."], [])
            finally:
                intelligence.set_backend(previous)

    def test_an_employee_speaking_when_activation_is_switched_off_is_cut_off(self):
        with fresh_database(sample=False), connect() as con:
            make_working(con, "claude-krish")
            call = call_service.start(con, "board:krish", "krish")
            mid = call["meeting_id"]
            call_service.agent_state(con, call["id"], "claude-krish", "joined")
            turn = meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you there?")
            said = meeting_service.agent_speak(con, mid, "claude-krish", "Yes, I am here.", meeting_service.state(con, mid, "krish")["turn"])
            self.assertEqual(said[0]["do"], "speak")
            with mock.patch.dict(os.environ, OFF):
                state = meeting_service.state(con, mid, "krish")
                self.assertIsNone(state["speaker"])                                                  # the floor is free again
                cut = [e for e in meeting_service.events(mid)["events"] if e["type"] == "cancel"]
                self.assertTrue(cut and cut[-1]["agent"] == "claude-krish")
            self.assertIsNotNone(turn)

    def test_a_draft_does_nothing_even_when_activation_is_on(self):
        with fresh_database(sample=False), connect() as con:
            pid = employee_service.create_draft(con, "krish", {"name": "Dee Raft", "job_title": "Analyst", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["x"],
                                                                "provider": "mock", "model_id": "claude-haiku-5-5", "tools": ["send_message"]})["id"]
            for call in (lambda: job_service.enqueue(con, employee_id=pid, channel="execution", kind="synthetic", created_by="krish"),
                         lambda: delegation_service.delegate(con, "krish", pid, "Do it"),
                         lambda: scheduler_service.place(con, pid),
                         lambda: harness_service.authorize(con, pid, "send_message"),
                         lambda: inference_service.invoke(con, pid, "hello"),
                         lambda: chat_service.create_group(con, "krish", "Team", [pid])):
                with self.assertRaises(Forbidden):
                    call()
            self.assertIsNone(job_service.claim(con, "w1"))
            call = call_service.start(con, "board:krish", "krish")
            with self.assertRaises(Forbidden):
                call_service.invite(con, call["id"], "krish", pid)

    def test_a_worker_that_died_while_activation_was_off_is_settled_not_put_back_in_the_queue(self):
        with fresh_database(sample=False), connect() as con:
            pid = worker(con)
            plain = job_service.enqueue(con, employee_id=pid, channel="execution", kind="synthetic", created_by="krish")
            effect = job_service.enqueue(con, employee_id=pid, channel="execution", kind="synthetic", created_by="krish", external_effect=True)
            for _ in range(2):
                self.assertIsNotNone(job_service.claim(con, "dead-worker"))
            con.execute("UPDATE jobs SET lease_expires_at='2020-01-01T00:00:00Z' WHERE state='running'")
            con.commit()
            with mock.patch.dict(os.environ, OFF):
                job_service.reap(con)
            self.assertEqual(job_service.get(con, plain["id"])["state"], "cancelled")                # not requeued: nothing may run it now
            self.assertEqual(job_service.get(con, plain["id"])["error_code"], "revoked")
            self.assertEqual(job_service.get(con, effect["id"])["state"], "uncertain")               # it may have changed something outside Echo: a person reconciles it

    def test_startup_recovery_applies_the_same_rule(self):
        with fresh_database(sample=False):
            with connect() as con:
                pid = worker(con)
                job = job_service.enqueue(con, employee_id=pid, channel="execution", kind="synthetic", created_by="krish")
                job_service.claim(con, "dead-worker")
                con.execute("UPDATE jobs SET lease_expires_at='2020-01-01T00:00:00Z' WHERE state='running'")
            with mock.patch.dict(os.environ, OFF), TestClient(app):                                  # the server starts with activation off
                pass
            with connect() as con:
                self.assertEqual((job_service.get(con, job["id"])["state"], job_service.get(con, job["id"])["error_code"]), ("cancelled", "revoked"))

    def test_the_background_worker_does_not_resume_work_while_activation_is_off(self):
        with fresh_database(sample=False):
            with connect() as con:
                pid = worker(con)
                job_service.enqueue(con, employee_id=pid, channel="execution", kind="synthetic", created_by="krish")
                job_service.claim(con, "w1")
                con.execute("UPDATE jobs SET lease_expires_at='2020-01-01T00:00:00Z' WHERE state='running'")
            with mock.patch.dict(os.environ, OFF):
                result = background.run_once()
            self.assertNotIn("[jobs]", result["error"])
            with connect() as con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('queued','running')").fetchone()[0], 0)


class Fixtures(unittest.TestCase):
    def test_a_fixture_runs_only_reference_work_and_reference_work_runs_only_for_a_fixture(self):
        with fresh_database(sample=False), connect() as con:
            fixture = worker(con, FIXTURE)
            real = worker(con, "Ana Lyst")
            self.assertTrue(employee_service.get(con, fixture)["fixture"])
            self.assertFalse(employee_service.get(con, real)["fixture"])
            self.assertEqual(fixture, "fixture-ana")
            ok = job_service.enqueue(con, employee_id=fixture, channel="execution", kind="reference.echo", created_by="krish")
            self.assertEqual(ok["state"], "queued")
            with self.assertRaises(Forbidden):
                job_service.enqueue(con, employee_id=real, channel="execution", kind="reference.echo", created_by="krish")        # a simulated worker cannot stand in for a real employee
            with self.assertRaises(Forbidden):
                job_service.enqueue(con, employee_id=fixture, channel="execution", kind="inference", created_by="krish")          # and a fixture cannot be given real work
            with self.assertRaises(Forbidden):
                delegation_service.delegate(con, "krish", fixture, "Do real work")

    def test_a_fixture_cannot_work_when_activation_is_off_either(self):
        with fresh_database(sample=False), connect() as con:
            fixture = worker(con, FIXTURE)
            with mock.patch.dict(os.environ, OFF):
                with self.assertRaises(Forbidden):
                    job_service.enqueue(con, employee_id=fixture, channel="execution", kind="reference.echo", created_by="krish")
                self.assertIsNone(job_service.claim(con, "w1"))


if __name__ == "__main__":
    unittest.main()
