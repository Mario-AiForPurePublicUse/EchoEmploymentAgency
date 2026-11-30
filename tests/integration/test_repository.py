"""Gate F (Product Operations): a product's repository is read, never trusted and never run; what it says is kept apart from what Echo verified; and a failure to read says what failed.

No GitHub account, token or network is used: the reader's transport is a recording stand-in. The five documents are synthetic, written in the shape the AiNanBan repository uses.
Set ECHO_LOCAL_AINANBAN to a local checkout to also parse its real documents (read-only, nothing sent anywhere).
"""
import base64
import json
import os
import re
import time
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
from fastapi.testclient import TestClient
from helpers import PASSWORD, connect, fresh_database, scratch_app, sign_in

from app.connectors import github
from app.core import config
from app.core.errors import Conflict, Failure, Forbidden, Invalid
from app.importers import docs
from app.services import account_service, org_service, product_service, repo_service

SHA1, SHA2 = "a" * 40, "b" * 40


def releases(version="0.4.0", build=4, status="released", limitations=2, extra=()):
    items = [{"version": version, "build": build, "status": status, "title": "About screen", "summary": "Adds an About screen.", "features": ["One", "Two"],
              "limitations": [f"Limit {i}" for i in range(limitations)], "engineering": ["Notes for engineers."]}, *extra]
    return json.dumps({"schema": 1, "compatibility": {"minimumIOS": "18.0"}, "releases": items}, indent=2)


OLDER = {"version": "0.3.0", "build": 3, "status": "released", "title": "Settings", "summary": "Settings.", "features": ["x"], "limitations": [], "engineering": []}
CHANGELOG = "# Changelog\n\n## Compatibility\n\n| | Version |\n| --- | --- |\n\n## 0.4.0 (build 4), 2026-11-29\n\n**About.**\n\n### New Features\n\n- One\n- Two\n\n### Known Limitations\n\n- Limit 0\n\n## 0.3.0 (build 3), 2026-11-28\n\n### Fixes\n\n- Fixed it\n"


def audit(rows=None, verdict="Not ready for public production."):
    rows = rows or [("P1", "Placeholder tabs ship", "Blocker", "Open", "—", "—"), ("E1", "Real inference never run", "Blocker", "Partially implemented", "Build result only", "—"),
                    ("D8", "Tolerant decoding", "High", "Implemented", "`Settings.swift`", "`SettingsTests`"), ("S1", "Keychain", "Medium", "Open", "—", "—")]
    body = "\n".join(f"| {i} | {t} | {sev} | {st} | 0.4.0 | {impl} | {tests} | Remaining |" for i, t, sev, st, impl, tests in rows)
    return (f"# Production-readiness audit\n\n| | |\n| --- | --- |\n| **Product** | AiNanBan |\n| **Verdict** | **{verdict}** |\n\n## Status register\n\n"
            f"| ID | Finding | Severity | Status | Version | Implementation evidence | Test evidence | Remaining |\n| --- | --- | --- | --- | --- | --- | --- | --- |\n{body}\n\nMore text.\n")


ROADMAP = "# Roadmap\n\n## Phases\n\n| # | Phase | Status |\n| --- | --- | --- |\n| 1 | Native engine | Written, never run on a device |\n| 2 | Model install | Working in unit tests |\n\n## Later\n"


def testing(swift=152, py=72):
    return f"# Testing\n\nResults below are from 2026-11-29 on the simulator, at version 0.4.0.\n\n### Swift ({swift} tests)\n\ntext\n\n### Python, standard library only ({py} tests)\n\nunverified: nothing on a phone.\n"


DOCS = {"releases": releases(extra=[OLDER]), "changelog": CHANGELOG, "audit": audit(), "roadmap": ROADMAP, "testing": testing()}


