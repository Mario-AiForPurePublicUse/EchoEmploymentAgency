"""Support by employees later, by hand and by rule today: who may draft in a customer's name, that a draft is never a reply until a person approves it, and that nothing writes as an employee
on its own. A deterministic fixture worker (no model) stands in for a future AI employee.
"""
import unittest

import helpers  # noqa: F401
from helpers import connect, fresh_database, make_working

from app.core import config
from app.core.errors import Forbidden, Invalid
from app.services import employee_service, ticket_service, approval_service, job_service
from app.workers import reference_worker


def mail_in():
    return {"message_id": "<q1@x>", "thread_id": "q1", "in_reply_to": "", "references": [], "from_addr": "carol@customer.example", "to_addr": config.support_address(),
            "mailbox": config.support_address(), "subject": "Dark mode?", "body": "Could you add a dark mode? It would help.", "at": "2026-11-27T12:00:00Z"}


def worker(con, name, tools):
    pid = employee_service.create_draft(con, "krish", {"name": name, "job_title": "Support", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["Draft replies."],
                                                         "provider": "mock", "model_id": "claude-haiku-5-5", "tools": tools})["id"]
    make_working(con, pid)
    return pid


class Drafting(unittest.TestCase):
    def test_an_employee_may_draft_only_with_the_tool_and_only_when_active_and_it_is_never_a_reply_until_a_person_approves(self):
        with fresh_database(sample=False), connect() as con:
            tid = ticket_service.ingest_email(con, mail_in())[0]["id"]
            plain, drafter = worker(con, "No Tool", ["send_message"]), worker(con, "Dana Draft", ["send_message", "draft_reply"])
            con.execute("INSERT INTO product_members(product_id,person_id,responsibility) VALUES('ainanban',?,'support')", (drafter,))
            with self.assertRaises(Forbidden):
                ticket_service.draft_reply(con, tid, "Hello from an employee without the tool.", plain)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM activity_log WHERE kind='tool_denied'").fetchone()[0], 1)             # the refusal is on record
            draft = ticket_service.draft_reply(con, tid, "Thank you; a person will read this.", drafter)
            self.assertEqual((draft["state"], draft["drafted_by"]), ("draft", drafter))
            self.assertEqual(ticket_service.get_ticket(con, tid)["messages"][-1]["drafted_by"], drafter)                               # the screen can say who wrote it
            for who in (drafter, plain, "claude-krish"):
                with self.assertRaises(Forbidden):
                    ticket_service.approve_reply(con, draft["id"], who)                                                            # no employee approves, itself or another
            self.assertEqual(con.execute("SELECT state FROM ticket_messages WHERE id=?", (draft["id"],)).fetchone()[0], "draft")  # nothing changed
            approved = ticket_service.approve_reply(con, draft["id"], "krish")                                                       # the person's approval is the authorization to send
            self.assertEqual(approved["approved_by"], "krish")
            self.assertEqual(approved["state"], "failed")                                                                         # and with no mailbox connected, the real outcome is recorded: it did not go out
            self.assertIn("mailbox", approved["error"].lower())
            human = ticket_service.draft_reply(con, tid, "A person wrote this.", "krish")
            self.assertEqual(human["drafted_by"], "krish")

    def test_a_draft_needs_activation_and_the_ticket_products_access(self):
        import os
        from unittest import mock
        with fresh_database(sample=False), connect() as con:
            tid = ticket_service.ingest_email(con, mail_in())[0]["id"]
            drafter = worker(con, "Dana Draft", ["draft_reply"])
            with mock.patch.dict(os.environ, {"ECHO_ALLOW_ACTIVATION": "0"}), self.assertRaises(Forbidden) as e:
                ticket_service.draft_reply(con, tid, "text", drafter)
            self.assertIn("switched off", str(e.exception))
            with self.assertRaises(Forbidden) as e:
                ticket_service.draft_reply(con, tid, "text", drafter)                                                               # active, but not given this product
            self.assertIn("access to that product", str(e.exception))
            con.execute("INSERT INTO product_members(product_id,person_id,responsibility) VALUES('ainanban',?,'support')", (drafter,))
            self.assertEqual(ticket_service.draft_reply(con, tid, "text", drafter)["drafted_by"], drafter)

    def test_a_worker_that_follows_a_rule_stands_in_for_the_future_employee_and_a_person_adopts_its_text(self):
        with fresh_database(sample=False), connect() as con:
            tid = ticket_service.ingest_email(con, mail_in())[0]["id"]
            fixture = worker(con, "Fixture Dana", ["draft_reply"])
            con.execute("INSERT INTO product_members(product_id,person_id,responsibility) VALUES('ainanban',?,'support')", (fixture,))
            job = job_service.enqueue(con, employee_id=fixture, channel="execution", kind="reference.draft", created_by="krish", payload={"ticket": ticket_service.get_ticket(con, tid)["key"]})
            leased = job_service.claim(con, "w", kinds=("reference.draft",))
            sent = {}

            class Link:                                                                                                          # what the worker's HTTP calls would do, without a server
                def post(self, path, body=None):
                    sent[path.rsplit("/", 1)[-1]] = body
                    return 200, {}

            out = reference_worker.work(Link(), {**leased}, "rule-worker")
            self.assertEqual(out["outcome"], "completed")
            text = sent["complete"]["result"]["draft"]
            self.assertIn("written by rule and not by a model", text)                                                              # it says what it is
            job_service.complete(con, job["id"], leased["lease_token"], sent["complete"]["result"])
            draft = ticket_service.draft_reply(con, tid, text, fixture)                                                            # the fixture's words enter only through the guarded door
            self.assertEqual((draft["state"], draft["drafted_by"]), ("draft", fixture))

    def test_nothing_else_in_echo_writes_an_outgoing_message_in_anyones_name(self):
        import re
        from pathlib import Path
        root = config.ROOT / "backend" / "app"
        writers = sorted(str(p.relative_to(root)) for p in root.rglob("*.py") if re.search(r"_store\([^)]*[\"']out[\"']", p.read_text(encoding="utf-8")))
        self.assertEqual(writers, ["services/ticket_service.py"])                                                                 # one module makes outgoing messages
        text = (root / "services" / "ticket_service.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"_store\([^)]*[\"']out[\"']", text)), 1)                                                 # through one function: draft_reply


if __name__ == "__main__":
    unittest.main()
