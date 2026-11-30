"""Gate E (Budget Enforcement), and approvals for Gate D: nothing paid starts without a known, approved price, a budget with room, and a hold on the money; holds are atomic, exact and reconciled; approvals are bound.

Synthetic only. No provider is contacted: the "paid provider" is a test double that counts calls, so the tests can prove that a refused job dispatched nothing.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
from fastapi.testclient import TestClient
from helpers import connect, fresh_database, make_working, scratch_app, sign_in

from app.core import config
from app.core.errors import Conflict, Failure, Forbidden, Invalid
from app.db import session
from app.intelligence import providers
from app.services import approval_service, budget_service as money, employee_service, inference_service, job_service

M = 1_000_000
PRICE = {"provider": "anthropic", "model": "claude-haiku-5-5", "currency": "USD", "input_micro": 1 * M, "output_micro": 5 * M, "effective_from": "2026-01-01T00:00:00Z",
         "source": "a test fixture, not a real price list"}


def paid(con, name="Pat Paid", provider="anthropic"):
    pid = employee_service.create_draft(con, "krish", {"name": name, "job_title": "Analyst", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["x"],
                                                         "provider": provider, "model_id": "claude-haiku-5-5", "tools": ["send_message"]})["id"]
    make_working(con, pid)
    return pid


def priced(con, **over):
    p = money.add_price(con, "krish", **{**PRICE, **over})
    return money.approve_price(con, "krish", p["id"])


class Fake:
    """A paid provider that costs nothing and counts what it was asked."""
    kind = "anthropic"
    calls = 0
    fail = None

    def open_session(self, employee_id):
        return "s"

    def generate(self, session, prompt, *, request_id=""):
        Fake.calls += 1
        if Fake.fail:
            raise Fake.fail
        return providers.Result("ok", 1000, 200, request_id)


class Money(unittest.TestCase):
    def test_money_is_whole_numbers_and_every_estimate_rounds_up(self):
        self.assertEqual(money.cost(1000, 3 * M), 3000)
        self.assertEqual(money.cost(1, 1), 1)                                                       # a fraction of a micro-unit is one, never zero
        self.assertEqual(money.cost(0, 5 * M), 0)
        self.assertIsInstance(money.cost(333, 2 * M + 1), int)
        self.assertEqual(money.cost(999_999, 1), 1)

    def test_an_employee_cannot_record_or_approve_a_price_or_set_a_budget(self):
        with fresh_database(sample=False), connect() as con:
            pat = paid(con)
            for call in (lambda: money.add_price(con, pat, **PRICE), lambda: money.approve_price(con, pat, 1), lambda: money.set_budget(con, pat, scope="organization", scope_id="", currency="USD", limit_micro=M)):
                with self.assertRaises(Forbidden):
                    call()


class Pricing(unittest.TestCase):
    def test_unknown_unapproved_and_stale_prices_refuse_paid_work_for_their_own_reason(self):
        with fresh_database(sample=False), connect() as con:
            with self.assertRaises(Failure) as e:
                money.price_for(con, "anthropic", "claude-haiku-5-5")
            self.assertEqual(e.exception.code, "pricing_unknown")
            recorded = money.add_price(con, "krish", **PRICE)
            with self.assertRaises(Failure) as e:
                money.price_for(con, "anthropic", "claude-haiku-5-5")
            self.assertEqual(e.exception.code, "pricing_unapproved")                                # recorded is not approved
            money.approve_price(con, "krish", recorded["id"])
            self.assertEqual(money.price_for(con, "anthropic", "claude-haiku-5-5")["id"], recorded["id"])
            con.execute("UPDATE pricing SET verified_at='2020-01-01T00:00:00Z' WHERE id=?", (recorded["id"],))
            with self.assertRaises(Failure) as e:
                money.price_for(con, "anthropic", "claude-haiku-5-5")
            self.assertEqual(e.exception.code, "pricing_stale")                                     # a price nobody has checked lately is not trusted

    def test_prices_are_versioned_and_the_newest_one_in_effect_applies(self):
        with fresh_database(sample=False), connect() as con:
            old = priced(con, effective_from="2026-01-01T00:00:00Z", input_micro=1 * M)
            new = priced(con, effective_from="2026-06-01T00:00:00Z", input_micro=2 * M)
            future = priced(con, effective_from="2999-01-01T00:00:00Z", input_micro=9 * M)
            self.assertEqual(money.price_for(con, "anthropic", "claude-haiku-5-5")["id"], new["id"])      # a price that has not taken effect is not used
            unapproved_newer = money.add_price(con, "krish", **{**PRICE, "effective_from": "2026-11-01T00:00:00Z", "input_micro": 7 * M})
            self.assertEqual(money.price_for(con, "anthropic", "claude-haiku-5-5")["id"], new["id"])      # and a newer one nobody approved does not replace it
            self.assertEqual(len(money.summary(con)["prices"]), 4)                                          # nothing was overwritten: the history stays
            self.assertEqual({p["id"] for p in money.summary(con)["prices"]}, {old["id"], new["id"], future["id"], unapproved_newer["id"]})

    def test_a_price_needs_its_source_and_whole_numbers(self):
        with fresh_database(sample=False), connect() as con:
            for bad in ({"source": " "}, {"input_micro": 1.5}, {"output_micro": -1}, {"effective_from": "someday"}, {"unit": "per_second"}):
                with self.assertRaises(Invalid, msg=str(bad)):
                    money.add_price(con, "krish", **{**PRICE, **bad})


class Budgets(unittest.TestCase):
    def test_paid_work_needs_a_budget_that_covers_it_and_every_budget_that_applies_must_have_room(self):
        with fresh_database(sample=False), connect() as con:
            pat = paid(con)
            priced(con)
            ask = dict(employee_id=pat, provider="anthropic", model="claude-haiku-5-5", input_tokens=1000, max_output_tokens=1000, product_id="photo-app", task_id=7)         # holds 1000 + 5000 = 6000
            with self.assertRaises(Failure) as e:
                money.reserve(con, **ask)
            self.assertEqual(e.exception.code, "no_budget")                                         # no budget is not "unlimited"
            money.set_budget(con, "krish", scope="organization", scope_id="", currency="USD", limit_micro=100_000)
            money.set_budget(con, "krish", scope="employee", scope_id=pat, currency="USD", limit_micro=10_000)
            money.set_budget(con, "krish", scope="task", scope_id="7", currency="USD", limit_micro=7_000)
            money.set_budget(con, "krish", scope="product", scope_id="photo-app", currency="USD", limit_micro=100_000)
            first = money.reserve(con, **ask)
            self.assertEqual((first["reserved_micro"], first["state"]), (6000, "reserved"))
            with self.assertRaises(Failure) as e:
                money.reserve(con, **ask)                                                           # the employee budget (10000) and the task budget (7000) both run out
            self.assertEqual((e.exception.code, e.exception.status), ("budget_exceeded", 402))
            self.assertIn("employee", str(e.exception) + "task")
            other_task = {**ask, "task_id": 8}
            with self.assertRaises(Failure) as e:
                money.reserve(con, **other_task)                                                    # a different task passes the task budget but not the employee one
            self.assertIn("employee budget", str(e.exception))
            money.release(con, first["id"], "test")
            self.assertEqual(money.reserve(con, **other_task)["reserved_micro"], 6000)               # a released hold frees its money at once

    def test_a_day_budget_counts_only_today_and_a_new_limit_replaces_the_old_one(self):
        with fresh_database(sample=False), connect() as con:
            pat = paid(con)
            priced(con)
            money.set_budget(con, "krish", scope="employee", scope_id=pat, currency="USD", limit_micro=7_000, period="day")
            ask = dict(employee_id=pat, provider="anthropic", model="claude-haiku-5-5", input_tokens=1000, max_output_tokens=1000)
            old = money.reserve(con, **ask)
            con.execute("UPDATE budget_reservations SET created_at='2020-01-01T00:00:00Z' WHERE id=?", (old["id"],))     # spent on another day
            self.assertEqual(money.reserve(con, **ask)["reserved_micro"], 6000)                     # today there is room
            with self.assertRaises(Failure):
                money.reserve(con, **ask)
            money.set_budget(con, "krish", scope="employee", scope_id=pat, currency="USD", limit_micro=20_000, period="day")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM budgets WHERE active=1").fetchone()[0], 1)
            self.assertEqual(money.reserve(con, **ask)["reserved_micro"], 6000)

    def test_a_budget_in_another_currency_does_not_cover_the_work(self):
        with fresh_database(sample=False), connect() as con:
            pat = paid(con)
            priced(con)
            money.set_budget(con, "krish", scope="organization", scope_id="", currency="EUR", limit_micro=10 * M)
            with self.assertRaises(Failure) as e:
                money.reserve(con, employee_id=pat, provider="anthropic", model="claude-haiku-5-5", input_tokens=10, max_output_tokens=10)
            self.assertEqual(e.exception.code, "no_budget")


class Concurrency(unittest.TestCase):
    def test_threads_cannot_overspend_a_shared_budget(self):
        with fresh_database(sample=False):
            with connect() as con:
                pat = paid(con)
                priced(con)
                money.set_budget(con, "krish", scope="organization", scope_id="", currency="USD", limit_micro=20_000)       # room for three holds of 6000
            results = []

            def attempt():
                try:
                    with connect() as con:
                        money.reserve(con, employee_id=pat, provider="anthropic", model="claude-haiku-5-5", input_tokens=1000, max_output_tokens=1000)
                    results.append("ok")
                except Failure as err:
                    results.append(err.code)

            threads = [threading.Thread(target=attempt) for _ in range(16)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual((results.count("ok"), results.count("budget_exceeded")), (3, 13), results)
            with connect() as con:
                self.assertEqual(con.execute("SELECT SUM(reserved_micro) FROM budget_reservations WHERE state='reserved'").fetchone()[0], 18_000)

    def test_separate_processes_cannot_overspend_either(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, mock.patch.object(config, "DB_PATH", Path(tmp) / "m.sqlite3"), mock.patch.dict(os.environ, {"ECHO_SAMPLE": "0"}):
            session.init_db()
            with connect() as con:
                pat = paid(con)
                priced(con)
                money.set_budget(con, "krish", scope="organization", scope_id="", currency="USD", limit_micro=30_000)       # five holds of 6000
            script = ("import sys\nfrom app.db.session import connect\nfrom app.services import budget_service as m\nfrom app.core.errors import Failure\nok = 0\n"
                      "for _ in range(6):\n    try:\n        with connect() as con:\n            m.reserve(con, employee_id=sys.argv[1], provider='anthropic', model='claude-haiku-5-5', input_tokens=1000, max_output_tokens=1000)\n        ok += 1\n"
                      "    except Failure as e:\n        assert e.code == 'budget_exceeded', e.code\nprint(ok)\n")
            env = {**os.environ, "ECHO_DB": str(config.DB_PATH), "PYTHONUTF8": "1"}
            procs = [subprocess.Popen([sys.executable, "-c", script, pat], cwd=config.ROOT / "backend", env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(4)]
            outs = [p.communicate(timeout=60) for p in procs]
            for p, (out, err) in zip(procs, outs):
                self.assertEqual((p.returncode, err), (0, ""), err)
            self.assertEqual(sum(int(o) for o, _ in outs), 5)                                       # 24 attempts from 4 processes, five fit
            with connect() as con:
                self.assertEqual(con.execute("SELECT COUNT(*), SUM(reserved_micro) FROM budget_reservations WHERE state='reserved'").fetchone()[:], (5, 30_000))


class Settlement(unittest.TestCase):
    def setUp(self):
        self.stack = mock.patch.object(providers, "get_adapter", lambda kind: Fake() if kind == "anthropic" else providers.DeclaredAdapter(kind) if kind != "mock" else providers._mock)
        self.stack.start()
        Fake.calls, Fake.fail = 0, None

    def tearDown(self):
        self.stack.stop()
        inference_service._sessions.clear()

    def test_settling_records_the_reported_cost_prices_cached_tokens_separately_and_never_hides_an_overrun(self):
        with fresh_database(sample=False), connect() as con:
            pat = paid(con)
            priced(con, cached_input_micro=M // 10)
            money.set_budget(con, "krish", scope="organization", scope_id="", currency="USD", limit_micro=50 * M)
            r = money.reserve(con, employee_id=pat, provider="anthropic", model="claude-haiku-5-5", input_tokens=2000, max_output_tokens=1000)
            s = money.settle(con, r["id"], input_tokens=2000, output_tokens=500, cached_input_tokens=1000)
            self.assertEqual((s["state"], s["cost_kind"]), ("settled", "reported"))
            self.assertEqual(s["settled_micro"], 1000 + 100 + 2500)                                 # 1000 fresh input, 1000 cached at a tenth, 500 output
            with self.assertRaises(Failure) as e:
                money.settle(con, r["id"], input_tokens=1, output_tokens=1)
            self.assertEqual(e.exception.code, "not_open")
            small = money.reserve(con, employee_id=pat, provider="anthropic", model="claude-haiku-5-5", input_tokens=100, max_output_tokens=100)      # holds 600
            over = money.settle(con, small["id"], input_tokens=100, output_tokens=5000)
            self.assertEqual(over["settled_micro"], 100 + 25_000)                                   # the provider said more than the hold: that is what is counted
            self.assertIn("OVERRAN", over["note"])
            self.assertEqual(con.execute("SELECT COUNT(*) FROM activity_log WHERE kind='budget_overrun'").fetchone()[0], 1)
            used = money.used(con, con.execute("SELECT * FROM budgets WHERE scope='organization'").fetchone())
            self.assertEqual(used, 3600 + 25_100)

    def test_the_kinds_of_cost_are_never_added_together_and_only_a_person_can_say_invoiced(self):
        with fresh_database(sample=False), connect() as con:
            pat = paid(con)
            priced(con)
            money.set_budget(con, "krish", scope="organization", scope_id="", currency="USD", limit_micro=50 * M)
            ask = dict(employee_id=pat, provider="anthropic", model="claude-haiku-5-5", input_tokens=1000, max_output_tokens=1000)
            held, reported, unknown, invoiced = (money.reserve(con, **ask) for _ in range(4))
            money.settle(con, reported["id"], input_tokens=1000, output_tokens=100)
            money.settle_unknown(con, unknown["id"], "the connection dropped after the request was sent")
            money.record_invoice(con, "krish", invoiced["id"], 4321, "invoice INV-1 line 3")
            with self.assertRaises(Forbidden):
                money.record_invoice(con, pat, held["id"], 1, "my own invoice")
            with self.assertRaises(Invalid):
                money.settle(con, held["id"], input_tokens=1, output_tokens=1, kind="invoiced")
            k = money.summary(con)["kinds_micro"]
            self.assertEqual(k, {"reserved": 6000, "estimated": 6000, "reported": 1500, "invoiced": 4321})

    def test_a_refused_paid_job_dispatches_nothing_and_holds_nothing(self):
        with fresh_database(sample=False), connect() as con:
            pat = paid(con)
            for expected in ("pricing_unknown", "pricing_unapproved", "no_budget"):
                if expected == "pricing_unapproved":
                    money.add_price(con, "krish", **PRICE)
                if expected == "no_budget":
                    money.approve_price(con, "krish", con.execute("SELECT id FROM pricing").fetchone()[0])
                with self.assertRaises(Failure) as e:
                    inference_service.invoke(con, pat, "hello")
                self.assertEqual(e.exception.code, expected)
            self.assertEqual(Fake.calls, 0)                                                         # nothing reached the provider
            self.assertEqual(con.execute("SELECT COUNT(*) FROM budget_reservations").fetchone()[0], 0)

    def test_a_paid_call_is_held_dispatched_and_settled_and_a_failure_is_accounted_for_by_what_happened(self):
        with fresh_database(sample=False), connect() as con:
            pat = paid(con)
            priced(con)
            money.set_budget(con, "krish", scope="organization", scope_id="", currency="USD", limit_micro=50 * M)
            inference_service.invoke(con, pat, "hello there")
            first = con.execute("SELECT * FROM budget_reservations").fetchone()
            self.assertEqual((first["state"], first["cost_kind"], first["settled_micro"]), ("settled", "reported", 1000 + 1000))       # 1000 in, 200 out at 5/M
            Fake.fail = ConnectionResetError("the connection dropped after the request left")
            with self.assertRaises(ConnectionResetError):
                inference_service.invoke(con, pat, "hello again")                                   # it may have been charged: the whole hold counts
            second = con.execute("SELECT * FROM budget_reservations ORDER BY id DESC LIMIT 1").fetchone()
            self.assertEqual((second["state"], second["cost_kind"], second["settled_micro"], second["settled_micro"] == second["reserved_micro"]), ("settled", "estimated", second["reserved_micro"], True))
            self.assertIn("Outcome unknown", second["note"])

    def test_a_provider_that_is_not_connected_gives_the_hold_back(self):
        with fresh_database(sample=False), connect() as con:
            pat = paid(con, "Dee Declared", provider="openai-compatible")
            self.stack.stop()                                                                         # the real adapters for this test; tearDown stops it again harmlessly
            with self.assertRaises(Invalid):
                money.reserve(con, employee_id=pat, provider="openai-compatible", model="x", input_tokens=1, max_output_tokens=1)      # local kinds are never reserved
            con.execute("UPDATE employees SET provider='claude-agent-sdk' WHERE person_id=?", (pat,))
            money.add_price(con, "krish", **{**PRICE, "provider": "claude-agent-sdk"})
            money.approve_price(con, "krish", con.execute("SELECT id FROM pricing").fetchone()[0])
            money.set_budget(con, "krish", scope="organization", scope_id="", currency="USD", limit_micro=50 * M)
            with self.assertRaises(Failure) as e:
                inference_service.invoke(con, pat, "hello")
            self.assertEqual(e.exception.code, "not_connected")
            row = con.execute("SELECT * FROM budget_reservations").fetchone()
            self.assertEqual((row["state"], row["settled_micro"]), ("released", None))              # never sent, so never charged

    def test_a_local_employee_is_never_charged_and_never_sent_to_a_paid_provider(self):
        with fresh_database(sample=False), connect() as con:
            local = paid(con, "Lou Local", provider="mock")
            priced(con)
            money.set_budget(con, "krish", scope="organization", scope_id="", currency="USD", limit_micro=50 * M)
            inference_service.invoke(con, local, "hello")
            self.assertEqual(Fake.calls, 0)                                                         # the paid provider was never asked, though it is priced and budgeted
            self.assertEqual(con.execute("SELECT COUNT(*) FROM budget_reservations").fetchone()[0], 0)

    def test_holds_of_work_that_ended_are_reconciled_honestly(self):
        with fresh_database(sample=False), connect() as con:
            pat = paid(con)
            priced(con)
            money.set_budget(con, "krish", scope="organization", scope_id="", currency="USD", limit_micro=50 * M)
            never, ran = (job_service.enqueue(con, employee_id=pat, channel="execution", kind="synthetic", created_by="krish") for _ in range(2))
            ask = dict(employee_id=pat, provider="anthropic", model="claude-haiku-5-5", input_tokens=1000, max_output_tokens=1000)
            h_never, h_ran = money.reserve(con, **ask, job_id=never["id"]), money.reserve(con, **ask, job_id=ran["id"])
            con.execute("UPDATE jobs SET state='running', attempts=1 WHERE id=?", (ran["id"],))
            job_service.cancel(con, never["id"], "krish")
            con.execute("UPDATE jobs SET state='cancelled' WHERE id=?", (ran["id"],))
            out = money.reconcile(con)
            self.assertEqual(out, {"released": 1, "held_in_full": 1})
            self.assertEqual(money.reservation(con, h_never["id"])["state"], "released")             # it never started: nothing was spent
            r = money.reservation(con, h_ran["id"])
            self.assertEqual((r["state"], r["cost_kind"], r["settled_micro"]), ("settled", "estimated", 6000))      # it may have been sent: counted in full until a person says otherwise
            self.assertEqual(money.record_invoice(con, "krish", h_ran["id"], 1200, "provider invoice")["cost_kind"], "invoiced")


class Approvals(unittest.TestCase):
    def make(self, con, **kw):
        pid = paid(con, **kw)
        ask = approval_service.request(con, "send_external_message", "Send the plan", "", pid, binding={"to": "a@x"})
        approval_service.decide(con, ask["id"], "approve", "ok", "krish")
        return pid, ask

    def test_an_approval_belongs_to_the_one_who_asked_and_to_the_permissions_they_had(self):
        with fresh_database(sample=False), connect() as con:
            pid, ask = self.make(con)
            other = paid(con, "Olly Other")
            with self.assertRaises(Forbidden):
                approval_service.consume(con, ask["id"], "send_external_message", {"to": "a@x"}, by=other)         # someone else cannot use it
            employee_service.configure(con, "krish", pid, {"tools": ["send_message", "read_knowledge"]})              # their permissions change after it was approved
            with self.assertRaises(Invalid) as e:
                approval_service.consume(con, ask["id"], "send_external_message", {"to": "a@x"}, by=pid)
            self.assertIn("permissions changed", str(e.exception))
            pid2, ask2 = self.make(con, name="Quinn Quiet")
            self.assertEqual(approval_service.consume(con, ask2["id"], "send_external_message", {"to": "a@x"}, by=pid2)["status"], "approved")
            with self.assertRaises(Conflict):
                approval_service.consume(con, ask2["id"], "send_external_message", {"to": "a@x"}, by=pid2)         # used once

    def test_a_changed_action_target_or_parameter_is_refused(self):
        with fresh_database(sample=False), connect() as con:
            pid, ask = self.make(con)
            for bad in ({"to": "someone-else@x"}, {"to": "a@x", "extra": 1}, None):
                with self.assertRaises(Invalid):
                    approval_service.consume(con, ask["id"], "send_external_message", bad, by=pid)
            with self.assertRaises(Invalid):
                approval_service.consume(con, ask["id"], "spend_money", {"to": "a@x"}, by=pid)                     # and not for a different action
            self.assertEqual(approval_service.get_approval(con, ask["id"])["consumed_at"], None)                  # none of those used it up

    def test_a_revoked_or_expired_approval_cannot_be_used_and_only_a_person_can_revoke(self):
        with fresh_database(sample=False), connect() as con:
            pid, ask = self.make(con)
            with self.assertRaises(Forbidden):
                approval_service.revoke(con, ask["id"], pid)
            self.assertEqual(approval_service.revoke(con, ask["id"], "krish", "changed my mind")["status"], "revoked")
            with self.assertRaises(Invalid) as e:
                approval_service.consume(con, ask["id"], "send_external_message", {"to": "a@x"}, by=pid)
            self.assertIn("revoked", str(e.exception))
            with self.assertRaises(Conflict):
                approval_service.revoke(con, ask["id"], "krish")                                                  # not twice
            soon = approval_service.request(con, "send_external_message", "Send soon", "", pid, expires_minutes=60)
            approval_service.decide(con, soon["id"], "approve", "", "krish")
            con.execute("UPDATE approvals SET expires_at='2020-01-01T00:00:00Z' WHERE id=?", (soon["id"],))
            self.assertEqual(approval_service.get_approval(con, soon["id"])["status"], "expired")
            with self.assertRaises(Invalid) as e:
                approval_service.consume(con, soon["id"], "send_external_message", by=pid)
            self.assertIn("expired", str(e.exception))
            used = approval_service.request(con, "send_external_message", "Send once", "", pid)
            approval_service.decide(con, used["id"], "approve", "", "krish")
            approval_service.consume(con, used["id"], "send_external_message", by=pid)
            with self.assertRaises(Conflict):
                approval_service.revoke(con, used["id"], "krish")                                                 # too late: it was already used

    def test_work_gated_by_an_approval_follows_it_when_it_is_revoked_or_expires_and_one_approval_gates_one_job(self):
        with fresh_database(sample=False), connect() as con:
            pid = paid(con)
            ask = approval_service.request(con, "send_external_message", "Send it", "", pid)
            job = job_service.enqueue(con, employee_id=pid, channel="execution", kind="send", created_by=pid, approval_id=ask["id"])
            with self.assertRaises(Conflict):
                job_service.enqueue(con, employee_id=pid, channel="execution", kind="send", created_by=pid, approval_id=ask["id"])          # one approval, one piece of work
            stranger = paid(con, "Sam Stranger")
            with self.assertRaises(Forbidden):
                job_service.enqueue(con, employee_id=stranger, channel="execution", kind="send", created_by=stranger, approval_id=ask["id"])  # someone else's approval
            approval_service.decide(con, ask["id"], "approve", "", "krish")
            job_service.release_gated(con)
            self.assertEqual(job_service.get(con, job["id"])["state"], "queued")
            approval_service.revoke(con, ask["id"], "krish")                                                       # withdrawn before it started
            self.assertIsNone(job_service.claim(con, "w"))
            gone = job_service.get(con, job["id"])
            self.assertEqual((gone["state"], gone["error_stage"], gone["error_code"]), ("cancelled", "approval", "revoked"))
            late = approval_service.request(con, "send_external_message", "Send late", "", pid, expires_minutes=30)
            job2 = job_service.enqueue(con, employee_id=pid, channel="execution", kind="send", created_by=pid, approval_id=late["id"])
            approval_service.decide(con, late["id"], "approve", "", "krish")
            job_service.release_gated(con)
            con.execute("UPDATE approvals SET expires_at='2020-01-01T00:00:00Z' WHERE id=?", (late["id"],))
            self.assertIsNone(job_service.claim(con, "w"))
            self.assertEqual(job_service.get(con, job2["id"])["error_code"], "expired")


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = scratch_app()
        cls.starter = cls.scratch.__enter__()
        cls.krish = sign_in()

    @classmethod
    def tearDownClass(cls):
        cls.scratch.__exit__(None, None, None)

    def test_the_costs_screen_data_and_the_pricing_and_budget_routes(self):
        costs = self.krish.get("/api/admin/costs")
        self.assertEqual(costs.status_code, 200)
        self.assertEqual(set(costs.json()["kinds_micro"]), {"reserved", "estimated", "reported", "invoiced"})
        bad = self.krish.post("/api/admin/pricing", json={**PRICE, "input_micro": 1.5})
        self.assertEqual(bad.status_code, 422)
        added = self.krish.post("/api/admin/pricing", json={**PRICE, "model": "route-test-model"})
        self.assertEqual(added.status_code, 201)
        self.assertIsNone(added.json()["approved_by"])
        approved = self.krish.post(f"/api/admin/pricing/{added.json()['id']}/approve")
        self.assertEqual((approved.status_code, approved.json()["approved_by"]), (200, "krish"))
        budget = self.krish.post("/api/admin/budgets", json={"scope": "organization", "currency": "USD", "limit_micro": 5 * M})
        self.assertEqual(budget.status_code, 201)
        self.assertEqual(self.krish.post("/api/admin/budgets", json={"scope": "employee", "currency": "USD", "limit_micro": 5}).status_code, 422)     # an employee budget names the employee
        anon = TestClient(self.starter.app)
        self.assertEqual(anon.get("/api/admin/costs").status_code, 401)


if __name__ == "__main__":
    unittest.main()