class Parsing(unittest.TestCase):
    def test_each_document_is_read_into_plain_data(self):
        r = docs.parse("releases", DOCS["releases"])
        self.assertEqual((r["latest"], r["latest_build"], r["latest_status"], len(r["releases"])), ("0.4.0", 4, "released", 2))
        c = docs.parse("changelog", DOCS["changelog"])
        self.assertEqual((c["latest"], c["entries"][0]["build"], c["entries"][0]["date"], c["entries"][0]["sections"]["New Features"]), ("0.4.0", 4, "2026-11-29", ["One", "Two"]))
        a = docs.parse("audit", DOCS["audit"])
        self.assertEqual((a["count"], a["blockers"], a["verdict"], [f["id"] for f in a["findings"]]), (4, 2, "Not ready for public production.", ["P1", "E1", "D8", "S1"]))
        self.assertEqual(a["by_status"], {"open": 2, "partially implemented": 1, "implemented": 1})
        self.assertEqual([p["phase"] for p in docs.parse("roadmap", DOCS["roadmap"])["phases"]], ["Native engine", "Model install"])
        t = docs.parse("testing", DOCS["testing"])
        self.assertEqual((t["total_tests"], t["results_date"], t["results_version"], [s["name"] for s in t["suites"]]), (224, "2026-11-29", "0.4.0", ["Swift", "Python, standard library only"]))

    def test_a_suite_heading_with_a_note_after_the_count_still_counts(self):
        """Found against the real AiNanBan documents: its heading became "### Swift (393 tests, plus 1 that only runs on a physical iPhone)" and the reader refused it."""
        text = "# Testing\n\nResults below are from 2026-11-29 on the simulator, at version 0.5.0.\n\n### Swift (393 tests, plus 1 that only runs on a physical iPhone)\n\nx\n\n### Python (72 tests)\n"
        t = docs.parse("testing", text)
        self.assertEqual([(s["name"], s["tests"]) for s in t["suites"]], [("Swift", 393), ("Python", 72)])
        self.assertEqual(t["total_tests"], 465)

    def test_a_document_of_the_wrong_shape_is_invalid_and_says_where(self):
        cases = [("releases", "{not json", "line 1"), ("releases", json.dumps({"schema": 2, "releases": []}), "schema"), ("releases", json.dumps({"schema": 1, "releases": []}), "no releases"),
                 ("releases", releases(extra=[{**OLDER, "version": "0.5.0"}]), "newest first"), ("releases", releases(build=-1), "build"), ("releases", releases(version="four"), "version number"),
                 ("releases", releases().replace('"features": [', '"features": [3,'), "list of text"), ("releases", '{"schema": 1, "releases": [{"version": "1.0.0", "build": NaN}]}', "NaN"),
                 ("changelog", "# nothing\n", "version headings"), ("changelog", CHANGELOG + "\n## 0.4.0 (build 9), 2026-01-01\n", "more than once"),
                 ("audit", "# Audit\n\nno table\n", "status register"), ("audit", audit([("P1", "a", "High", "Open", "—", "—"), ("P1", "b", "High", "Open", "—", "—")]), "twice"),
                 ("audit", audit([("not-an-id", "a", "High", "Open", "—", "—")]), "not an audit identifier"), ("roadmap", "# Roadmap\n", "phases table"), ("testing", "# Testing\n", "suite headings")]
        for kind, text, expected in cases:
            with self.assertRaises(docs.Invalid, msg=f"{kind}: {expected}") as e:
                docs.parse(kind, text)
            self.assertIn(expected.lower(), str(e.exception).lower(), (kind, str(e.exception)))
        for text in ("a\x00b", "x" * (docs.MAX_BYTES + 1)):
            with self.assertRaises(docs.Invalid):
                docs.parse("changelog", text)
        with self.assertRaises(docs.Invalid):
            docs.parse("sbom", "x")

    def test_nothing_in_a_document_is_run_rendered_or_followed(self):
        hostile = releases().replace("About screen", "<script>alert(1)</script> {{7*7}} $(rm -rf /) __import__('os').system('echo owned') [x](file:///etc/passwd)")
        parsed = docs.parse("releases", hostile)
        self.assertIn("<script>", parsed["releases"][0]["title"])                                       # it is text, kept as text
        self.assertIn("{{7*7}}", parsed["releases"][0]["title"])
        for name in ("docs.py", "__init__.py"):
            source = (config.ROOT / "backend" / "app" / "importers" / name).read_text(encoding="utf-8")
            for banned in (r"\beval\(", r"\bexec\(", r"subprocess", r"os\.system", r"pickle", r"yaml\.load", r"__import__", r"(?<!re\.)\bcompile\(", r"urllib", r"requests", r"open\("):
                self.assertIsNone(re.search(banned, re.sub(r'"""[\s\S]*?"""', "", source)), (name, banned))      # the readers only handle text they are given

    def test_the_github_reader_has_no_way_to_write(self):
        source = (config.ROOT / "backend" / "app" / "connectors" / "github.py").read_text(encoding="utf-8")
        self.assertEqual(sorted(set(re.findall(r'(?:method\s*=|"|\()(POST|PUT|PATCH|DELETE)\b', source))), [])
        self.assertEqual([m for m in dir(github.Reader) if not m.startswith("_")], ["checks", "file", "head"])
        with self.assertRaises(github.GitHubError) as e:
            github._urllib("POST", github.API + "/repos/a/b/issues", {})
        self.assertEqual(e.exception.code, "read_only")


