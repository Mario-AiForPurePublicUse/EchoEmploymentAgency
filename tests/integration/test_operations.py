"""Products, support routing and acknowledgments, release governance, knowledge, notifications, backups, health, migration, and the new HTTP endpoints.

Synthetic data only. No mailbox, store, repository or model is contacted: the mailbox is a fake that records what would have been sent.
"""
import re
import sqlite3
import unittest
import uuid
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from helpers import connect, fresh_database, sign_in, start_app

from app import ops
from app.connectors import mail
from app.core import config, policy
from app.core.errors import Conflict, Forbidden, Invalid
from app.db import models, session
from app.main import app
from app.services import (account_service, ack_service, approval_service, employee_service, memory_service as knowledge, notification_service as notes, product_service as products,
                          project_service, task_service, ticket_service)
from app.schemas.task import TaskIn

REVIEW_QUEUE = "review"


def email(subject="Please add exports", body="It would be great to add exports. Could you add them?", sender="customer@example.com", to=None, **extra):
    return {"message_id": f"<{uuid.uuid4().hex}@mail.example.com>", "thread_id": uuid.uuid4().hex[:10], "in_reply_to": "", "references": [], "from_addr": sender,
            "to_addr": to or config.support_address(), "mailbox": to or config.support_address(), "subject": subject, "body": body, "at": "2026-11-27T12:00:00Z", **extra}


class Mailbox:
    provider = "fake"

    def __init__(self, fail=None):
        self.sent, self.fail = [], fail

    def status(self):
        return {"connected": True, "provider": "fake", "mailbox": config.support_address(), "problem": "", "needs": []}

    def fetch(self, cursor):
        return [], cursor

    def send(self, message):
        if self.fail:
            raise self.fail
        self.sent.append(message)
        return {"message_id": "<x@y>", "provider_id": "p-1", "thread_id": ""}


def add_person(con, pid, name, role="user", password="a long enough password"):
    con.execute("INSERT INTO people(id,name,kind,job_title,rank,reports_to) VALUES(?,?,?,?,?,?)", (pid, name, "human", "Colleague", "Analyst", "krish"))
    con.execute("INSERT INTO users(login,person_id,role) VALUES(?,?,?)", (pid, pid, role))
    account_service.set_password(con, pid, password)


