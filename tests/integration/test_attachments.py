"""Gate G (Customer Support Security): files that arrive with support email are untrusted until proven otherwise, and nothing about them is believed, run, rendered or served as described.

Every file here is made by the test (nothing downloaded, nothing from a real sender). The "malware" is the industry's harmless EICAR test string, and the "programs" are a few bytes
that begin the way a program does.
"""
import io
import json
import os
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
from helpers import connect, fresh_database, scratch_app, sign_in

from app import background
from app.core import config
from app.core.errors import Forbidden, NotFound
from app.services import account_service, attachment_service as att, org_service, product_service, ticket_service

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PDF = b"%PDF-1.4\n%fake but fine\n"
EXE = b"MZ\x90\x00" + b"\x00" * 200
ELF = b"\x7fELF\x02\x01\x01" + b"\x00" * 100
MACHO = b"\xcf\xfa\xed\xfe" + b"\x00" * 100
CANARY = b"CANARY-INSIDE-THE-FILE"


def ticket(con, product="ainanban"):
    m = {"message_id": "<a1@customer.example>", "thread_id": "t1", "in_reply_to": "", "references": [], "from_addr": "carol@customer.example", "to_addr": config.support_address(),
         "mailbox": config.support_address(), "subject": "Please help", "body": "I have a problem.", "at": "2026-11-27T12:00:00Z"}
    t, _ = ticket_service.ingest_email(con, m)
    return t["id"]


def make_zip(entries: dict, **flags) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            for k, v in flags.items():
                setattr(info, k, v)
            z.writestr(info, data)
    return buf.getvalue()


def encrypted(data: bytes) -> bytes:
    """The same archive with the "encrypted" bit set on every entry (the library will not write one, so the bytes are changed)."""
    raw = bytearray(data)
    for sig, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = raw.find(sig)
        while at != -1:
            raw[at + offset] |= 0x1
            at = raw.find(sig, at + 4)
    return bytes(raw)


class Names(unittest.TestCase):
    def test_a_name_is_only_text_and_is_cleaned_before_it_is_shown(self):
        cases = {"../../etc/passwd": "passwd", "..\\..\\Windows\\system.ini": "system.ini", "/etc/shadow": "shadow", "C:\\Users\\x\\y.txt": "y.txt", "report\u202egnp.exe": "reportgnp.exe",
                 "a\x00b.txt": "ab.txt", "CON.txt": "_CON.txt", "nul": "_nul", " .hidden ": "hidden", "name:stream.txt": "namestream.txt", "": "attachment", "....": "attachment",
                 "<img src=x onerror=alert(1)>.png": "img src=x onerror=alert(1).png", "tab\there.txt": "tabhere.txt", "Ünïcödé 日本.pdf": "Ünïcödé 日本.pdf"}
        for raw, expected in cases.items():
            self.assertEqual(att.safe_name(raw), expected, repr(raw))
        long = att.safe_name("x" * 300 + ".pdf")
        self.assertTrue(len(long) <= 100 and long.endswith(".pdf"))

    def test_the_stored_name_is_random_in_a_folder_nobody_serves_and_never_holds_the_senders_name(self):
        with fresh_database(sample=False), connect() as con:
            tid = ticket(con)
            a = att.receive(con, tid, "../../../etc/passwd", "image/png", PNG)
            b = att.receive(con, tid, "../../../etc/passwd", "image/png", PNG)                          # the same name and content again
            self.assertNotEqual(a["id"], b["id"])
            self.assertRegex(a["id"], r"^[0-9a-f]{32}$")
            stored = [p for p in att.root().rglob("*") if p.is_file()]
            self.assertEqual(sorted(p.name for p in stored), sorted([a["id"], b["id"]]))                 # nothing on disk is named by the sender
            self.assertTrue(all(att.root() in p.parents and "passwd" not in str(p.relative_to(att.root())) for p in stored))
            self.assertNotIn(config.FRONTEND_DIR, att.root().parents)                                    # outside everything the web server serves
            if os.name != "nt":
                self.assertEqual(stored[0].stat().st_mode & 0o077, 0)                                    # readable by this account only
            self.assertEqual((a["original_name"], a["safe_name"]), ("../../../etc/passwd", "passwd"))   # shown as text, never used as a path