class Changes(unittest.TestCase):
    def test_what_matters_in_a_changed_document_is_marked(self):
        old = docs.parse("audit", audit())
        new = docs.parse("audit", audit([("P1", "Placeholder tabs ship", "High", "Implemented", "x", "—"), ("D8", "Tolerant decoding", "High", "Implemented", "x", "`T`"), ("N1", "A new one", "Low", "Open", "—", "—")], "Ready."))
        changes = {(c["key"], c["field"]): c for c in docs.diff("audit", old, new)}
        self.assertTrue(changes[("E1", "finding")]["material"])
        self.assertIn("AUDIT IDENTIFIER NOT KEPT", changes[("E1", "finding")]["why"])                  # E1 and S1 disappeared
        self.assertIn(("S1", "finding"), changes)
        self.assertTrue(changes[("P1", "status")]["material"] and changes[("P1", "severity")]["material"])
        self.assertFalse(changes[("N1", "finding")]["material"])                                        # a new finding is only news
        warning = changes[("P1", "evidence")]
        self.assertTrue(warning["material"] and "no test evidence" in warning["why"])                  # "Implemented" with nothing behind it is called out
        self.assertTrue(changes[("verdict", "text")]["material"])
        self.assertEqual(docs.diff("audit", None, new)[0]["change"], "first")

    def test_releases_and_tests_going_the_wrong_way_are_material(self):
        old = docs.parse("releases", releases(extra=[OLDER]))
        new = docs.parse("releases", releases(version="0.3.1", build=3, status="draft", limitations=0, extra=[{**OLDER, "version": "0.3.0"}]))
        got = {(c["key"], c["field"]): c for c in docs.diff("releases", old, new)}
        self.assertTrue(got[("0.4.0", "release")]["material"])                                          # removed
        self.assertTrue(got[("latest", "version")]["material"])                                         # went backwards
        old_t, new_t = docs.parse("testing", testing(152, 72)), docs.parse("testing", testing(140, 80))
        got = {c["key"]: c for c in docs.diff("testing", old_t, new_t)}
        self.assertTrue(got["Swift"]["material"] and "fell" in got["Swift"]["why"])
        self.assertFalse(got["Python, standard library only"]["material"])
        self.assertEqual(docs.diff("testing", old_t, old_t), [])

    def test_a_document_that_only_reworded_has_no_material_change(self):
        old = docs.parse("releases", releases())
        new = docs.parse("releases", releases().replace("Adds an About screen.", "Adds a new About screen."))
        changes = docs.diff("releases", old, new)
        self.assertEqual([c["field"] for c in changes], ["summary"])
        self.assertFalse(any(c["material"] for c in changes))


def reply(status=200, body=b"", **headers):
    return status, {k.replace("_", "-").lower(): str(v) for k, v in headers.items()}, body if isinstance(body, bytes) else body.encode()


class Pretend:
    """A GitHub that can be made to say anything, and that remembers every request."""
    def __init__(self, files=None, sha=SHA1, checks=None, fail=None):
        self.files, self.sha, self.checks, self.fail, self.log = dict(DOCS_AT(DOCS if files is None else files)), sha, checks if checks is not None else [{"name": "tests", "status": "completed", "conclusion": "success", "completed_at": "2026-11-29T10:00:00Z"}], fail or {}, []

    def __call__(self, method, url, headers):
        self.log.append((method, url.replace(github.API, ""), headers))
        path = url.replace(github.API, "")
        for needle, answer in self.fail.items():
            if needle in path:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        if "/commits/" in path and path.endswith("/check-runs?per_page=100"):
            return reply(200, json.dumps({"check_runs": self.checks}))
        if "/commits/" in path:
            return reply(200, self.sha, x_ratelimit_remaining=58, x_ratelimit_reset=int(time.time()) + 3000)
        m = re.search(r"/contents/(.+?)\?ref=", path)
        if m:
            if m.group(1) not in self.files:
                return reply(404, '{"message":"Not Found"}')
            text = self.files[m.group(1)]
            return reply(200, json.dumps({"type": "file", "encoding": "base64", "content": base64.b64encode(text.encode()).decode(), "size": len(text.encode()), "sha": "blob" + str(abs(hash(text)))[:8]}))
        return reply(404, "{}")

    def paths(self):
        return [p for _, p, _ in self.log]


