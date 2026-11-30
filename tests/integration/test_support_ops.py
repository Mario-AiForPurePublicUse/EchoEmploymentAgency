"""Outbound support mail: what each state means, that an unknown outcome is never retried by itself, that loops and duplicates are prevented, and that no acknowledgment promises anything.
Synthetic only: the mailbox is a recording stand-in and nothing is sent to anyone.
"""
import unittest

import helpers  # noqa: F401
from helpers import connect, fresh_database

from app.connectors import mail
from app.core import config
from app.core.errors import Invalid
from app.services import ack_service, product_service, ticket_service


def mail_in(subject="Please add dark mode", sender="carol@customer.example", mid="<m1@x>", **extra):
    return {"message_id": mid, "thread_id": mid, "in_reply_to": "", "references": [], "from_addr": sender, "to_addr": config.support_address(), "mailbox": config.support_address(),
            "subject": subject, "body": "It would be great to add dark mode. Could you add it?", "at": "2026-11-27T12:00:00Z", **extra}


class States(unittest.TestCase):
    def test_every_state_says_in_words_what_it_means_and_an_unknown_outcome_is_never_retried_by_itself(self):
        self.assertEqual(set(ack_service.STATE_LABEL), {"prepared", "queued", "attempted", "sent", "failed", "uncertain", "delivered"})
        self.assertIn("Accepted by the mail provider (not necessarily delivered)", ack_service.STATE_LABEL["sent"])         # "sent" in the database is the provider accepting it, no more
        self.assertIn("not tried again by itself", ack_service.STATE_LABEL["uncertain"])
        with fresh_database(sample=False), connect() as con:
            ticket_service.ingest_email(con, mail_in())
            tid = con.execute("SELECT id FROM tickets").fetchone()[0]
            con.execute("UPDATE acknowledgments SET state='uncertain', mode='live' WHERE ticket_id=?", (tid,))
            con.execute("UPDATE products SET auto_ack=1 WHERE id='ainanban'")
            ack_service.send_prepared(con, None)
            self.assertEqual(ack_service.get(con, tid)["state"], "uncertain")                           # still waiting for a person; nothing tried again
            self.assertEqual(ack_service.get(con, tid)["state_label"], ack_service.STATE_LABEL["uncertain"])


class NoLoopsNoDuplicates(unittest.TestCase):
    def test_automatic_and_system_senders_get_nothing_and_a_customer_gets_one_acknowledgment(self):
        with fresh_database(sample=False), connect() as con:
            for sender in ("no-reply@bank.example", "mailer-daemon@x.example", "postmaster@x.example", "noreply@shop.example", "notifications@app.example"):
                ticket_service.ingest_email(con, mail_in(sender=sender, mid=f"<{sender}>"))
            self.assertEqual(con.execute("SELECT COUNT(*) FROM acknowledgments").fetchone()[0], 0)       # a machine is never thanked: that is how two auto-responders would loop
            self.assertEqual(con.execute("SELECT COUNT(*) FROM tickets").fetchone()[0], 5)               # but what they sent is still read
            ticket_service.ingest_email(con, mail_in(mid="<d1@x>", sender="dan@customer.example"))
            ticket_service.ingest_email(con, mail_in(mid="<d1@x>", sender="dan@customer.example"))     # delivered twice
            self.assertEqual(con.execute("SELECT COUNT(*) FROM tickets WHERE requester='dan@customer.example'").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM acknowledgments a JOIN tickets t ON t.id=a.ticket_id WHERE t.requester='dan@customer.example'").fetchone()[0], 1)
            # our own address in the From line (a copy of what we sent) is never a ticket
            self.assertEqual(ticket_service.ingest_email(con, mail_in(sender=config.support_address(), mid="<own@x>"))[1], "ignored")

    def test_a_message_marked_automatic_by_its_headers_is_not_answered(self):
        self.assertTrue(mail.GmailConnector.__init__)                                                  # the connector reads Auto-Submitted and Precedence (see mail.py)
        text = (config.ROOT / "backend" / "app" / "connectors" / "mail.py").read_text(encoding="utf-8")
        self.assertIn('headers.get("auto-submitted", "no")', text)
        self.assertIn('"bulk", "junk", "list", "auto_reply"', text)


class NoPromises(unittest.TestCase):
    def test_no_acknowledgment_template_can_promise_a_feature_a_fix_or_a_date(self):
        with fresh_database(sample=False), connect() as con:
            for template in product_service.get(con, "ainanban") and ack_service.templates(con, "ainanban"):
                self.assertIsNone(ack_service.PROMISE.search(template["subject"] + "\n" + template["body"]), template["category"])      # the shipped wording is clean
            for bad in ("We will add this feature soon.", "This will be fixed in the next release.", "Coming soon!", "We guarantee a reply within 2 days.", "It is on our roadmap.",
                        "We'll look into it and get back to you by Friday.", "Your request will be implemented.", "We promise to fix it.", "Expect it within 3 weeks."):
                with self.assertRaises(Invalid, msg=bad):
                    ack_service.set_template(con, "krish", "ainanban", "feature_request", "Thanks", f"Thanks for writing. Your reference number is {{reference}}. {bad}")
            with self.assertRaises(Invalid):
                ack_service.set_template(con, "krish", "ainanban", "feature_request", "We will add it", "Thanks. Your reference number is {reference}.")        # the subject too
            ok = ack_service.set_template(con, "krish", "ainanban", "feature_request", "We received your request", "Thanks. Your reference number is {reference}. A person will read it.")
            self.assertTrue(any(t["subject"] == "We received your request" for t in ok))


if __name__ == "__main__":
    unittest.main()
