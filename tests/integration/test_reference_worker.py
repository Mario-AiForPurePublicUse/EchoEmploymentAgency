"""Gate C (Concurrent Execution): a real worker process and a real server process, over the real device bridge, on a scratch database.

Not simulations of calls: the server is uvicorn in its own process, each worker is its own process using only a device credential and HTTP. The jobs are synthetic. Where a
process is killed it is killed with SIGKILL (on Windows, TerminateProcess), and what Echo does about it is what the assertions check.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (scratch ECHO_DB and ECHO_BACKUP_DIR)

from app.core import config
from app.core.errors import Failure
from app.db import session
from app.db.session import connect
from app.services import device_service, employee_service, job_service
from app.workers.reference_worker import Link

BACKEND = Path(__file__).resolve().parents[2] / "backend"
OLD = "2020-01-01T00:00:00Z"
KINDS = ["reference.echo", "reference.slow", "reference.effect", "reference.fail"]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait(test, predicate, seconds=25.0, what="the condition"):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.05)
    test.fail(f"timed out waiting for {what}")


class Cluster(unittest.TestCase):
    """One server process for the class, a fixture employee, and helpers to make devices and start workers."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.db = Path(cls.tmp.name) / "cluster.sqlite3"
        cls.patch = mock.patch.object(config, "DB_PATH", cls.db)
        cls.patch.start()
        with mock.patch.dict(os.environ, {"ECHO_SAMPLE": "0"}):
            session.init_db()
        with connect() as con:
            cls.employee = employee_service.create_draft(con, "krish", {"name": "Fixture Ana", "job_title": "Reference worker", "rank": "Analyst", "reports_to": "claude-krish",
                                                                        "responsibilities": ["Run reference jobs."], "tools": ["send_message"]})["id"]
            helpers.make_working(con, cls.employee)
        cls.port = free_port()
        cls.url = f"http://127.0.0.1:{cls.port}"
        env = {**os.environ, "ECHO_DB": str(cls.db), "ECHO_WORKER": "0", "ECHO_ALLOW_ACTIVATION": "1", "ECHO_BACKUP_DIR": str(Path(cls.tmp.name) / "b"), "PYTHONUTF8": "1"}
        cls.server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(cls.port), "--log-level", "warning"],
                                      cwd=BACKEND, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        end = time.monotonic() + 25
        while time.monotonic() < end:
            try:
                urllib.request.urlopen(cls.url + "/api/health", timeout=1).read()
                break
            except OSError:
                if cls.server.poll() is not None:
                    raise RuntimeError("the test server did not start: " + cls.server.stdout.read())
                time.sleep(0.1)
        else:
            raise RuntimeError("the test server did not answer /api/health")
        cls.procs: list[subprocess.Popen] = []

    @classmethod
    def tearDownClass(cls):
        for p in cls.procs:
            if p.poll() is None:
                p.kill()
        cls.server.kill()
        cls.server.wait()
        cls.server.stdout.close()
        cls.patch.stop()
        cls.tmp.cleanup()

    # -- helpers ---------------------------------------------------------------------------------------------------
    def device(self, kinds=None, scopes=None, listed=True) -> tuple[str, str]:
        """A simulated phone, paired through the real steps and approved for `kinds`. `listed` puts it on the fixture employee's list of resources."""
        with connect() as con:
            invite = device_service.create_invite(con, "krish")
            out = device_service.pair(con, invite["code"], "100.64.0.9", {"name": f"Phone {time.monotonic_ns()}", "kind": "iphone", "simulated": True}, {"ram_mb": 8000, "runtimes": ["mlx"], "concurrency": 8})
            device_service.approve(con, "krish", out["pairing_id"], scopes, kinds if kinds is not None else KINDS)
            cred = device_service.collect_credential(con, out["pairing_id"], out["claim_secret"])
            if listed:
                have = json.loads(con.execute("SELECT resources FROM employees WHERE person_id=?", (self.employee,)).fetchone()[0])
                con.execute("UPDATE employees SET resources=? WHERE person_id=?", (json.dumps(have + [out["pairing_id"]]), self.employee))
        return out["pairing_id"], cred["token"]

    def job(self, kind, payload=None, **kw) -> int:
        with connect() as con:
            return job_service.enqueue(con, employee_id=self.employee, channel="execution", kind=kind, created_by="krish", payload=payload or {}, **kw)["id"]

    def state(self, jid) -> dict:
        with connect() as con:
            return job_service.get(con, jid)

    def expire(self, jid) -> None:
        with connect() as con:
            con.execute("UPDATE jobs SET lease_expires_at=? WHERE id=?", (OLD, jid))

    def spawn(self, token, name="w", idle=1.5) -> subprocess.Popen:
        p = subprocess.Popen([sys.executable, "-m", "app.workers.reference_worker", "--server", self.url, "--name", name, "--idle-seconds", str(idle)], cwd=BACKEND,
                             env={**os.environ, "ECHO_DEVICE_TOKEN": token, "PYTHONUTF8": "1"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        return p

    def events(self, p) -> list[dict]:
        out, err = p.communicate(timeout=30)
        self.assertEqual(err, "", err)
        return [json.loads(line) for line in out.splitlines() if line.strip()]

    def link(self, token) -> Link:
        return Link(self.url, token, timeout=10, tries=1)


class Claims(Cluster):
    def test_four_worker_processes_claim_twenty_four_jobs_and_each_job_runs_exactly_once(self):
        _, token = self.device()
        ids = [self.job("reference.echo", {"text": f"job {i}"}) for i in range(24)]
        workers = [self.spawn(token, f"w{i}") for i in range(4)]
        seen = [self.events(p) for p in workers]
        for p in workers:
            self.assertEqual(p.returncode, 0)
        with connect() as con:
            states = {i: job_service.get(con, i) for i in ids}
            claims = {r[0]: r[1] for r in con.execute("SELECT job_id, COUNT(*) FROM job_events WHERE kind='claimed' GROUP BY job_id")}
        self.assertEqual({s["state"] for s in states.values()}, {"succeeded"})
        self.assertEqual({claims[i] for i in ids}, {1})                                              # never claimed twice, never lost
        self.assertEqual({s["result"]["echo"] for s in states.values()}, {f"job {i}" for i in range(24)})
        done_by = [sum(1 for e in ev if e["event"] == "finished" and e["outcome"] == "completed") for ev in seen]
        self.assertEqual(sum(done_by), 24)
        self.assertGreater(sum(1 for n in done_by if n), 1, done_by)                                  # the work really was shared between processes


class Crashes(Cluster):
    def test_a_killed_worker_loses_the_job_and_the_next_worker_resumes_from_the_checkpoint(self):
        _, token = self.device()
        jid = self.job("reference.slow", {"steps": 60, "step_seconds": 0.1})
        a = self.spawn(token, "doomed", idle=30)
        wait(self, lambda: (self.state(jid)["checkpoint"] or {}).get("done", 0) >= 3, what="three heartbeats")
        a.kill()
        a.wait()
        self.assertEqual(self.state(jid)["state"], "running")                                         # Echo does not know yet: the lease is still alive
        late = self.job("reference.echo", {"text": "while it was dead"})                              # nothing else can take that job meanwhile
        self.expire(jid)
        b = self.spawn(token, "rescuer")
        seen = self.events(b)
        job, after = self.state(jid), self.state(late)
        self.assertEqual((job["state"], job["attempts"]), ("succeeded", 2))
        self.assertGreaterEqual(job["result"]["resumed_from"], 3)                                     # it did not start again from nothing
        self.assertEqual(after["state"], "succeeded")
        with connect() as con:
            kinds = [e["kind"] for e in job_service.events(con, jid)]
        self.assertIn("requeued", kinds)
        self.assertEqual([e["event"] for e in seen if e["event"] == "claimed"][:1], ["claimed"])

    def test_a_job_that_changed_something_outside_echo_is_never_repeated_blindly(self):
        _, token = self.device()
        marker = Path(self.tmp.name) / "effects.txt"
        jid = self.job("reference.effect", {"effect_file": str(marker), "key": "move-the-thing", "die_after_effect": True}, external_effect=True)
        a = self.spawn(token, "dies-after-acting")
        a.communicate(timeout=30)
        self.assertEqual(a.returncode, 9)                                                             # it acted and then the process ended, before it could report
        self.assertEqual(marker.read_text(encoding="utf-8").splitlines(), ["move-the-thing"])
        self.expire(jid)
        b = self.spawn(token, "would-repeat-it")
        self.events(b)
        job = self.state(jid)
        self.assertEqual((job["state"], job["error_code"]), ("uncertain", "lease_expired_outcome_unknown"))      # not queued, not failed: a person must decide
        self.assertEqual(marker.read_text(encoding="utf-8").splitlines(), ["move-the-thing"])         # and nobody did it again
        with connect() as con:
            self.assertEqual(job_service.reconcile(con, jid, "krish", "happened", "The file has the line; checked by hand.")["state"], "succeeded")
        self.assertEqual(marker.read_text(encoding="utf-8").splitlines(), ["move-the-thing"])

    def test_a_person_can_say_it_did_not_happen_and_it_is_queued_again(self):
        _, token = self.device()
        marker = Path(self.tmp.name) / "effects2.txt"
        jid = self.job("reference.effect", {"effect_file": str(marker), "key": "k2", "die_after_effect": True}, external_effect=True)
        self.spawn(token, "x").communicate(timeout=30)
        self.expire(jid)
        self.events(self.spawn(token, "y"))
        with connect() as con:
            self.assertEqual(job_service.reconcile(con, jid, "krish", "did_not_happen", "Checked: nothing changed.")["state"], "queued")


class Fencing(Cluster):
    def test_a_stale_worker_is_refused_and_a_repeated_result_is_answered_once(self):
        _, token = self.device()
        jid = self.job("reference.slow", {"steps": 1})
        link = self.link(token)
        _, first = link.post("/work/claim")
        old = first["job"]
        self.assertEqual(old["id"], jid)
        self.expire(jid)
        status, second = link.post("/work/claim")                                                     # the lease ran out: someone else gets the job
        new = second["job"]
        self.assertEqual((new["id"], new["attempts"]), (jid, 2))
        self.assertNotEqual(new["lease_token"], old["lease_token"])
        for path, body in ((f"/work/{jid}/complete", {"result": {"x": 1}}), (f"/work/{jid}/heartbeat", {"checkpoint": {"done": 9}}), (f"/work/{jid}/progress", {"text": "late"})):
            status, reply = link.post(path, {"lease_token": old["lease_token"], **body})
            self.assertEqual(status, 409, (path, reply))                                              # the old worker's words count for nothing
        self.assertEqual(link.post(f"/work/{jid}/complete", {"lease_token": new["lease_token"], "result": {"x": 2}})[0], 200)
        again = link.post(f"/work/{jid}/complete", {"lease_token": new["lease_token"], "result": {"x": 2}})
        self.assertEqual((again[0], again[1]["state"]), (200, "succeeded"))                           # its first answer was lost: asking again is safe
        self.assertEqual(link.post(f"/work/{jid}/complete", {"lease_token": new["lease_token"], "result": {"x": 3}})[0], 409)     # but a different result is not
        with connect() as con:
            completions = [e for e in job_service.events(con, jid) if e["kind"] == "succeeded"]
        self.assertEqual(len(completions), 1)


class Authority(Cluster):
    def test_approval_does_not_mean_any_job(self):
        _, t1 = self.device(kinds=["reference.echo"])
        _, t2 = self.device(kinds=["inference"])
        _, t3 = self.device(kinds=["reference.slow"], listed=False)                                   # approved for the kind, but the employee does not list it
        _, t4 = self.device(kinds=["reference.slow"])
        _, t5 = self.device(scopes=["heartbeat"])                                                    # approved with a narrow set of calls
        jid = self.job("reference.slow", {"steps": 1})
        for token in (t1, t2, t3):
            self.assertIsNone(self.link(token).post("/work/claim")[1]["job"])
        status, reply = self.link(t5).post("/work/claim")
        self.assertEqual((status, reply["code"]), (403, "scope_missing"))
        status, reply = self.link(t4).post("/work/claim")
        self.assertEqual(reply["job"]["id"], jid)
        self.assertEqual(self.link(t1).post(f"/work/{jid}/complete", {"lease_token": reply["job"]["lease_token"], "result": {}})[0], 403)   # and a device cannot touch another device's job

    def test_a_kind_that_is_not_a_work_kind_cannot_be_approved(self):
        with connect() as con:
            invite = device_service.create_invite(con, "krish")
            out = device_service.pair(con, invite["code"], "100.64.0.9", {"name": "Odd", "kind": "iphone", "simulated": True}, {"runtimes": ["mlx"]})
            for bad in (["delegated"], ["reference."], ["tool.git_push"], ["*"]):
                with self.assertRaises(Exception) as e:
                    device_service.approve(con, "krish", out["pairing_id"], None, bad)
                self.assertIn("inference", str(e.exception), bad)

    def test_revoking_a_device_stops_a_running_worker_and_returns_its_job(self):
        rid, token = self.device()
        jid = self.job("reference.slow", {"steps": 80, "step_seconds": 0.1})
        p = self.spawn(token, "revoked-soon", idle=30)
        wait(self, lambda: (self.state(jid)["checkpoint"] or {}).get("done", 0) >= 2, what="two heartbeats")
        with connect() as con:
            device_service.revoke(con, "krish", rid)
        seen = self.events(p)
        self.assertEqual(p.returncode, 4)
        lost = [e for e in seen if e["event"] == "authority_lost"][0]
        self.assertEqual((lost["status"], lost["code"]), (401, "invalid_credential"))                # it says what was refused, and why
        job = self.state(jid)
        self.assertNotEqual(job["state"], "succeeded")
        self.assertEqual(job["state"], "queued")                                                      # waiting for a worker that is allowed to take it
        self.assertEqual(job["error_code"], "lease_expired")

    def test_a_cancel_reaches_a_running_worker_at_its_next_heartbeat(self):
        _, token = self.device()
        jid = self.job("reference.slow", {"steps": 80, "step_seconds": 0.1})
        p = self.spawn(token, "cancel-me", idle=1.5)
        wait(self, lambda: (self.state(jid)["checkpoint"] or {}).get("done", 0) >= 2, what="two heartbeats")
        with connect() as con:
            job_service.cancel(con, jid, "krish")
        seen = self.events(p)                                                                          # it stops by itself once it has been told, and then goes idle
        finished = [e for e in seen if e["event"] == "finished"]
        self.assertEqual((finished[0]["outcome"], finished[0]["status"]), ("cancelled", 200))
        self.assertEqual(self.state(jid)["state"], "cancelled")
        self.assertLess((self.state(jid)["checkpoint"] or {}).get("done", 0), 80)                       # it did not run to the end

    def test_the_emergency_stop_reaches_a_worker_in_another_process(self):
        from app.services import channel_service
        _, token = self.device()
        jid = self.job("reference.slow", {"steps": 80, "step_seconds": 0.1})
        p = self.spawn(token, "stop-me", idle=30)
        wait(self, lambda: (self.state(jid)["checkpoint"] or {}).get("done", 0) >= 2, what="two heartbeats")
        with connect() as con:
            out = channel_service.emergency_stop(con, "krish")
        self.assertGreaterEqual(out["cancelled"], 1)                                                  # this worker's job, and any other job still running from the other tests
        seen = self.events(p)
        lost = [e for e in seen if e["event"] == "authority_lost"][0]
        self.assertEqual((lost["status"], lost["code"]), (423, "emergency_stop"))
        self.assertEqual(p.returncode, 4)
        self.assertEqual(self.state(jid)["state"], "cancelled")
        with connect() as con:
            channel_service.clear_emergency_stop(con, "krish", held="release")


class Availability(Cluster):
    def test_text_and_voice_stay_available_while_a_worker_is_busy_and_the_job_keeps_going(self):
        with connect() as con:
            from app.services import account_service
            account_service.set_password(con, "krish", helpers.PASSWORD)
        _, token = self.device()
        jid = self.job("reference.slow", {"steps": 80, "step_seconds": 0.1})
        worker = self.spawn(token, "busy", idle=30)
        wait(self, lambda: (self.state(jid)["checkpoint"] or {}).get("done", 0) >= 2, what="two heartbeats")

        def call(path, body=None, cookie=""):
            req = urllib.request.Request(self.url + path, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json", "Cookie": cookie}, method="POST" if body is not None else "GET")
            started = time.monotonic()
            with urllib.request.urlopen(req, timeout=10) as reply:
                return reply.status, json.loads(reply.read() or b"{}"), reply.headers, time.monotonic() - started

        status, _, headers, _ = call("/api/login", {"login": "krish", "password": helpers.PASSWORD})
        cookie = headers["Set-Cookie"].split(";")[0]
        before = (self.state(jid)["checkpoint"] or {}).get("done", 0)
        took = []
        for text in ("Text still works while a worker is busy.", "And again."):
            code, msg, _, t = call("/api/channels/board:krish/messages", {"text": text}, cookie)
            self.assertEqual(code, 201, msg)
            took.append(t)
        code, call_made, _, t = call("/api/channels/board:krish/calls", {}, cookie)                      # voice: a call can be started
        self.assertIn(code, (200, 201))
        took.append(t)
        self.assertLess(max(took), 1.0, took)                                                          # interactive requests were not held up by the work
        wait(self, lambda: (self.state(jid)["checkpoint"] or {}).get("done", 0) > before, what="progress to go on")      # and the work did not stall because people were talking
        self.assertEqual(self.state(jid)["state"], "running")
        with connect() as con:
            job_service.cancel(con, jid, "krish")
        worker.kill()
        worker.communicate()


class Failures(Cluster):
    def test_a_failing_job_is_retried_a_bounded_number_of_times_and_keeps_its_real_cause(self):
        _, token = self.device()
        jid = self.job("reference.fail", {"code": "disk_said_no", "detail": "write /x: permission denied"}, max_attempts=2)
        self.events(self.spawn(token, "first"))
        self.assertEqual(self.state(jid)["state"], "queued")                                          # retry scheduled with a delay
        with connect() as con:
            con.execute("UPDATE jobs SET not_before=NULL WHERE id=?", (jid,))
        self.events(self.spawn(token, "second"))
        job = self.state(jid)
        self.assertEqual((job["state"], job["attempts"]), ("dead", 2))
        self.assertEqual((job["error_stage"], job["error_code"], job["error_detail"]), ("reference_worker", "disk_said_no", "write /x: permission denied"))     # not "timeout", not "unknown"

    def test_a_kind_the_worker_does_not_know_fails_for_that_reason_and_is_not_retried(self):
        _, token = self.device(kinds=["reference.mystery"])
        jid = self.job("reference.mystery", {})
        self.events(self.spawn(token))
        job = self.state(jid)
        self.assertEqual((job["state"], job["error_code"]), ("failed", "unsupported_kind"))

    def test_a_worker_that_cannot_reach_echo_exits_with_the_real_error(self):
        port = free_port()                                                                            # nothing listens here
        p = subprocess.Popen([sys.executable, "-m", "app.workers.reference_worker", "--server", f"http://127.0.0.1:{port}"], cwd=BACKEND,
                             env={**os.environ, "ECHO_DEVICE_TOKEN": "x", "PYTHONUTF8": "1"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        seen = self.events(p)
        self.assertEqual(p.returncode, 3)
        self.assertEqual(seen[-1]["event"], "unreachable")
        self.assertIn("/heartbeat", seen[-1]["step"])
        self.assertIn("ConnectionRefusedError", seen[-1]["cause"])                                    # the operating system's own error, with where it happened

    def test_a_worker_with_no_credential_does_not_start(self):
        p = subprocess.run([sys.executable, "-m", "app.workers.reference_worker", "--server", self.url], cwd=BACKEND, env={k: v for k, v in os.environ.items() if k != "ECHO_DEVICE_TOKEN"},
                           capture_output=True, text=True)
        self.assertEqual((p.returncode, "ECHO_DEVICE_TOKEN" in p.stderr), (2, True))

    def test_a_credential_nobody_issued_is_refused(self):
        seen = self.events(self.spawn("not-a-token"))
        self.assertEqual(seen[-1]["event"], "refused")
        self.assertEqual((seen[-1]["status"], seen[-1]["code"]), (401, "invalid_credential"))


if __name__ == "__main__":
    unittest.main()