def DOCS_AT(files):
    return {docs.KINDS[k]: v for k, v in files.items()}


class Adapter(unittest.TestCase):
    def test_every_request_is_a_get_for_one_of_the_known_files_with_the_minimum_headers(self):
        t = Pretend()
        r = github.Reader(token="", transport=t)
        self.assertEqual(r.head("owner/repo", "main"), SHA1)
        self.assertEqual(r.file("owner/repo", "docs/audit.md", SHA1)["text"], DOCS["audit"])
        self.assertEqual(r.checks("owner/repo", SHA1)[0]["conclusion"], "success")
        self.assertEqual({m for m, _, _ in t.log}, {"GET"})
        self.assertNotIn("Authorization", t.log[0][2])                                                  # no token configured: none sent
        self.assertEqual(t.log[0][2]["Accept"], "application/vnd.github.sha")
        self.assertEqual(t.log[0][2]["X-GitHub-Api-Version"], "2022-11-28")
        self.assertEqual(r.rate["remaining"], 58)
        with_token = github.Reader(token="ghp_secretvalue", transport=Pretend())
        t2 = Pretend()
        github.Reader(token="ghp_secretvalue", transport=t2).head("owner/repo", "main")
        self.assertEqual(t2.log[0][2]["Authorization"], "Bearer ghp_secretvalue")
        for bad in (lambda: r.file("owner/repo", "../../etc/passwd", SHA1), lambda: r.file("owner/repo", "src/secret.py", SHA1), lambda: r.head("not a repo", "main"),
                    lambda: r.head("owner/repo", "main; rm -rf /"), lambda: r.head("owner/repo/../x", "main")):
            with self.assertRaises(github.GitHubError):
                bad()
        self.assertEqual(len(t.log), 3)                                                                  # the refused ones never reached the network
        self.assertIsNone(github.Reader(token="", transport=Pretend(files={})).file("owner/repo", "docs/audit.md", SHA1))

    def test_each_way_github_can_fail_is_reported_with_its_stage_code_and_words(self):
        def failing(answer):
            return github.Reader(token="", transport=Pretend(fail={"/commits/": answer}))

        expect = [(reply(401, "{}"), ("auth", "bad_credentials")), (reply(404, "{}"), ("lookup", "not_found")), (reply(500, "oops"), ("api", "http_500")),
                  (reply(200, "<html>not a sha</html>"), ("api", "unexpected_answer")), (ConnectionRefusedError(61, "Connection refused"), None)]
        for answer, codes in expect[:4]:
            with self.assertRaises(github.GitHubError) as e:
                failing(answer).head("o/r", "main")
            self.assertEqual((e.exception.stage, e.exception.code), codes)
        net = github.Reader(token="", transport=lambda m, u, h: (_ for _ in ()).throw(github.GitHubError("network", "unreachable", "ConnectionRefusedError: [Errno 61] Connection refused")))
        with self.assertRaises(github.GitHubError) as e:
            net.head("o/r", "main")
        self.assertEqual((e.exception.stage, e.exception.code, "ConnectionRefusedError" in e.exception.detail), ("network", "unreachable", True))
        reset = int(time.time()) + 1800
        with self.assertRaises(github.GitHubError) as e:
            failing(reply(403, '{"message":"API rate limit exceeded"}', x_ratelimit_remaining=0, x_ratelimit_reset=reset)).head("o/r", "main")
        self.assertEqual((e.exception.stage, e.exception.code, e.exception.retry_at), ("rate_limit", "exhausted", float(reset)))
        with self.assertRaises(github.GitHubError) as e:
            failing(reply(429, "slow down", retry_after=120)).head("o/r", "main")
        self.assertEqual(e.exception.stage, "rate_limit")
        self.assertTrue(time.time() + 100 < e.exception.retry_at < time.time() + 140)                    # Retry-After is honoured
        for body, code in ((json.dumps({"type": "dir", "encoding": "", "size": 1}), "not_a_file"), (json.dumps({"type": "file", "encoding": "base64", "content": "AA==", "size": github.MAX_FILE + 1}), "too_large"),
                           (json.dumps({"type": "file", "encoding": "base64", "content": base64.b64encode(b"\xff\xfe\xfa").decode(), "size": 3}), "not_text")):
            with self.assertRaises(github.GitHubError) as e:
                github.Reader(token="", transport=lambda m, u, h, b=body: reply(200, b)).file("o/r", "docs/audit.md", SHA1)
            self.assertEqual(e.exception.code, code)