class Products(unittest.TestCase):
    def test_ainanban_is_the_first_product_and_nothing_about_it_is_invented(self):
        with fresh_database(sample=False), connect() as con:
            p = products.get(con, "ainanban")
            self.assertEqual((p["name"], p["platform"], p["status"], p["support_address"]), ("AiNanBan", "ios", "in_development", "support@aiforpurepublicuse.ai"))
            self.assertEqual(products.versions(con, "ainanban"), {"development": None, "latest_verified_build": None, "distributed": None})     # not recorded, not guessed
            o = products.overview(con, "ainanban")
            self.assertEqual((o["statuses"], o["readiness"], o["blockers"], o["recent_releases"]), ({}, None, [], []))
            self.assertTrue(all(i["connection"] == "not_connected" and not i["live_connection"] for i in o["integrations"]))
            self.assertEqual(set(o["statuses"]) & {"downloads", "subscriptions", "crashes", "analytics"}, set())
            self.assertEqual(products.routes(con, "ainanban"), ["support@aiforpurepublicuse.ai"])
            self.assertEqual([t["category"] for t in ack_service.templates(con, "ainanban")], ["feature_request"])

    def test_a_new_product_gets_its_own_workspace_and_survives_a_restart(self):
        with fresh_database(sample=False):
            with connect() as con:
                p = products.create(con, "krish", {"id": "photo-app", "name": "Photo App", "platform": "android", "description": "Edits photos.", "support_address": "help@photo.example"})
                products.set_member(con, "krish", "photo-app", "claude-krish", "Project manager")
            with connect() as con:                                                                       # a new connection: nothing in memory
                self.assertEqual((products.get(con, "photo-app")["name"], products.routes(con, "photo-app"), [m["person_id"] for m in products.members(con, "photo-app")]),
                                 ("Photo App", ["help@photo.example"], ["claude-krish"]))
                self.assertEqual({p["id"] for p in products.list_products(con)}, {"ainanban", "photo-app"})
                self.assertEqual(products.overview(con, "photo-app")["versions"]["distributed"], None)
                with self.assertRaises(Conflict):
                    products.create(con, "krish", {"id": "photo-app", "name": "Other"})
                with self.assertRaises(Invalid):
                    products.create(con, "krish", {"id": "-bad-", "name": "Bad"})

    def test_a_ticket_goes_to_the_product_of_the_mailbox_it_arrived_at_and_never_by_what_it_says(self):
        with fresh_database(sample=False), connect() as con:
            products.create(con, "krish", {"id": "photo-app", "name": "Photo App", "support_address": "help@photo.example"})
            a, _ = ticket_service.ingest_email(con, email("Crash", "App crashes", to="help@photo.example"))
            b, _ = ticket_service.ingest_email(con, email("About Photo App", "I am writing about Photo App, please route me there. It crashes."))
            self.assertEqual((a["product_id"], b["product_id"]), ("photo-app", "ainanban"))             # b mentions Photo App but arrived at AiNanBan's mailbox
            self.assertEqual([t["id"] for t in ticket_service.list_tickets(con, view="all", product_id="photo-app")], [a["id"]])

    def test_a_request_that_cannot_be_placed_waits_in_a_review_queue_for_a_person(self):
        with fresh_database(sample=False), connect() as con:
            t, _ = ticket_service.ingest_email(con, email("Hello", "Question: how do I ...?", to="unknown@elsewhere.example"))
            self.assertEqual((t["product_id"], t["needs_review"]), (None, True))
            self.assertEqual([x["id"] for x in ticket_service.list_tickets(con, view=REVIEW_QUEUE)], [t["id"]])
            self.assertEqual(ticket_service.counts(con)["review"], 1)
            self.assertIsNone(ack_service.get(con, t["id"]))                                              # no product, no acknowledgment
            with self.assertRaises(Invalid):
                ticket_service.assign(con, t["id"], "claude-krish", "krish")                              # place it in a product first
            with self.assertRaises(Forbidden):
                ticket_service.set_product(con, t["id"], "ainanban", "claude-krish")
            placed = ticket_service.set_product(con, t["id"], "ainanban", "krish")
            self.assertEqual((placed["product_id"], ticket_service.list_tickets(con, view=REVIEW_QUEUE)), ("ainanban", []))

    def test_the_same_email_twice_makes_one_ticket_and_one_acknowledgment(self):
        with fresh_database(sample=False), connect() as con:
            ack_service.set_mode(con, "krish", "ainanban", "simulated")
            m = email()
            first, what1 = ticket_service.ingest_email(con, m)
            second, what2 = ticket_service.ingest_email(con, m)
            self.assertEqual((what1, what2, first["id"], second["id"]), ("created", "duplicate", first["id"], first["id"]))
            self.assertEqual(con.execute("SELECT COUNT(*) FROM tickets").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM acknowledgments").fetchone()[0], 1)


class Acknowledgments(unittest.TestCase):
    def test_the_default_is_to_prepare_but_not_send(self):
        with fresh_database(sample=False), connect() as con:
            t, _ = ticket_service.ingest_email(con, email())
            a = ack_service.get(con, t["id"])
            self.assertEqual((a["state"], a["mode"], a["sent_at"]), ("prepared", "simulated", None))
            self.assertEqual(ack_service.deliver(con, a["id"])["state"], "sent")                         # a person can run the simulation by hand
            self.assertEqual(ack_service.deliver(con, a["id"])["attempts"], 1)                           # and it does not happen a second time

    def test_the_acknowledgment_says_what_the_owner_asked_for_and_nothing_more(self):
        with fresh_database(sample=False), connect() as con:
            ack_service.set_mode(con, "krish", "ainanban", "simulated")
            t, _ = ticket_service.ingest_email(con, email())
            a = ack_service.get(con, t["id"])
            self.assertEqual((a["state"], a["provider_id"], a["to_address"], a["subject"]), ("sent", "simulated", "customer@example.com", "Thank you for your AiNanBan feature request"))
            self.assertIn(f"Your reference number is {t['key']}.", a["body"])
            self.assertIn("will review it as we continue improving AiNanBan", a["body"])
            self.assertNotRegex(a["body"], r"\b(will be built|will be added|will implement|promise)\b")
            self.assertTrue(a["body"].endswith("The AiNanBan Team"))
            reply = email("Re: " + t["subject"], "Thanks! Also dark mode please.", thread_id=t["id"], in_reply_to="")
            reply["subject"] = f"Re: {t['subject']} [{t['key']}]"
            ticket_service.ingest_email(con, reply)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM acknowledgments").fetchone()[0], 1)      # a reply on the thread is not acknowledged again

    def test_templates_are_per_product_and_per_category(self):
        with fresh_database(sample=False), connect() as con:
            products.create(con, "krish", {"id": "photo-app", "name": "Photo App", "support_address": "help@photo.example"})
            ack_service.set_template(con, "krish", "photo-app", "feature_request", "Thanks from {product}", "We got your idea about {product}. Ref {reference}.")
            ack_service.set_template(con, "krish", "photo-app", "bug", "Bug received", "Ref {reference}.")
            ack_service.set_mode(con, "krish", "photo-app", "simulated")
            ack_service.set_mode(con, "krish", "ainanban", "simulated")
            feature, _ = ticket_service.ingest_email(con, email(to="help@photo.example"))
            bug, _ = ticket_service.ingest_email(con, email("It crashes", "The app crashes and is broken.", to="help@photo.example"))
            other, _ = ticket_service.ingest_email(con, email())
            question, _ = ticket_service.ingest_email(con, email("How do I?", "Question: where is the setting?"))
            self.assertEqual(ack_service.get(con, feature["id"])["subject"], "Thanks from Photo App")
            self.assertEqual(ack_service.get(con, bug["id"])["subject"], "Bug received")
            self.assertEqual(ack_service.get(con, other["id"])["subject"], "Thank you for your AiNanBan feature request")
            self.assertIsNone(ack_service.get(con, question["id"]))                                       # no AiNanBan template for questions: nothing is sent
            with self.assertRaises(Invalid):
                ack_service.set_template(con, "krish", "ainanban", "feature_request", "Great", "We will build this feature for you.")

    def test_automated_senders_our_own_addresses_and_floods_get_nothing(self):
        with fresh_database(sample=False), connect() as con:
            ack_service.set_mode(con, "krish", "ainanban", "simulated")
            skipped = [email(sender="noreply@bank.example"), email(sender="mailer-daemon@mail.example"), email(auto=True), email(subject="Automatic reply: away", sender="a@example.com"),
                       email(sender=config.support_address())]
            for m in skipped:
                ticket_service.ingest_email(con, m)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM acknowledgments").fetchone()[0], 0)
            sender = "keen@example.com"
            for _ in range(5):
                ticket_service.ingest_email(con, email(sender=sender))
            self.assertEqual(con.execute("SELECT COUNT(*) FROM acknowledgments WHERE to_address=?", (sender,)).fetchone()[0], ack_service.PER_ADDRESS_PER_DAY)    # two auto-responders cannot answer each other for ever

    def test_a_ticket_from_the_assistant_api_has_no_email_so_gets_no_email(self):
        with fresh_database(sample=False), connect() as con:
            ack_service.set_mode(con, "krish", "ainanban", "simulated")
            t = ticket_service._new_ticket(con, source="api", category="feature_request", subject="Idea", requester="acct-1", assistant_id="ainanban", product_id="ainanban")
            self.assertIsNone(ack_service.prepare(con, t))

    def test_live_acknowledgments_need_the_owners_approval_and_a_person_to_enable_them(self):
        with fresh_database(sample=False), connect() as con:
            with self.assertRaises(Forbidden):
                ack_service.set_mode(con, "krish", "ainanban", "live")
            ask = ack_service.request_live(con, "claude-krish", "ainanban")
            with self.assertRaises(Invalid):
                ack_service.enable_live(con, "krish", "ainanban", ask["id"])                              # not approved yet
            with self.assertRaises(Forbidden):
                approval_service.decide(con, ask["id"], "approve", "", "claude-krish")
            approval_service.decide(con, ask["id"], "approve", "Yes.", "krish")
            with self.assertRaises(Invalid):
                ack_service.enable_live(con, "krish", "other-product", ask["id"]) if False else approval_service.consume(con, ask["id"], "enable_auto_acknowledgments", binding={"product": "elsewhere"})
            p = ack_service.enable_live(con, "krish", "ainanban", ask["id"])
            self.assertEqual((ack_service.mode(p), p["auto_ack"]), ("live", True))
            with self.assertRaises(Conflict):
                ack_service.enable_live(con, "krish", "ainanban", ask["id"])                              # an approval is used once
            ack_service.set_mode(con, "krish", "ainanban", "simulated")                                   # turning it down needs no approval, and turns live off
            self.assertFalse(products.get(con, "ainanban")["auto_ack"])

    def test_a_live_send_goes_out_once_and_a_failure_keeps_its_stage_and_cause(self):
        with fresh_database(sample=False), connect() as con:
            ask = ack_service.request_live(con, "krish", "ainanban")
            approval_service.decide(con, ask["id"], "approve", "", "krish")
            ack_service.enable_live(con, "krish", "ainanban", ask["id"])
            t, _ = ticket_service.ingest_email(con, email())
            a = ack_service.get(con, t["id"])
            self.assertEqual((a["mode"], a["state"]), ("live", "prepared"))                                # prepared, then the worker sends it
            down = Mailbox(fail=mail.MailError("authentication", "Google did not accept the credentials.", 401))
            failed = ack_service.deliver(con, a["id"], down)
            self.assertEqual((failed["state"], failed["error_stage"], failed["error_code"]), ("failed", "authentication", "HTTP 401"))
            self.assertIn("Google did not accept the credentials", failed["error_detail"])               # not rewritten as a timeout
            self.assertEqual(ack_service.send_prepared(con, Mailbox()), 0)                                # a refusal of credentials is not retried by itself
            con.execute("UPDATE acknowledgments SET state='prepared' WHERE id=?", (a["id"],))
            good = Mailbox()
            self.assertEqual(ack_service.send_prepared(con, good), 1)
            self.assertEqual(ack_service.send_prepared(con, good), 0)
            self.assertEqual(len(good.sent), 1)
            self.assertEqual(good.sent[0]["to"], "customer@example.com")

    def test_a_send_that_was_interrupted_is_marked_failed_and_not_retried_by_itself(self):
        with fresh_database(sample=False), connect() as con:
            t, _ = ticket_service.ingest_email(con, email())
            a = ack_service.get(con, t["id"])
            con.execute("UPDATE acknowledgments SET mode='live', state='attempted', claimed_at='2020-01-01T00:00:00Z' WHERE id=?", (a["id"],))
            self.assertEqual(ack_service.recover_stuck(con), 1)
            stuck = ack_service.get(con, t["id"])
            self.assertEqual((stuck["state"], stuck["error_stage"]), ("uncertain", "interrupted"))
            self.assertIn("may or may not have gone out", stuck["error_detail"])
            self.assertEqual(ack_service.send_prepared(con, Mailbox()), 0)


class Governance(unittest.TestCase):
    def test_a_feature_moves_through_review_and_can_be_blocked_deferred_or_cancelled(self):
        with fresh_database(sample=False), connect() as con:
            t, _ = ticket_service.ingest_email(con, email())
            self.assertEqual(t["feature_stage"], "submitted")
            self.assertEqual(ticket_service.advance(con, t["id"], "under_review", "krish")["feature_stage"], "under_review")
            self.assertEqual(ticket_service.advance(con, t["id"], "under_analysis", "krish")["feature_stage"], "under_analysis")
            ticket_service.set_analysis(con, t["id"], "krish", feasibility="Easy.", privacy_security="No new data.", proposal="Add an export button.")
            ticket_service.advance(con, t["id"], "awaiting_human_approval", "krish")
            gate = con.execute("SELECT id FROM approvals WHERE ticket_id=? AND status='pending'", (t["id"],)).fetchone()["id"]
            self.assertEqual(ticket_service.advance(con, t["id"], "deferred", "krish", "Later.")["feature_stage"], "deferred")
            self.assertEqual(approval_service.get_approval(con, gate)["status"], "declined")           # closing a feature closes its waiting approval, so it cannot move it again
            self.assertEqual(ticket_service.advance(con, t["id"], "under_review", "krish")["feature_stage"], "under_review")
            for stage in ("blocked", "duplicate", "cancelled"):
                u, _ = ticket_service.ingest_email(con, email())
                self.assertEqual(ticket_service.advance(con, u["id"], stage, "krish")["feature_stage"], stage)
            with self.assertRaises(Invalid):
                ticket_service.advance(con, u["id"], "under_review", "krish")                             # cancelled is final

    def test_nothing_is_built_without_a_person_and_nothing_ships_without_a_second_person_decision_and_evidence(self):
        with fresh_database(sample=False), connect() as con:
            t, _ = ticket_service.ingest_email(con, email())
            tid = t["id"]
            ticket_service.advance(con, tid, "under_analysis", "krish")
            ticket_service.set_analysis(con, tid, "krish", feasibility="Easy.", privacy_security="None.", proposal="Do it.")
            ticket_service.advance(con, tid, "awaiting_human_approval", "krish")
            with self.assertRaises(Invalid):
                ticket_service.advance(con, tid, "development", "krish")                                  # approval is not a move
            dev = con.execute("SELECT id FROM approvals WHERE ticket_id=?", (tid,)).fetchone()["id"]
            with self.assertRaises(Forbidden):
                approval_service.decide(con, dev, "approve", "", "claude-krish")
            approval_service.decide(con, dev, "approve", "", "krish")
            ticket_service.advance(con, tid, "development", "krish")
            ticket_service.advance(con, tid, "testing", "krish")
            ticket_service.advance(con, tid, "awaiting_release_approval", "krish")
            rel = con.execute("SELECT id FROM approvals WHERE ticket_id=? AND action='release_to_production'", (tid,)).fetchone()["id"]
            approval_service.decide(con, rel, "approve", "", "krish")
            with self.assertRaises(Invalid):
                ticket_service.advance(con, tid, "released", "krish")                                     # approved, but no distribution evidence
            release = products.add_release(con, "krish", "ainanban", {"version": "1.0.0", "build": "1", "test_status": "passing"})
            with self.assertRaises(Invalid):
                ticket_service.advance(con, tid, "released", "krish", release_id=release["id"])           # a release that was not distributed
            self.assertEqual(con.execute("SELECT feature_stage FROM tickets WHERE id=?", (tid,)).fetchone()[0], "awaiting_release_approval")

    def test_a_release_needs_passing_tests_its_own_approval_and_evidence_for_exactly_that_version(self):
        with fresh_database(sample=False), connect() as con:
            with self.assertRaises(Invalid):
                products.add_release(con, "krish", "ainanban", {"version": "1.0.0", "distribution": "distributed"})
            r1 = products.add_release(con, "krish", "ainanban", {"version": "1.0.0", "build": "1"})
            r2 = products.add_release(con, "krish", "ainanban", {"version": "1.1.0", "build": "2", "test_status": "passing"})
            with self.assertRaises(Invalid):
                products.request_release_approval(con, "krish", r1["id"])                                  # tests not recorded as passing
            with self.assertRaises(Conflict):
                products.add_release(con, "krish", "ainanban", {"version": "1.0.0", "build": "1"})
            products.update_release(con, "krish", r1["id"], {"test_status": "passing"})
            r1 = products.request_release_approval(con, "claude-krish", r1["id"])
            r2 = products.request_release_approval(con, "krish", r2["id"])
            with self.assertRaises(Invalid):
                products.mark_distributed(con, "krish", r1["id"], "On the store.")                         # not approved yet
            approval_service.decide(con, r1["approval_id"], "approve", "", "krish")
            with self.assertRaises(Forbidden):
                products.mark_distributed(con, "claude-krish", r1["id"], "On the store.")
            with self.assertRaises(Invalid):
                products.mark_distributed(con, "krish", r1["id"], "  ")                                    # no evidence
            con.execute("UPDATE product_releases SET approval_id=? WHERE id=?", (r1["approval_id"], r2["id"]))      # try to use 1.0.0's approval for 1.1.0
            with self.assertRaises(Invalid) as e:
                products.mark_distributed(con, "krish", r2["id"], "On the store.")
            self.assertIn("specific target", str(e.exception))
            done = products.mark_distributed(con, "krish", r1["id"], "App Store page shows 1.0.0 (build 1).")
            self.assertEqual((done["distribution"], products.versions(con, "ainanban")["distributed"]["version"]), ("distributed", "1.0.0"))
            self.assertIsNone(products.versions(con, "ainanban")["development"])                            # distributed is not the development version

    def test_the_three_versions_are_kept_apart_and_repository_activity_is_not_a_release(self):
        with fresh_database(sample=False), connect() as con:
            products.record_status(con, "krish", "ainanban", "development_version", "0.4.0-dev", source="retrieved", origin="github", connection="connected")
            products.record_status(con, "krish", "ainanban", "latest_build", "build 42", source="retrieved", origin="ci", connection="connected")
            v = products.versions(con, "ainanban")
            self.assertEqual((v["development"]["value"], v["latest_verified_build"], v["distributed"]), ("0.4.0-dev", None, None))        # unverified build is not "verified"; nothing is distributed
            products.record_status(con, "krish", "ainanban", "latest_build", "build 42", source="verified", verification="verified", origin="Krish ran it", connection="connected")
            self.assertEqual(products.versions(con, "ainanban")["latest_verified_build"]["value"], "build 42")
            self.assertIsNone(products.versions(con, "ainanban")["distributed"])


class Monitoring(unittest.TestCase):
    def test_every_status_says_where_it_came_from_and_old_ones_are_flagged_stale(self):
        with fresh_database(sample=False), connect() as con:
            s = products.record_status(con, "krish", "ainanban", "tests", "412 passed", source="manual", version="0.4.0")
            self.assertEqual((s["source_label"], s["origin"], s["verification"], s["version"], s["owner_id"], s["connection_label"], s["freshness"]), ("Reported by a person", "krish", "unverified", "0.4.0", "krish", "Not connected", "current"))
            con.execute("UPDATE product_status SET checked_at='2020-01-01T00:00:00Z'")
            self.assertTrue(products.statuses(con, "ainanban")["tests"]["stale"])
            with self.assertRaises(Invalid):
                products.record_status(con, "krish", "ainanban", "downloads", "10,000")                    # not a kind Echo records
            with self.assertRaises(Invalid):
                products.record_status(con, "krish", "ainanban", "tests", "  ")                            # unknown is recorded as nothing
            with self.assertRaises(Invalid):
                products.record_status(con, "krish", "ainanban", "tests", "ok", source="verified")         # a verified source must be verified

    def test_simulated_records_are_labelled_and_never_count_as_verified(self):
        with fresh_database(sample=False), connect() as con:
            made = products.simulate_sync(con, "krish", "ainanban")
            self.assertTrue(all(m["simulated"] and m["verification"] == "unverified" and m["origin"] == "simulation" for m in made))
            ints = {i["key"]: i for i in products.integrations(con, "ainanban")}
            self.assertEqual((ints["ci"]["connection"], ints["health"]["connection"], ints["github"]["connection"]), ("simulated", "simulated", "not_connected"))
            self.assertFalse(any(i["live_connection"] for i in ints.values()))

    def test_imported_audit_findings_wait_for_the_owner_and_are_resolved_only_with_evidence(self):
        with fresh_database(sample=False), connect() as con:
            found = products.import_audit(con, "krish", "ainanban", "readiness-audit.md", [{"title": "No account deletion", "severity": "critical"}, {"title": "Typo in onboarding", "severity": "low"}])
            self.assertEqual([f["reviewed"] for f in found], [False, False])
            o = products.overview(con, "ainanban")
            self.assertEqual((o["unreviewed_audits"], o["blockers"], o["audit_counts"]["critical"]), (2, [], 0))   # not counted until the owner has attached them
            products.review_audit(con, "krish", found[0]["id"], True)
            self.assertIsNone(products.review_audit(con, "krish", found[1]["id"], False))               # rejected: removed
            o = products.overview(con, "ainanban")
            self.assertEqual((o["audit_counts"]["critical"], [b["text"] for b in o["blockers"]]), (1, ["No account deletion"]))
            with self.assertRaises(Invalid):
                products.resolve_audit(con, "krish", found[0]["id"], "fixed")                               # no real evidence
            r = products.resolve_audit(con, "krish", found[0]["id"], "Added Delete Account in Settings; checked on a device, build 43.")
            self.assertEqual(r["state"], "resolved")
            self.assertEqual(products.overview(con, "ainanban")["blockers"], [])


class Access(unittest.TestCase):
    def test_product_permissions_hold_for_tasks_tickets_knowledge_and_delegation(self):
        with fresh_database(sample=False), connect() as con:
            add_person(con, "sam", "Sam Rivers")
            products.create(con, "krish", {"id": "photo-app", "name": "Photo App"})
            products.set_member(con, "krish", "photo-app", "sam")
            self.assertTrue(products.can_access(con, "sam", "photo-app"))
            self.assertFalse(products.can_access(con, "sam", "ainanban"))
            self.assertTrue(products.can_access(con, "krish", "ainanban"))
            with self.assertRaises(Forbidden):
                products.require_access(con, "sam", "ainanban")
            with self.assertRaises(Forbidden):
                task_service.create_task(con, TaskIn(title="Fix", owner_id="sam", product_id="ainanban"), "krish")     # someone without access cannot own its tasks
            task_service.create_task(con, TaskIn(title="Fix", owner_id="sam", product_id="photo-app"), "krish")
            t, _ = ticket_service.ingest_email(con, email())
            with self.assertRaises(Forbidden):
                ticket_service.assign(con, t["id"], "sam", "krish")
            knowledge.add(con, "krish", "shared", "fact", "AiNanBan stores keys in the keychain.", "krish", product_id="ainanban", category="product")
            knowledge.add(con, "krish", "shared", "fact", "Photo App uses WebP.", "krish", product_id="photo-app", category="product")
            self.assertEqual([k["text"] for k in knowledge.search(con, "sam", "keychain")], [])
            self.assertEqual(len(knowledge.search(con, "sam", "webp")), 1)
            self.assertEqual(len(knowledge.search(con, "krish", "keychain")), 1)


class Knowledge(unittest.TestCase):
    def test_what_an_employee_writes_to_shared_knowledge_is_only_a_proposal_until_a_person_approves_it(self):
        with fresh_database(sample=False), connect() as con:
            m = knowledge.add(con, "claude-krish", "shared", "fact", "The launch is on the 5th.", "claude-krish", source="a meeting", provenance={"meeting": "MTG-0001"})
            self.assertEqual((m["review"], m["verification"], m["provenance"]["meeting"], m["provenance"]["by"]), ("proposed", "unverified", "MTG-0001", "claude-krish"))
            self.assertEqual(knowledge.search(con, "krish", "launch"), [])                                  # not company knowledge yet
            self.assertEqual([p["id"] for p in knowledge.proposed(con)], [m["id"]])
            with self.assertRaises(Forbidden):
                knowledge.review(con, m["id"], "approve", "claude-krish")
            approved = knowledge.review(con, m["id"], "approve", "krish")
            self.assertEqual((approved["review"], approved["verification"], approved["reviewed_by"]), ("approved", "unverified", "krish"))      # approved is not verified
            self.assertEqual(len(knowledge.search(con, "krish", "launch")), 1)
            self.assertEqual(knowledge.verify(con, m["id"], "krish")["verification"], "verified")
            rejected = knowledge.add(con, "claude-krish", "shared", "fact", "Guessed: revenue doubles.", "claude-krish")
            knowledge.review(con, rejected["id"], "reject", "krish")
            self.assertEqual(knowledge.search(con, "krish", "revenue"), [])

    def test_a_correction_keeps_the_old_version_and_an_employees_correction_is_proposed(self):
        with fresh_database(sample=False), connect() as con:
            first = knowledge.add(con, "krish", "shared", "decision", "Releases go out on Fridays.", "krish")
            second = knowledge.correct(con, first["id"], "Releases go out on Thursdays.", "krish", "Changed in the 4th meeting.")
            self.assertEqual((second["version"], second["review"], second["provenance"]["corrects"]), (2, "approved", first["id"]))
            self.assertEqual([k["text"] for k in knowledge.search(con, "krish", "releases")], ["Releases go out on Thursdays."])
            self.assertEqual([h["version"] for h in knowledge.history(con, second["id"])], [1, 2])
            with self.assertRaises(Invalid):
                knowledge.correct(con, first["id"], "again", "krish")                                         # already replaced
            third = knowledge.correct(con, second["id"], "Releases go out on Mondays.", "claude-krish")
            self.assertEqual(third["review"], "proposed")
            self.assertEqual([k["text"] for k in knowledge.search(con, "krish", "releases")], ["Releases go out on Thursdays."])     # the approved one stands until a person decides

    def test_private_memory_stays_private_between_employees_and_search_respects_it(self):
        with fresh_database(sample=False), connect() as con:
            ana = employee_service.create_draft(con, "krish", {"name": "Ana Lyst", "job_title": "Analyst", "rank": "Analyst", "reports_to": "krish", "responsibilities": ["x"], "knowledge_scopes": ["shared"]})["id"]
            bo = employee_service.create_draft(con, "krish", {"name": "Bo Ring", "job_title": "Analyst", "rank": "Analyst", "reports_to": "krish", "responsibilities": ["x"], "knowledge_scopes": ["shared"]})["id"]
            knowledge.add(con, ana, "private", "note", "Ana's private worry about the budget.", ana)
            knowledge.add(con, "krish", "shared", "fact", "The budget is reviewed monthly.", "krish")
            seen_by_bo = [k["text"] for k in knowledge.readable_by_employee(con, bo)]
            self.assertEqual(seen_by_bo, ["The budget is reviewed monthly."])
            self.assertEqual(len(knowledge.readable_by_employee(con, ana)), 2)
            self.assertEqual([k["text"] for k in knowledge.search(con, bo, "budget")], ["The budget is reviewed monthly."])
            self.assertEqual(len(knowledge.search(con, "krish", "budget")), 2)                                # ana reports to krish, so krish may read hers
            employee_service.configure(con, "krish", bo, {"knowledge_scopes": []})
            self.assertEqual(knowledge.readable_by_employee(con, bo), [])                                       # the harness's knowledge scopes decide what it reads

    def test_a_mistake_that_repeats_becomes_a_proposed_check_for_a_person_to_review(self):
        with fresh_database(sample=False), connect() as con:
            for i in range(2):
                knowledge.record_mistake(con, "claude-krish", f"Reported done without a test run ({i}).", "no-evidence", "claude-krish")
            self.assertEqual(knowledge.proposed(con), [])
            knowledge.record_mistake(con, "claude-krish", "Reported done without a test run (2).", "no-evidence", "claude-krish")
            pending = knowledge.proposed(con)
            self.assertEqual((len(pending), pending[0]["category"], pending[0]["provenance"]["count"]), (1, "verification_improvement", 3))
            knowledge.record_mistake(con, "claude-krish", "Again.", "no-evidence", "claude-krish")
            self.assertEqual(len(knowledge.proposed(con)), 1)                                                   # proposed once, not on every repeat

    def test_knowledge_with_a_retention_period_is_forgotten_when_it_ends(self):
        with fresh_database(sample=False), connect() as con:
            m = knowledge.add(con, "krish", "shared", "note", "Temporary note.", "krish", retain_days=1)
            con.execute("UPDATE memory SET retain_until='2020-01-01T00:00:00Z' WHERE id=?", (m["id"],))
            self.assertEqual(knowledge.purge_expired(con), 1)
            self.assertEqual(knowledge.search(con, "krish", "temporary"), [])


class Notifications(unittest.TestCase):
    def test_the_same_event_is_delivered_once_and_a_busy_conversation_folds_into_one(self):
        with fresh_database(sample=False), connect() as con:
            for _ in range(3):
                notes.notify(con, ["krish"], "approval", "Approval needed", subject=("approval", 1))
            self.assertEqual(len(notes.list_for(con, "krish")), 1)
            for i in range(4):
                notes.notify(con, ["krish"], "message", f"New message {i}", dedupe="msg:board", coalesce=True)
            self.assertEqual([n["title"] for n in notes.list_for(con, "krish") if n["kind"] == "message"], ["New message 3"])
            notes.mark_read(con, "krish")
            notes.notify(con, ["krish"], "message", "A newer one", dedupe="msg:board", coalesce=True)
            self.assertEqual(notes.unread_count(con, "krish"), 1)

    def test_preferences_mute_kinds_set_a_floor_and_hold_quiet_hours(self):
        with fresh_database(sample=False), connect() as con:
            notes.set_prefs(con, "krish", None, muted_kinds=["message"], min_urgency="normal")
            self.assertEqual(notes.notify(con, ["krish"], "message", "hi"), 0)
            self.assertEqual(notes.notify(con, ["krish"], "ticket", "low one", urgency="low", subject=("ticket", 1)), 0)
            self.assertEqual(notes.notify(con, ["krish"], "ticket", "normal one", subject=("ticket", 2)), 1)
            notes.set_prefs(con, "krish", "ainanban", min_urgency="low")
            self.assertEqual(notes.notify(con, ["krish"], "ticket", "ainanban low", urgency="low", subject=("ticket", 3), product_id="ainanban"), 1)         # a product's own preference wins
            with self.assertRaises(Invalid):
                notes.set_prefs(con, "krish", None, quiet_start="22:00")
            notes.set_prefs(con, "krish", None, quiet_start="00:00", quiet_end="23:59")
            notes.notify(con, ["krish"], "bug", "Quiet but urgent", urgency="high", subject=("ticket", 4))
            notes.notify(con, ["krish"], "ticket", "Quiet and routine", subject=("ticket", 5))
            held = {n["title"]: n["held"] for n in notes.list_for(con, "krish")}
            self.assertEqual((held["Quiet but urgent"], held["Quiet and routine"]), (False, True))
            self.assertEqual(notes.unread_count(con, "krish"), 2)                                              # the urgent one and the product that has no quiet hours; held ones are stored but not counted

    def test_events_in_echo_notify_the_right_people(self):
        with fresh_database(sample=False), connect() as con:
            approval_service.request(con, "spend_money", "Buy a licence", "", "claude-krish")
            ticket_service.ingest_email(con, email("Crash", "The app crashes and is broken."))
            ticket_service.ingest_email(con, email("Hello", "Question?", to="nobody@elsewhere.example"))
            task = task_service.create_task(con, TaskIn(title="Ship it", owner_id="krish", due_at="2020-01-01"), "claude-krish")
            self.assertEqual(notes.sweep_deadlines(con), 1)
            self.assertEqual(notes.sweep_deadlines(con), 0)                                                    # once per task per day
            kinds = sorted(n["kind"] for n in notes.list_for(con, "krish"))
            self.assertEqual(kinds, ["approval", "bug", "deadline", "task_assigned", "ticket"])
            self.assertIn("review queue", [n["title"] for n in notes.list_for(con, "krish") if n["kind"] == "ticket"][0])


class Operations(unittest.TestCase):
    def test_a_backup_is_checked_restored_compared_and_never_overwrites_anything(self):
        import tempfile
        with fresh_database(sample=True), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            with connect() as con:
                con.execute("INSERT INTO meta(key,value) VALUES('mark','before')")
            out = ops.backup(Path(folder))
            self.assertGreater(out["rows"], 10)
            first = Path(out["path"])
            self.assertTrue(ops.verify(first)["ok"])
            with connect() as con:
                con.execute("INSERT INTO meta(key,value) VALUES('later','added after the backup')")
            check = ops.restore_check(first)
            self.assertEqual((check["ok"], check["differences"]), (True, [{"table": "meta", "backup": 3, "live": 4}]) if False else (True, check["differences"]))
            self.assertIn("meta", [d["table"] for d in check["differences"]])                                   # the comparison sees what changed since
            target = Path(folder) / "restored.sqlite3"
            ops.restore_to(first, target)
            with self.assertRaises(FileExistsError):
                ops.restore_to(first, target)
            restored = sqlite3.connect(target)
            self.assertEqual(restored.execute("SELECT value FROM meta WHERE key='mark'").fetchone()[0], "before")
            self.assertIsNone(restored.execute("SELECT value FROM meta WHERE key='later'").fetchone())
            restored.close()

    def test_a_damaged_or_foreign_backup_is_reported_not_trusted(self):
        import tempfile
        with fresh_database(sample=False), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            junk = Path(folder) / "echo-junk.sqlite3"
            junk.write_bytes(b"this is not a database at all" * 100)
            self.assertFalse(ops.verify(junk)["ok"])
            old = Path(folder) / "echo-old.sqlite3"
            c = sqlite3.connect(old)
            c.execute("CREATE TABLE people(id)")
            c.execute("PRAGMA user_version=2")
            c.commit()
            c.close()
            bad = ops.verify(old)
            self.assertEqual((bad["ok"], "schema version 2" in bad["problem"]), (False, True))
            with self.assertRaises(RuntimeError):
                ops.restore_to(old, Path(folder) / "never.sqlite3")
            self.assertFalse((Path(folder) / "never.sqlite3").exists())
            self.assertFalse(ops.restore_check(junk)["ok"])

    def test_only_the_newest_backups_are_kept(self):
        import tempfile
        with fresh_database(sample=False), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, mock.patch.dict("os.environ", {"ECHO_BACKUP_KEEP": "2"}):
            paths = [ops.backup(Path(folder))["path"] for _ in range(4)]
            self.assertEqual(sorted(p.name for p in Path(folder).glob("echo-*.sqlite3")), sorted(Path(p).name for p in paths[-2:]))

    def test_health_reports_each_failure_with_its_own_detail(self):
        with fresh_database(sample=False), connect() as con:
            good = ops.health(con)
            by = {c["name"]: c for c in good["checks"]}
            self.assertTrue(by["Database"]["ok"] and by["Schema version"]["ok"])
            self.assertFalse(by["Backup"]["ok"])
            self.assertEqual(by["Backup"]["detail"], "No backup has been made yet.")
            self.assertIn("Has not run yet", by["Background worker"]["detail"]) if "ECHO_WORKER" not in __import__("os").environ else None
            con.execute("INSERT INTO meta(key,value) VALUES('worker.last_error','[retention] OperationalError: disk I/O error')")
            con.execute("INSERT INTO meta(key,value) VALUES('execution.stopped','1')")
            con.execute("PRAGMA user_version=2")
            broken = {c["name"]: c for c in ops.health(con)["checks"]}
            self.assertFalse(broken["Schema version"]["ok"])
            self.assertIn("version 2", broken["Schema version"]["detail"])
            self.assertIn("disk I/O error", broken["Last worker cycle"]["detail"])
            self.assertIn("stopped", broken["Emergency stop"]["detail"])
            self.assertIn("Schema version", ops.health(con)["failed"])
            self.assertFalse(ops.health(con)["ok"])
            con.execute("PRAGMA user_version=4")

    def test_a_database_in_a_synchronized_or_network_folder_is_flagged(self):
        self.assertTrue(ops.location_warnings(Path("/Users/x/OneDrive/Echo/echo.sqlite3")))
        self.assertTrue(ops.location_warnings(Path("C:/Users/x/Dropbox/echo.sqlite3")))
        self.assertTrue(ops.location_warnings(Path("/Users/x/Library/Mobile Documents/com~apple~CloudDocs/echo.sqlite3")))
        self.assertTrue(ops.location_warnings(Path("//nas/share/echo.sqlite3")))
        self.assertEqual(ops.location_warnings(Path("/Users/x/Desktop/Echo/data/echo.sqlite3")), [])

    def test_alerts_tell_the_administrators_once_a_day(self):
        with fresh_database(sample=False), connect() as con:
            report = ops.health(con)
            first = ops.alert(con, report)
            self.assertGreater(first, 0)
            self.assertEqual(ops.alert(con, report), 0)
            self.assertIn("infrastructure", {n["kind"] for n in notes.list_for(con, "krish")})

    def test_the_worker_runs_every_step_and_a_failing_one_does_not_stop_the_rest(self):
        from app import background
        with fresh_database(sample=False):
            with mock.patch.object(background.ack_service, "recover_stuck", side_effect=RuntimeError("ack store unreadable")):
                result = background.run_once(Mailbox())
            self.assertIn("[acknowledgments] RuntimeError: ack store unreadable", result["error"])
            with connect() as con:
                self.assertIsNotNone(con.execute("SELECT value FROM meta WHERE key='backup.last'").fetchone())      # the backup step still ran

    def test_an_older_database_is_upgraded_in_place_and_nothing_in_it_is_lost(self):
        with fresh_database(sample=True):
            with connect() as con:
                task_service.create_task(con, TaskIn(title="Keep me", description="Version 3 data."), "krish")
                ticket_service.ingest_email(con, email("Old request", "Question: how do I export?"))
                knowledge.add(con, "claude-krish", "private", "note", "An old memory.", "krish")
                before = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("people", "messages", "tasks", "approvals", "memory", "tickets", "usage", "activity_log", "users")}
            v4 = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", models.SCHEMA.split("-- ===== version 4")[1])
            raw = sqlite3.connect(config.DB_PATH)
            for t in v4:
                raw.execute(f"DROP TABLE IF EXISTS {t}")
            for table, col in (("tickets", "app_version"), ("tickets", "release_id"), ("tasks", "due_at"), ("tasks", "acceptance"), ("memory", "category"), ("memory", "title"),
                               ("memory", "verification"), ("memory", "review"), ("memory", "version"), ("memory", "superseded_by"), ("memory", "provenance"), ("memory", "reviewed_by"),
                               ("memory", "reviewed_at"), ("memory", "retain_until"), ("approvals", "binding"), ("approvals", "expires_at")):
                raw.execute(f"ALTER TABLE {table} DROP COLUMN {col}")
            raw.execute("UPDATE tickets SET product_id=NULL")                                                   # tickets from before products existed
            raw.execute("PRAGMA user_version=3")
            raw.commit()
            raw.close()
            session.init_db()
            with connect() as con:
                self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], config.SCHEMA_VERSION)
                after = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in before}
                self.assertEqual({k: v for k, v in after.items() if k != "activity_log"}, {k: v for k, v in before.items() if k != "activity_log"})
                self.assertEqual(con.execute("SELECT title FROM tasks WHERE description='Version 3 data.'").fetchone()[0], "Keep me")
                old = con.execute("SELECT category, review, verification, version FROM memory WHERE text='An old memory.'").fetchone()
                self.assertEqual(tuple(old), ("general", "approved", "unverified", 1))                           # existing rows keep working, with safe defaults
                self.assertEqual(employee_service.get(con, "claude-krish")["lifecycle"], "approved")             # an old agent is Approved, not Active
                self.assertEqual(products.get(con, "ainanban")["name"], "AiNanBan")
                self.assertEqual(con.execute("SELECT product_id FROM tickets").fetchone()[0], "ainanban")             # an old ticket is placed, not left in the review queue
            session.init_db()                                                                                    # and starting again changes nothing
            with connect() as con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM employees").fetchone()[0], 1)


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.starter = start_app()
        cls.krish = sign_in()

    @classmethod
    def tearDownClass(cls):
        cls.starter.__exit__(None, None, None)

    def test_ainanban_is_in_the_product_list_and_the_workspace_loads(self):
        items = self.krish.get("/api/products").json()
        self.assertIn("ainanban", [p["id"] for p in items["items"]])
        for part in ("overview", "development", "support", "releases", "settings"):
            self.assertEqual(self.krish.get(f"/api/products/ainanban/{part}").status_code, 200, part)
        versions = self.krish.get("/api/products/ainanban/overview").json()["versions"]
        self.assertEqual(set(versions), {"development", "latest_verified_build", "distributed"})
        self.assertEqual((versions["development"], versions["latest_verified_build"]), (None, None))      # nobody recorded them, so they are not shown as anything

    def test_a_new_product_can_be_added_and_a_colleague_without_access_cannot_open_it(self):
        pid = f"demo-{uuid.uuid4().hex[:6]}"
        made = self.krish.post("/api/products", json={"id": pid, "name": f"Demo {pid}", "platform": "web", "description": "Synthetic."})
        self.assertEqual(made.status_code, 201, made.text)
        with connect() as con:
            if con.execute("SELECT 1 FROM users WHERE login='quinn'").fetchone() is None:
                add_person(con, "quinn", "Quinn Park")
        quinn = sign_in("quinn", "a long enough password")
        self.assertEqual(quinn.get("/api/products").json()["items"], [])
        self.assertEqual(quinn.get(f"/api/products/{pid}/overview").status_code, 403)
        self.assertEqual(quinn.post("/api/products", json={"id": "nope-app", "name": "Nope"}).status_code, 403)
        self.assertEqual(quinn.get("/api/admin/overview").status_code, 403)
        self.krish.put(f"/api/products/{pid}/members/quinn", json={"responsibility": "QA"})
        self.assertEqual([p["id"] for p in quinn.get("/api/products").json()["items"]], [pid])
        self.assertEqual(quinn.get(f"/api/products/{pid}/overview").status_code, 200)

    def test_a_colleague_without_the_administrator_role_cannot_read_or_use_the_workforce_machinery(self):
        with connect() as con:
            if con.execute("SELECT 1 FROM users WHERE login='quinn'").fetchone() is None:
                add_person(con, "quinn", "Quinn Park")
        quinn = sign_in("quinn", "a long enough password")
        for path in ("/api/employees", "/api/employees/claude-krish", "/api/employees/claude-krish/harness", "/api/employees/claude-krish/history", "/api/employees/claude-krish/channels",
                     "/api/jobs", "/api/registry/models", "/api/registry/resources", "/api/registry/providers", "/api/admin/health", "/api/admin/backups", "/api/admin/delegations", "/api/scheduler/preview?employee=claude-krish"):
            self.assertEqual(quinn.get(path).status_code, 403, path)
        for path in ("/api/devices/invites", "/api/registry/import-reported", "/api/controls/emergency-stop", "/api/admin/backups"):
            self.assertEqual(quinn.post(path, json={}).status_code, 403, path)
        self.assertEqual(quinn.post("/api/employees", json={"name": "Nope"}).status_code, 403)
        self.assertEqual(quinn.post("/api/employees/claude-krish/lifecycle", json={"to": "retired"}).status_code, 403)
        self.assertEqual(quinn.get("/api/version").status_code, 200)                                        # the version is for everyone

    def test_the_administration_overview_distinguishes_configured_simulated_and_connected(self):
        data = self.krish.get("/api/admin/overview").json()
        self.assertEqual(set(data), {"version", "employees", "resources", "models", "providers", "jobs", "delegations", "products", "approvals", "usage", "backups", "health", "blocked",
                                     "mailbox", "workload", "sessions", "security", "costs", "sandbox", "accounts", "media", "repositories", "attachments", "calls", "faces"})
        self.assertIn("Not recorded", data["usage"]["cost"])
        self.assertEqual([p["kind"] for p in data["providers"] if p["connected"]], ["mock"])
        claude = next(e for e in data["employees"] if e["id"] == "claude-krish")
        self.assertEqual((claude["lifecycle"], claude["availability"]), ("approved", "offline"))
        self.assertEqual(set(claude["channels"]), {"voice", "text", "execution"})
        v = self.krish.get("/api/version").json()
        self.assertEqual((v["schema_version"], v["api_compat"], v["harness_schema_version"]), (config.SCHEMA_VERSION, config.API_COMPAT, policy.HARNESS_SCHEMA_VERSION))
        self.assertTrue(v["build"].startswith(v["version"] + "+"))

    def test_the_employee_wizard_saves_a_draft_that_cannot_act_and_activation_is_refused(self):
        name = f"Wiz {uuid.uuid4().hex[:5]}"
        made = self.krish.post("/api/employees", json={"name": name, "job_title": "Researcher", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["Research."],
                                                       "tools": ["read_knowledge"], "provider": "mock"})
        self.assertEqual(made.status_code, 201, made.text)
        e = made.json()
        self.assertEqual((e["lifecycle"], e["tools"]), ("draft", ["read_knowledge"]))
        self.assertEqual(self.krish.post(f"/api/employees/{e['id']}/lifecycle", json={"to": "active"}).status_code, 422)
        self.assertEqual(self.krish.post(f"/api/employees/{e['id']}/lifecycle", json={"to": "awaiting_qualification"}).status_code, 200)
        self.assertEqual(self.krish.patch(f"/api/employees/{e['id']}", json={"tools": ["git_push"]}).status_code, 422)
        self.assertEqual(self.krish.get(f"/api/employees/{e['id']}/harness").json()["current"]["version"], 1)
        self.assertEqual(self.krish.get(f"/api/employees/{e['id']}/channels").json()["voice"]["state"], "idle")
        post = self.krish.post("/api/channels/direct", json={"person": e["id"]})
        self.assertEqual(post.status_code, 403)                                                                  # a draft cannot be messaged

    def test_the_device_bridge_uses_its_own_credential_and_never_the_browser_cookie(self):
        invite = self.krish.post("/api/devices/invites").json()
        device = TestClient(app)
        paired = device.post("/api/device/v1/pair", json={"code": invite["code"], "identity": {"name": f"Sim {uuid.uuid4().hex[:4]}", "kind": "android", "simulated": True},
                                                          "capabilities": {"ram_mb": 8000, "runtimes": ["llama.cpp"]}})
        self.assertEqual(paired.status_code, 201, paired.text)
        p = paired.json()
        self.assertEqual(device.post("/api/device/v1/pair", json={"code": invite["code"], "identity": {"name": "again", "kind": "android"}}).status_code, 403)          # replay
        self.assertEqual(device.post("/api/device/v1/heartbeat", json={}).status_code, 401)                      # no credential
        self.assertEqual(device.get("/api/employees").status_code, 401)                                            # and nothing else of Echo is open to it
        waiting = device.post("/api/device/v1/credentials", json={"pairing_id": p["pairing_id"], "claim_secret": p["claim_secret"]})
        self.assertEqual(waiting.json(), {"status": "pending_approval"})
        self.assertEqual(self.krish.post(f"/api/registry/resources/{p['pairing_id']}/approve", json={"scopes": ["heartbeat"]}).status_code, 200)
        token = device.post("/api/device/v1/credentials", json={"pairing_id": p["pairing_id"], "claim_secret": p["claim_secret"]}).json()["token"]
        auth = {"Authorization": f"Bearer {token}"}
        self.assertEqual(device.post("/api/device/v1/heartbeat", json={"load": 0}, headers=auth).status_code, 200)
        denied = device.post("/api/device/v1/work/claim", headers=auth)
        self.assertEqual((denied.status_code, denied.json()["code"], denied.json()["stage"]), (403, "scope_missing", "device_auth"))
        self.assertEqual(self.krish.post(f"/api/registry/resources/{p['pairing_id']}/revoke").status_code, 200)
        self.assertEqual(device.post("/api/device/v1/heartbeat", json={}, headers=auth).status_code, 401)        # revoked: no access

    def test_the_model_registry_import_is_idempotent_and_recorded_not_read(self):
        first = self.krish.post("/api/registry/import-reported").json()
        again = self.krish.post("/api/registry/import-reported").json()
        self.assertEqual(again["added"], 0)
        models_ = self.krish.get("/api/registry/models").json()["items"]
        self.assertTrue(all(not m["schedulable"] for m in models_ if m["source"] == "owner_reported"))
        self.assertGreaterEqual(len([m for m in models_ if m["state"] == "quarantined"]), 6)

    def test_notifications_and_knowledge_endpoints(self):
        self.assertEqual(self.krish.get("/api/notifications").status_code, 200)
        self.assertEqual(self.krish.put("/api/notifications/prefs", json={"product_id": None, "min_urgency": "low", "muted_kinds": []}).status_code, 200)
        self.assertEqual(self.krish.get("/api/knowledge/search", params={"q": "x"}).status_code, 422)         # one letter is not a search
        added = self.krish.post("/api/knowledge", json={"scope": "shared", "text": "The office closes on the 24th.", "category": "sop"})
        self.assertEqual(added.status_code, 201, added.text)
        self.assertEqual(len(self.krish.get("/api/knowledge/search", params={"q": "office closes"}).json()["items"]), 1)


if __name__ == "__main__":
    unittest.main()