class Types(unittest.TestCase):
    def test_the_type_comes_from_the_bytes_and_only_a_short_list_is_accepted(self):
        with fresh_database(sample=False), connect() as con:
            tid = ticket(con)
            good = {"photo.png": (PNG, "image/png"), "photo.jpg": (JPG, "image/jpeg"), "doc.pdf": (PDF, "application/pdf"), "notes.txt": (b"just some plain text\n", "text/plain"),
                    "data.csv": (b"a,b,c\n1,2,3\n", "text/csv"), "data.json": (b'{"a": 1}', "application/json"), "anim.gif": (b"GIF89a" + b"\x00" * 20, "image/gif")}
            for name, (data, declared) in good.items():
                r = att.receive(con, tid, name, declared, data)
                self.assertEqual(r["state"], "clean", (name, r["reason"]))
        with fresh_database(sample=False), connect() as con:
            tid = ticket(con)
            bad = {"photo.png": (EXE, "image/png"), "doc.pdf": (b"<!DOCTYPE html><html><script>alert(1)</script></html>", "application/pdf"), "x.png": (b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>', "image/png"),
                   "run.txt": (b"#!/bin/sh\nrm -rf /\n", "text/plain"), "linux.bin": (ELF, "application/octet-stream"), "mac.dat": (MACHO, ""), "page.html": (b"<html>hi</html>", "text/html"),
                   "feed.xml": (b'<?xml version="1.0"?><a/>', "text/xml"), "mystery.bin": (bytes(range(256)) * 4, "application/octet-stream"), "empty.txt": (b"", "text/plain"),
                   "word.docx": (make_zip({"[Content_Types].xml": "<x/>", "word/document.xml": "<w/>"}), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
            for name, (data, declared) in bad.items():
                r = att.receive(con, tid, name, declared, data)
                self.assertEqual(r["state"], "rejected", (name, r["reason"]))
                self.assertFalse(r["downloadable"])
            self.assertEqual([p for p in att.root().rglob("*") if p.is_file()], [])                      # a refused file is not kept at all
            self.assertEqual(con.execute("SELECT COUNT(*) FROM attachments WHERE state='rejected'").fetchone()[0], len(bad))      # but it is on record

    def test_a_declared_type_that_disagrees_with_the_content_is_noted_and_the_content_decides(self):
        with fresh_database(sample=False), connect() as con:
            r = att.receive(con, ticket(con), "photo.jpg", "image/jpeg", PNG)
            self.assertEqual((r["state"], r["detected_type"]), ("clean", "image/png"))
            self.assertIn("declared as image/jpeg but the content is image/png", r["reason"])

    def test_limits_on_size_and_count(self):
        with fresh_database(sample=False), connect() as con:
            tid = ticket(con)
            big = att.receive(con, tid, "big.txt", "text/plain", b"x" * (att.MAX_BYTES + 1))
            self.assertEqual(big["state"], "rejected")
            self.assertIn("larger than", big["reason"])
            self.assertEqual([p for p in att.root().rglob("*") if p.is_file()], [])
            for i in range(att.MAX_PER_TICKET):
                self.assertEqual(att.receive(con, tid, f"n{i}.txt", "text/plain", f"note {i}".encode())["state"], "clean")
            over = att.receive(con, tid, "one-more.txt", "text/plain", b"too many")
            self.assertEqual(over["state"], "rejected")
            self.assertIn("already has", over["reason"])


class Archives(unittest.TestCase):
    def check(self, data, ok=False):
        with fresh_database(sample=False), connect() as con:
            r = att.receive(con, ticket(con), "a.zip", "application/zip", data)
            self.assertEqual(r["state"], "clean" if ok else "rejected", r["reason"])
            self.assertEqual([p.name for p in att.root().rglob("*") if p.is_file() and p.name != r["id"]], [])      # nothing was unpacked to disk
            return r

    def test_a_plain_archive_of_accepted_files_is_kept_and_never_unpacked(self):
        self.check(make_zip({"a.txt": "hello", "pics/b.png": PNG}), ok=True)

    def test_an_archive_that_expands_too_much_or_too_fast_is_refused(self):
        r = self.check(make_zip({"zeros.txt": b"\x00" * (att.MAX_EXPANDED + 1)}))
        self.assertRegex(r["reason"], r"expands")
        r = self.check(make_zip({"ratio.txt": b"a" * (3 * 1024 * 1024)}))
        self.assertIn("times", r["reason"])                                                              # a small file that is a thousand times bigger when read
        self.check(make_zip({f"f{i}.txt": "x" for i in range(att.MAX_ENTRIES + 1)}))

    def test_an_archive_with_a_dangerous_entry_is_refused(self):
        for name in ("../evil.txt", "..\\evil.txt", "/etc/cron.d/x", "C:\\Windows\\x.txt", "a/../../b.txt"):
            self.assertIn("leaves the folder", self.check(make_zip({name: "x"}))["reason"], name)
        self.assertIn("encrypted", self.check(encrypted(make_zip({"secret.txt": "x"})))["reason"])
        link = make_zip({"link.txt": "/etc/passwd"}, external_attr=(0o120777 << 16))
        self.assertIn("symbolic link", self.check(link)["reason"])
        for inner in ("inner.zip", "tool.exe", "run.sh", "page.html", "pic.svg"):
            self.assertIn("not accepted", self.check(make_zip({inner: "x"}))["reason"], inner)
        self.assertIn("program or an archive inside", self.check(make_zip({"harmless.txt": EXE}))["reason"])             # a program under a harmless name
        self.assertIn("Office document", self.check(make_zip({"[Content_Types].xml": "<x/>"}))["reason"])
        self.assertIn("not a readable archive", self.check(b"PK\x03\x04" + b"garbage" * 20)["reason"])


class Scanning(unittest.TestCase):
    def tearDown(self):
        att.set_scanner(None)

    def test_the_standard_test_signature_is_caught_and_the_file_is_removed(self):
        with fresh_database(sample=False), connect() as con:
            r = att.receive(con, ticket(con), "eicar.txt", "text/plain", att.EICAR)
            self.assertEqual(r["state"], "rejected")
            self.assertIn("EICAR", r["reason"])
            self.assertEqual([p for p in att.root().rglob("*") if p.is_file()], [])

    def test_a_scanner_that_fails_or_objects_keeps_the_file_out_of_reach(self):
        with fresh_database(sample=False), connect() as con:
            tid = ticket(con)
            att.set_scanner(lambda p: (_ for _ in ()).throw(ConnectionRefusedError("clamd is not running")), "clamav")
            held = att.receive(con, tid, "a.txt", "text/plain", b"fine")
            self.assertEqual((held["state"], held["scanner"], held["downloadable"]), ("quarantined", "clamav", False))
            self.assertIn("ConnectionRefusedError: clamd is not running", held["reason"])               # the real failure, not "unavailable"
            self.assertTrue((att.root() / "quarantine" / held["id"]).exists())
            att.set_scanner(lambda p: ("infected", "Win.Test.Signature"), "clamav")
            self.assertEqual(att.receive(con, tid, "b.txt", "text/plain", b"fine")["state"], "rejected")
            att.set_scanner(lambda p: ("clean", "no signature matched"), "clamav")
            ok = att.receive(con, tid, "c.txt", "text/plain", b"fine")
            self.assertEqual((ok["state"], ok["scanner"]), ("clean", "clamav"))

    def test_the_built_in_check_does_not_claim_to_be_an_antivirus(self):
        with fresh_database(sample=False), connect() as con:
            r = att.receive(con, ticket(con), "a.txt", "text/plain", b"fine")
            self.assertIn("no antivirus engine was used", r["reason"])
            self.assertEqual(r["scanner"], "builtin-structure-1")


class Access(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = scratch_app()
        cls.starter = cls.scratch.__enter__()
        cls.krish = sign_in()

    @classmethod
    def tearDownClass(cls):
        cls.scratch.__exit__(None, None, None)

    def test_a_clean_attachment_downloads_only_as_a_file_with_safe_headers(self):
        with connect() as con:
            tid = ticket(con)
            a = att.receive(con, tid, "../notes <b>.txt", "text/html", b"<h1>not a page</h1> plain words " + CANARY)
        self.assertEqual(a["state"], "clean")
        r = self.krish.get(f"/api/support/tickets/{tid}/attachments/{a['id']}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content, b"<h1>not a page</h1> plain words " + CANARY)
        self.assertEqual(r.headers["content-type"], "application/octet-stream")                         # whatever the sender called it, and whatever it is
        self.assertTrue(r.headers["content-disposition"].startswith("attachment;"))
        self.assertNotIn("..", r.headers["content-disposition"])
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertIn("sandbox", r.headers["content-security-policy"])
        self.assertIn("no-store", r.headers["cache-control"])
        listing = self.krish.get(f"/api/support/tickets/{tid}/attachments").json()
        self.assertEqual([i["safe_name"] for i in listing["items"]], ["notes b.txt"])

    def test_who_may_download_what(self):
        with connect() as con:
            tid, other = ticket(con), None
            quarantined = att.receive(con, tid, "q.txt", "text/plain", b"x")
            con.execute("UPDATE attachments SET state='quarantined' WHERE id=?", (quarantined["id"],))
            deleted = att.receive(con, tid, "d.txt", "text/plain", b"y")
            att.delete(con, tid, deleted["id"], "krish")
            m = {"message_id": "<other@x>", "thread_id": "t9", "in_reply_to": "", "references": [], "from_addr": "dan@customer.example", "to_addr": config.support_address(),
                 "mailbox": config.support_address(), "subject": "Another", "body": "Hello.", "at": "2026-11-27T13:00:00Z"}
            other = ticket_service.ingest_email(con, m)[0]["id"]
            theirs = att.receive(con, other, "theirs.txt", "text/plain", b"z")
        self.assertEqual(self.krish.get(f"/api/support/tickets/{tid}/attachments/{quarantined['id']}").status_code, 403)       # not clean: not downloadable
        self.assertEqual(self.krish.get(f"/api/support/tickets/{tid}/attachments/{deleted['id']}").status_code, 403)
        self.assertEqual(self.krish.get(f"/api/support/tickets/{tid}/attachments/{theirs['id']}").status_code, 404)             # an id from another ticket is not reachable through this one
        self.assertEqual(self.krish.get(f"/api/support/tickets/{tid}/attachments/{'0' * 32}").status_code, 404)
        self.assertEqual(self.krish.get(f"/api/support/tickets/{tid}/attachments/..%2F..%2Fetc%2Fpasswd").status_code, 404)
        from fastapi.testclient import TestClient
        self.assertEqual(TestClient(self.starter.app).get(f"/api/support/tickets/{tid}/attachments").status_code, 401)           # not signed in
        with connect() as con:
            org_service.create_person(con, id="mira", name="Mira", kind="human", job_title="x", rank="Analyst", reports_to="krish")
            con.execute("INSERT INTO users(login,person_id,role) VALUES('mira','mira','user')")
            account_service.set_password(con, "mira", helpers.PASSWORD)
        mira = sign_in("mira")
        self.assertEqual(mira.get(f"/api/support/tickets/{tid}/attachments").status_code, 403)                                  # a user who does not work support

    def test_the_product_of_the_ticket_decides_who_may_see_its_attachments(self):
        with fresh_database(sample=False), connect() as con:
            tid = ticket(con)
            a = att.receive(con, tid, "a.txt", "text/plain", b"x")
            product = con.execute("SELECT product_id FROM tickets WHERE id=?", (tid,)).fetchone()[0]
            self.assertIsNotNone(product)
            org_service.create_person(con, id="outsider", name="Outsider", kind="human", job_title="x", rank="Analyst", reports_to="krish")
            with self.assertRaises(Forbidden):
                att.for_ticket(con, tid, "outsider")
            with self.assertRaises(Forbidden):
                att.open_for_download(con, tid, a["id"], "outsider")
            con.execute("INSERT INTO product_members(product_id,person_id,responsibility) VALUES(?,?,?)", (product, "outsider", "support"))
            self.assertEqual(len(att.for_ticket(con, tid, "outsider")), 1)


class Lifecycle(unittest.TestCase):
    def test_retention_deletes_the_file_and_the_senders_file_name_and_keeps_the_record(self):
        with fresh_database(sample=False), connect() as con:
            tid = ticket(con)
            a = att.receive(con, tid, "invoice from carol.pdf", "application/pdf", PDF)
            path = att.root() / a["id"][:2] / a["id"]
            self.assertTrue(path.exists())
            con.execute("UPDATE attachments SET expires_at='2020-01-01T00:00:00Z' WHERE id=?", (a["id"],))
            self.assertEqual(att.purge_expired(con), 1)
            self.assertFalse(path.exists())
            gone = att.get(con, a["id"])
            self.assertEqual((gone["state"], gone["original_name"], gone["sha256"] == a["sha256"], gone["downloadable"]), ("deleted", "", True, False))
            self.assertEqual(att.purge_expired(con), 0)

    def test_the_background_worker_purges_expired_files(self):
        with fresh_database(sample=False):
            with connect() as con:
                a = att.receive(con, ticket(con), "a.txt", "text/plain", b"x")
                con.execute("UPDATE attachments SET expires_at='2020-01-01T00:00:00Z' WHERE id=?", (a["id"],))
            from app.connectors import mail
            result = background.run_once(mail.NotConfigured("not set up in this test"))
            self.assertNotIn("[attachments]", result["error"])
            with connect() as con:
                self.assertEqual(att.get(con, a["id"])["state"], "deleted")

    def test_a_person_can_delete_one_at_once(self):
        with fresh_database(sample=False), connect() as con:
            tid = ticket(con)
            a = att.receive(con, tid, "a.txt", "text/plain", b"x")
            self.assertEqual(att.delete(con, tid, a["id"], "krish")["state"], "deleted")
            self.assertFalse((att.root() / a["id"][:2] / a["id"]).exists())


class Email(unittest.TestCase):
    def test_attachments_arrive_with_the_message_and_one_bad_file_does_not_lose_the_others_or_the_message(self):
        with fresh_database(sample=False), connect() as con:
            m = {"message_id": "<att@x>", "thread_id": "ta", "in_reply_to": "", "references": [], "from_addr": "erin@customer.example", "to_addr": config.support_address(),
                 "mailbox": config.support_address(), "subject": "See attached", "body": "Screenshots.", "at": "2026-11-27T14:00:00Z",
                 "attachments": [{"filename": "shot.png", "content_type": "image/png", "data": PNG}, {"filename": "run me.exe", "content_type": "application/x-msdownload", "data": EXE},
                                 {"filename": "notes.txt", "content_type": "text/plain", "data": b"words"}, {"filename": None, "content_type": None, "data": None}]}
            ticket_, what = ticket_service.ingest_email(con, m)
            self.assertEqual(what, "created")
            rows = con.execute("SELECT safe_name, state FROM attachments WHERE ticket_id=? ORDER BY created_at, rowid", (ticket_["id"],)).fetchall()
            self.assertEqual([tuple(r) for r in rows][:3], [("shot.png", "clean"), ("run me.exe", "rejected"), ("notes.txt", "clean")])
            again, what = ticket_service.ingest_email(con, m)                                          # the same email delivered twice
            self.assertEqual(what, "duplicate")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM attachments WHERE ticket_id=?", (ticket_["id"],)).fetchone()[0], len(rows))


if __name__ == "__main__":
    unittest.main()