def product(con, pid="ainanban"):
    return pid


class Importing(unittest.TestCase):
    def test_a_document_waits_for_a_person_and_accepting_updates_the_products_records_with_their_source(self):
        with fresh_database(sample=False), connect() as con:
            r = repo_service.import_text(con, "krish", "ainanban", "releases", DOCS["releases"], revision=SHA1, origin="github:o/r")
            self.assertEqual((r["state"], r["changes"][0]["change"]), ("pending_review", "first"))
            self.assertIsNone(repo_service.current(con, "ainanban", "releases"))                         # not accepted, so not current
            self.assertEqual(product_service.statuses(con, "ainanban").get("development_version"), None)
            done = repo_service.review(con, "krish", r["id"], True, "Looks right.")
            self.assertEqual(done["state"], "accepted")
            st = product_service.statuses(con, "ainanban")["development_version"]
            self.assertEqual((st["source"], st["verification"], st["version"]), ("imported", "unverified", "0.4.0"))                    # reported, not verified
            self.assertIn("release/releases.json @ aaaaaaa", st["origin"])
            self.assertIn("reported as “released”", st["value"])
            v = product_service.versions(con, "ainanban")
            self.assertEqual((v["distributed"], v["latest_verified_build"]), (None, None))              # a release entry in a document is not a distribution, nor a verified build
            self.assertEqual(repo_service.current(con, "ainanban", "releases")["revision"], SHA1)
            again = repo_service.import_text(con, "krish", "ainanban", "releases", DOCS["releases"], revision=SHA1)
            self.assertTrue(again["unchanged"])                                                         # the same text is not reviewed twice

    def test_an_invalid_document_is_kept_as_such_and_cannot_be_accepted(self):
        with fresh_database(sample=False), connect() as con:
            r = repo_service.import_text(con, "krish", "ainanban", "audit", "# Audit\n\nno table\n", revision=SHA1)
            self.assertEqual(r["state"], "invalid")
            self.assertIn("status register", r["problem"])
            with self.assertRaises(Conflict):
                repo_service.review(con, "krish", r["id"], True)

    def test_only_a_person_decides_and_a_decision_is_final(self):
        with fresh_database(sample=False), connect() as con:
            r = repo_service.import_text(con, "krish", "ainanban", "roadmap", ROADMAP, revision=SHA1)
            with self.assertRaises(Forbidden):
                repo_service.review(con, "claude-krish", r["id"], True)
            self.assertEqual(repo_service.review(con, "krish", r["id"], False, "not now")["state"], "rejected")
            with self.assertRaises(Conflict):
                repo_service.review(con, "krish", r["id"], True)
            self.assertIsNone(repo_service.current(con, "ainanban", "roadmap"))

    def test_audit_identifiers_must_be_kept_unless_a_person_says_otherwise_and_why(self):
        with fresh_database(sample=False), connect() as con:
            first = repo_service.import_text(con, "krish", "ainanban", "audit", DOCS["audit"], revision=SHA1)
            repo_service.review(con, "krish", first["id"], True)
            renumbered = audit([("A1", "Placeholder tabs ship", "Blocker", "Open", "—", "—"), ("E1", "Real inference never run", "Blocker", "Partially implemented", "x", "—"),
                                ("D8", "Tolerant decoding", "High", "Implemented", "x", "`T`"), ("S1", "Keychain", "Medium", "Open", "—", "—")])
            second = repo_service.import_text(con, "krish", "ainanban", "audit", renumbered, revision=SHA2)
            self.assertEqual(second["material"] >= 1, True)
            with self.assertRaises(Invalid) as e:
                repo_service.review(con, "krish", second["id"], True)
            self.assertIn("P1", str(e.exception))
            with self.assertRaises(Invalid):
                repo_service.review(con, "krish", second["id"], True, acknowledge_lost_ids=True)         # a reason is required too
            self.assertEqual(repo_service.review(con, "krish", second["id"], True, "P1 was split into A1 on purpose.", acknowledge_lost_ids=True)["state"], "accepted")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM decision_log WHERE kind='repository_import'").fetchone()[0], 2)          # both decisions are on record
            readiness = product_service.statuses(con, "ainanban")["readiness"]
            self.assertEqual((readiness["source"], readiness["verification"]), ("imported", "unverified"))


class Refreshing(unittest.TestCase):
    def source(self, con, pid="ainanban"):
        return repo_service.add_source(con, "krish", pid, "owner/ainanban", "main")["id"]

    def test_a_refresh_reads_the_five_documents_at_one_commit_and_the_ci_result_and_records_where_and_when(self):
        with fresh_database(sample=False), connect() as con:
            sid = self.source(con)
            self.assertEqual(repo_service.sources(con, "ainanban")[0]["freshness"]["state"], "unavailable")      # registered, never read
            t = Pretend()
            out = repo_service.refresh(con, "krish", sid, github.Reader(token="", transport=t))
            self.assertEqual((out["state"], out["revision"], sorted(d["kind"] for d in out["imported"])), ("refreshed", SHA1, sorted(docs.PARSERS)))
            self.assertTrue(all(f"ref={SHA1}" in p for p in t.paths() if "/contents/" in p))             # every file at the same exact commit, not at "main"
            src = repo_service.sources(con, "ainanban")[0]
            self.assertEqual((src["last_revision"], src["freshness"]["state"], src["last_error"]), (SHA1, "current", ""))
            self.assertTrue(src["last_success_at"])
            ci = product_service.statuses(con, "ainanban")["ci"]
            self.assertEqual((ci["source"], ci["verification"], ci["connection"], ci["version"]), ("retrieved", "verified", "connected", SHA1[:7]))   # what Echo itself retrieved: verified
            self.assertIn("1 check runs", ci["value"])
            self.assertIsNone(repo_service.current(con, "ainanban", "audit"))                            # nothing is trusted until reviewed
            facts = repo_service.facts(con, "ainanban")
            self.assertEqual({k: (v["state"], v["pending_review"]) for k, v in facts["documents"].items()}, {k: ("unavailable", 1) for k in docs.PARSERS})
            for i in repo_service.imports(con, "ainanban"):
                repo_service.review(con, "krish", i["id"], True)
            self.assertEqual({k: v["state"] for k, v in repo_service.facts(con, "ainanban")["documents"].items()}, {k: "reported" for k in docs.PARSERS})

    def test_nothing_is_fetched_again_when_the_commit_has_not_changed_and_only_what_is_new_is_read_when_it_has(self):
        with fresh_database(sample=False), connect() as con:
            sid = self.source(con)
            t = Pretend()
            repo_service.refresh(con, "krish", sid, github.Reader(token="", transport=t))
            before = len(t.log)
            again = repo_service.refresh(con, "krish", sid, github.Reader(token="", transport=t))
            self.assertEqual((again["state"], again["imported"]), ("up_to_date", []))
            self.assertEqual(len(t.log) - before, 1)                                                     # one cheap question: where does the branch point?
            t.sha = SHA2
            t.files = DOCS_AT({**DOCS, "testing": testing(160, 72)})
            moved = repo_service.refresh(con, "krish", sid, github.Reader(token="", transport=t))
            changed = {d["kind"]: d["unchanged"] for d in moved["imported"]}
            self.assertEqual(changed, {"releases": True, "changelog": True, "audit": True, "roadmap": True, "testing": False})       # four texts were identical: nothing new to review
            self.assertEqual(len(repo_service.imports(con, "ainanban", "pending_review")), 6)

    def test_a_failure_halfway_keeps_what_was_read_and_says_exactly_what_failed(self):
        with fresh_database(sample=False), connect() as con:
            sid = self.source(con)
            t = Pretend(fail={"audit.md": reply(502, "bad gateway")})
            with self.assertRaises(Failure) as e:
                repo_service.refresh(con, "krish", sid, github.Reader(token="", transport=t))
            self.assertEqual((e.exception.stage, e.exception.code), ("api", "http_502"))
            src = repo_service.sources(con, "ainanban")[0]
            self.assertEqual(src["last_error"], "[api/http_502] GitHub answered 502: bad gateway")           # the real cause, not "unavailable"
            self.assertEqual(src["freshness"]["state"], "unavailable")                                    # it never succeeded, so nothing is claimed
            self.assertEqual(sorted(i["kind"] for i in repo_service.imports(con, "ainanban")), ["changelog", "releases"])       # what was read before the failure is kept
            self.assertIn("Reading owner/ainanban failed at api", con.execute("SELECT text FROM activity_log WHERE kind='repository_refresh_failed'").fetchone()[0])
            ok = repo_service.refresh(con, "krish", sid, github.Reader(token="", transport=Pretend()))          # recovery: the next refresh simply works
            self.assertEqual((ok["state"], repo_service.sources(con, "ainanban")[0]["last_error"]), ("refreshed", ""))
            t2 = Pretend(sha=SHA2, fail={"/commits/": ConnectionRefusedError(61, "Connection refused")})
            with self.assertRaises(ConnectionRefusedError):
                github.Reader(token="", transport=t2).head("o/r", "main")
            down = github.Reader(token="", transport=lambda m, u, h: (_ for _ in ()).throw(github.GitHubError("network", "unreachable", "ConnectionRefusedError: [Errno 61] Connection refused")))
            with self.assertRaises(Failure) as e:
                repo_service.refresh(con, "krish", sid, down)
            self.assertEqual((e.exception.stage, e.exception.code, e.exception.status), ("network", "unreachable", 502))
            src = repo_service.sources(con, "ainanban")[0]
            self.assertEqual(src["freshness"]["state"], "stale")                                         # it did succeed before, so the old facts are shown, labelled stale, with the reason
            self.assertIn("ConnectionRefusedError", src["freshness"]["why"])

    def test_a_rate_limit_is_waited_out_not_hammered(self):
        with fresh_database(sample=False), connect() as con:
            sid = self.source(con)
            reset = int(time.time()) + 1800
            t = Pretend(fail={"/commits/": reply(403, '{"message":"API rate limit exceeded"}', x_ratelimit_remaining=0, x_ratelimit_reset=reset)})
            with self.assertRaises(Failure) as e:
                repo_service.refresh(con, "krish", sid, github.Reader(token="", transport=t))
            self.assertEqual((e.exception.stage, e.exception.status), ("rate_limit", 429))
            self.assertTrue(repo_service.sources(con, "ainanban")[0]["rate_limited"])
            calls = len(t.log)
            with self.assertRaises(Failure) as e:
                repo_service.refresh(con, "krish", sid, github.Reader(token="", transport=t))
            self.assertEqual(e.exception.code, "rate_limited")
            self.assertEqual(len(t.log), calls)                                                         # GitHub was not asked again
            con.execute("UPDATE repo_sources SET rate_limit_until='2020-01-01T00:00:00Z'")
            self.assertEqual(repo_service.refresh(con, "krish", sid, github.Reader(token="", transport=Pretend()))["state"], "refreshed")

    def test_stale_means_old_or_failed_and_a_missing_document_is_noted_not_invented(self):
        with fresh_database(sample=False), connect() as con:
            sid = self.source(con)
            out = repo_service.refresh(con, "krish", sid, github.Reader(token="", transport=Pretend(files={k: v for k, v in DOCS.items() if k != "roadmap"})))
            self.assertIn("docs/roadmap.md does not exist", " ".join(out["notes"]))
            self.assertNotIn("roadmap", [d["kind"] for d in out["imported"]])
            con.execute("UPDATE repo_sources SET last_success_at='2020-01-01T00:00:00Z'")
            self.assertEqual(repo_service.sources(con, "ainanban")[0]["freshness"]["state"], "stale")
            self.assertEqual(repo_service.facts(con, "ainanban")["documents"]["roadmap"]["state"], "unavailable")
            no_runs = repo_service.refresh(con, "krish", sid, github.Reader(token="", transport=Pretend(sha=SHA2, checks=[])))
            self.assertIn("no check runs", " ".join(no_runs["notes"]))

    def test_a_repository_is_a_valid_name_registered_once_by_a_person(self):
        with fresh_database(sample=False), connect() as con:
            for bad in ("nope", "a/b/c", "../x", "a b/c", "-/-" * 40):
                with self.assertRaises(Invalid):
                    repo_service.add_source(con, "krish", "ainanban", bad)
            self.source(con)
            with self.assertRaises(Conflict):
                self.source(con)
            with self.assertRaises(Forbidden):
                repo_service.add_source(con, "claude-krish", "ainanban", "owner/other")
            with self.assertRaises(Forbidden):
                repo_service.refresh(con, "claude-krish", 1)


class Consistency(unittest.TestCase):
    def test_two_documents_that_disagree_about_the_newest_version_are_both_shown_with_the_disagreement(self):
        with fresh_database(sample=False), connect() as con:
            ahead = releases(version="0.5.0", build=5, extra=[{**OLDER, "version": "0.4.0", "build": 4}])
            for kind, text in (("releases", ahead), ("changelog", CHANGELOG)):
                repo_service.review(con, "krish", repo_service.import_text(con, "krish", "ainanban", kind, text, revision=SHA1)["id"], True)
            note = repo_service.facts(con, "ainanban")["inconsistencies"][0]
            self.assertIn("0.5.0", note)
            self.assertIn("0.4.0", note)
            self.assertIn("does not choose", note)


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = scratch_app()
        cls.starter = cls.scratch.__enter__()
        cls.krish = sign_in()
        with connect() as con:
            org_service.create_person(con, id="mira", name="Mira", kind="human", job_title="x", rank="Analyst", reports_to="krish")
            con.execute("INSERT INTO users(login,person_id,role) VALUES('mira','mira','user')")
            account_service.set_password(con, "mira", PASSWORD)
        cls.mira = sign_in("mira")

    @classmethod
    def tearDownClass(cls):
        repo_service.use_reader(None)
        cls.scratch.__exit__(None, None, None)

    def test_the_repository_screen_data_and_who_may_use_it(self):
        base = "/api/products/ainanban/repository"
        self.assertEqual(self.krish.get(base).status_code, 200)
        self.assertEqual(self.mira.get(base).status_code, 403)                                           # not a member of the product
        self.assertEqual(self.mira.post(base + "/sources", json={"owner_repo": "o/r"}).status_code, 403)
        added = self.krish.post(base + "/sources", json={"owner_repo": "owner/route-test", "branch": "main"})
        self.assertEqual(added.status_code, 201)
        sid = added.json()["id"]
        self.assertEqual(self.krish.post(base + "/sources", json={"owner_repo": "bad"}).status_code, 422)
        repo_service.use_reader(lambda: github.Reader(token="", transport=Pretend()))
        refreshed = self.krish.post(f"{base}/sources/{sid}/refresh")
        self.assertEqual((refreshed.status_code, refreshed.json()["state"]), (200, "refreshed"))
        pending = self.krish.get(base + "/imports?state=pending_review").json()["items"]
        self.assertEqual(len(pending), 5)
        self.assertNotIn("document", pending[0])                                                         # the text itself is not sent to the list
        iid = pending[0]["id"]
        self.assertEqual(self.mira.post(f"{base}/imports/{iid}/review", json={"accept": True}).status_code, 403)
        self.assertEqual(self.krish.post(f"{base}/imports/{iid}/review", json={"accept": True}).status_code, 200)
        local = self.krish.post(base + "/imports", json={"kind": "roadmap", "text": ROADMAP})
        self.assertEqual((local.status_code, local.json()["state"]), (201, "pending_review"))
        self.assertEqual(self.krish.post(base + "/imports", json={"kind": "sbom", "text": "x"}).status_code, 422)
        self.assertEqual(self.krish.post(f"{base}/sources/999/refresh").status_code, 403)
        repo_service.use_reader(lambda: github.Reader(token="", transport=Pretend(fail={"/commits/": reply(500, "boom")})))
        failed = self.krish.post(f"{base}/sources/{sid}/refresh")
        self.assertEqual((failed.status_code, failed.json()["stage"], failed.json()["code"]), (502, "api", "http_500"))      # the real stage and code reach the screen


@unittest.skipUnless(os.environ.get("ECHO_LOCAL_AINANBAN"), "set ECHO_LOCAL_AINANBAN to a local checkout of the AiNanBan repository to parse its real documents (read-only)")
class RealDocuments(unittest.TestCase):
    def test_the_real_documents_of_the_local_checkout_parse(self):
        root = Path(os.environ["ECHO_LOCAL_AINANBAN"])
        for kind, rel in docs.KINDS.items():
            parsed = docs.parse(kind, (root / rel).read_text(encoding="utf-8"))
            self.assertTrue(parsed, kind)
        audit_ = docs.parse("audit", (root / docs.KINDS["audit"]).read_text(encoding="utf-8"))
        self.assertTrue({"P1", "E1"} <= {f["id"] for f in audit_["findings"]})
        self.assertEqual(audit_["count"], len(audit_["findings"]))


if __name__ == "__main__":
    unittest.main()
