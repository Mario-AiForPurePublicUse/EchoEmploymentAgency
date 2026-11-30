"""A product's repository, read: where it is, when it was last read and at which exact commit, and what its own documents say, held for a person to review.

Four words are kept apart everywhere this shows, and none stands in for another:
- unavailable: it has never been read successfully;
- stale: the last attempt failed, or the last success is more than STALE_HOURS old (what is shown may no longer be true);
- reported: what a document in the repository says about the product (a release's status, an audit finding's status, a test count). It is the repository's claim, read at a stated
  commit. It is not checked by Echo;
- verified: something Echo itself retrieved from the authority, such as the commit a branch points at, or the CI result GitHub holds for that commit.
A commit, a tag and a release entry in a document are never a distribution: "distributed" is only ever a release a person recorded with its evidence (product_service).

Nothing is fetched unless a person presses Refresh (no timer, no background job), only the five known documents and the CI result are read, and nothing read is run: see importers/docs.py.
A document that arrives is compared with the one last accepted and waits as "pending review", with every change listed and the material ones marked. Accepting needs a person, and an
audit whose identifiers were not kept can be accepted only with an explicit acknowledgment and a reason. A failure to read is recorded with its stage, code and GitHub's own words, on
the source, and never replaces what was accepted before.
"""
import hashlib
import json
import sqlite3
import time

from app.connectors import github
from app.core.errors import Conflict, Failure, Forbidden, Invalid, NotFound
from app.core.util import now, seconds_since
from app.importers import docs
from app.services import activity_service, org_service, product_service

STALE_HOURS = 24
_reader_factory = github.Reader          # tests put a reader with a pretend transport here; nothing else changes it


def use_reader(factory) -> None:
    global _reader_factory
    _reader_factory = factory or github.Reader


def _human(con: sqlite3.Connection, actor: str, what: str) -> None:
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden(f"Only a person can {what}.")


# --- sources ---------------------------------------------------------------------------------------------------------

def freshness(row: sqlite3.Row | dict) -> dict:
    """unavailable | stale | current, with the reason."""
    if not row["last_success_at"]:
        return {"state": "unavailable", "why": "It has never been read successfully." + (f" The last attempt failed: {row['last_error']}" if row["last_error"] else "")}
    if row["last_error"]:
        return {"state": "stale", "why": f"The last attempt failed, so this is from {row['last_success_at']}: {row['last_error']}"}
    if seconds_since(row["last_success_at"]) > STALE_HOURS * 3600:
        return {"state": "stale", "why": f"It was last read {int(seconds_since(row['last_success_at']) // 3600)} hours ago."}
    return {"state": "current", "why": f"Read at {row['last_success_at']}."}


def _source(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["freshness"] = freshness(row)
    d["rate_limited"] = bool(d["rate_limit_until"] and d["rate_limit_until"] > now())
    return d


def sources(con: sqlite3.Connection, pid: str) -> list[dict]:
    return [_source(r) for r in con.execute("SELECT * FROM repo_sources WHERE product_id=? ORDER BY id", (pid,))]


def add_source(con: sqlite3.Connection, actor: str, pid: str, owner_repo: str, branch: str = "main") -> dict:
    _human(con, actor, "register a repository")
    product_service.get(con, pid)
    try:
        github.Reader._repo(owner_repo)
    except github.GitHubError as err:
        raise Invalid(err.detail) from err
    if con.execute("SELECT 1 FROM repo_sources WHERE product_id=? AND owner_repo=?", (pid, owner_repo)).fetchone():
        raise Conflict("That repository is already registered for this product.")
    cur = con.execute("INSERT INTO repo_sources(product_id,owner_repo,branch) VALUES(?,?,?)", (pid, owner_repo, branch or "main"))
    activity_service.record(con, actor, "repository_registered", "product", pid, f"{org_service.get_person(con, actor)['name']} registered the repository {owner_repo} ({branch or 'main'}) for reading. Nothing was fetched.")
    return _source(con.execute("SELECT * FROM repo_sources WHERE id=?", (cur.lastrowid,)).fetchone())


def _src(con: sqlite3.Connection, sid: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM repo_sources WHERE id=?", (sid,)).fetchone()
    if row is None:
        raise NotFound("There is no such repository.")
    return row


def remove_source(con: sqlite3.Connection, actor: str, sid: int) -> None:
    _human(con, actor, "remove a repository")
    src = _src(con, sid)
    con.execute("UPDATE repo_sources SET enabled=0 WHERE id=?", (sid,))
    activity_service.record(con, actor, "repository_removed", "product", src["product_id"], f"{org_service.get_person(con, actor)['name']} stopped reading {src['owner_repo']}. What was already accepted stays.")


# --- documents -------------------------------------------------------------------------------------------------------

def current(con: sqlite3.Connection, pid: str, kind: str) -> dict | None:
    """The last accepted reading of this kind of document, with where it came from."""
    row = con.execute("SELECT * FROM repo_imports WHERE product_id=? AND kind=? AND state='accepted' ORDER BY id DESC LIMIT 1", (pid, kind)).fetchone()
    return {**_import(row), "parsed": json.loads(row["parsed"])} if row else None


def _import(row: sqlite3.Row, with_text: bool = False) -> dict:
    d = dict(row)
    d["changes"] = json.loads(d["changes"])
    d["material"] = sum(1 for c in d["changes"] if c["material"])
    d["parsed"] = json.loads(d["parsed"]) if d["state"] != "invalid" else {}
    if not with_text:
        d.pop("document")
    return d


def import_text(con: sqlite3.Connection, actor: str, pid: str, kind: str, text: str, *, source_id: int | None = None, revision: str = "local", origin: str = "pasted or local file") -> dict:
    """A document arrives, from a repository or from a person (a local file, a paste). It is read, compared with the last accepted one, and held for review. Nothing in it is run."""
    product_service.get(con, pid)
    if kind not in docs.PARSERS:
        raise Invalid(f"The kinds of document are: {', '.join(docs.PARSERS)}.")
    digest = hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()
    same = con.execute("SELECT * FROM repo_imports WHERE product_id=? AND kind=? AND state IN ('pending_review','accepted') AND json_extract(parsed,'$._sha256')=? ORDER BY id DESC LIMIT 1",
                       (pid, kind, digest)).fetchone()
    if same:
        return {**_import(same), "unchanged": True}                                                 # the same text again, at this or a later commit: nothing to review twice
    problem, parsed, changes, state = "", {}, [], "pending_review"
    try:
        parsed = docs.parse(kind, text)
        changes = docs.diff(kind, (current(con, pid, kind) or {}).get("parsed"), parsed)
        parsed["_sha256"], parsed["_origin"] = digest, origin
    except docs.Invalid as err:
        state, problem = "invalid", str(err)
    cur = con.execute("INSERT INTO repo_imports(product_id,source_id,kind,document,revision,fetched_at,state,parsed,changes,problem) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (pid, source_id, kind, str(text)[:docs.MAX_BYTES], revision, now(), state, json.dumps(parsed), json.dumps(changes), problem))
    activity_service.record(con, actor, "repository_import", "product", pid, f"{docs.KINDS[kind]} arrived ({origin}, revision {revision[:12]}): "
                            + (f"it is not valid, so it was not accepted: {problem}" if state == "invalid" else f"{len(changes)} change{'s' if len(changes) != 1 else ''}, {sum(1 for c in changes if c['material'])} material, waiting for review."))
    return _import(con.execute("SELECT * FROM repo_imports WHERE id=?", (cur.lastrowid,)).fetchone())


def imports(con: sqlite3.Connection, pid: str, state: str | None = None) -> list[dict]:
    rows = con.execute("SELECT * FROM repo_imports WHERE product_id=? AND (? IS NULL OR state=?) ORDER BY id DESC LIMIT 100", (pid, state, state))
    return [_import(r) for r in rows]


def get_import(con: sqlite3.Connection, iid: int) -> dict:
    row = con.execute("SELECT * FROM repo_imports WHERE id=?", (iid,)).fetchone()
    if row is None:
        raise NotFound("There is no such import.")
    return _import(row, with_text=True)


def review(con: sqlite3.Connection, actor: str, iid: int, accept: bool, note: str = "", acknowledge_lost_ids: bool = False) -> dict:
    """A person accepts or rejects what arrived. Accepting makes it the current reading and updates the product's records, each labelled with where it came from."""
    _human(con, actor, "review an import")
    imp = get_import(con, iid)
    if imp["state"] != "pending_review":
        raise Conflict(f"This import is {imp['state'].replace('_', ' ')}, so there is nothing to decide.")
    lost = [c for c in imp["changes"] if c["why"].startswith("AUDIT IDENTIFIER NOT KEPT")]
    if accept and lost and not (acknowledge_lost_ids and note.strip()):
        raise Invalid(f"{len(lost)} audit identifier{'s' if len(lost) != 1 else ''} ({', '.join(c['key'] for c in lost[:8])}) {'were' if len(lost) != 1 else 'was'} not kept. Identifiers must stay. To accept anyway, say so and say why.")
    con.execute("UPDATE repo_imports SET state=?, reviewed_by=?, reviewed_at=? WHERE id=?", ("accepted" if accept else "rejected", actor, now(), iid))
    activity_service.record_decision(con, actor, "repository_import", "product", imp["product_id"], "accepted" if accept else "rejected", note)
    activity_service.record(con, actor, "repository_import_reviewed", "product", imp["product_id"], f"{org_service.get_person(con, actor)['name']} {'accepted' if accept else 'rejected'} {docs.KINDS[imp['kind']]} "
                            f"(revision {imp['revision'][:12]}, {imp['material']} material changes).")
    if accept:
        _apply(con, actor, imp)
    return get_import(con, iid)


def _apply(con: sqlite3.Connection, actor: str, imp: dict) -> None:
    """Accepted facts become product status records, each saying it was imported, from which document, at which commit, and none claiming more than the document did."""
    p, pid = imp["parsed"], imp["product_id"]
    where = f"{docs.KINDS[imp['kind']]} @ {imp['revision'][:7]}"
    if imp["kind"] == "releases":
        product_service.record_status(con, actor, pid, "development_version", f"{p['latest']} (build {p['latest_build']}), reported as “{p['latest_status'] or 'no status'}” by {where}", source="imported", origin=where, version=p["latest"])
    elif imp["kind"] == "testing":
        product_service.record_status(con, actor, pid, "tests", f"{p['total_tests']} automated tests listed in {where}; results dated {p['results_date'] or 'unknown'} (a report, not rerun here)", source="imported", origin=where, version=p["results_version"])
    elif imp["kind"] == "audit":
        counts = ", ".join(f"{n} {s}" for s, n in sorted(p["by_status"].items()))
        product_service.record_status(con, actor, pid, "readiness", f"{p['verdict'] or 'No verdict stated'} ({p['count']} findings: {counts}; {p['blockers']} blockers) per {where}", source="imported", origin=where)


# --- refreshing from GitHub ------------------------------------------------------------------------------------------

def refresh(con: sqlite3.Connection, actor: str, sid: int, reader: github.Reader | None = None) -> dict:
    """Read the repository now. Returns what happened; raises Failure with the real cause if GitHub could not be read (what was read before the failure is kept)."""
    _human(con, actor, "refresh a repository")
    src = _src(con, sid)
    if not src["enabled"]:
        raise Conflict("This repository is switched off.")
    if src["rate_limit_until"] and src["rate_limit_until"] > now():
        raise Failure("github", "rate_limited", f"GitHub's request limit is used up until {src['rate_limit_until']}, so it was not asked. Try again then.", 429)
    reader = reader or _reader_factory()
    con.execute("UPDATE repo_sources SET last_attempt_at=? WHERE id=?", (now(), sid))
    pid, done, notes = src["product_id"], [], []
    try:
        sha = reader.head(src["owner_repo"], src["branch"])
        have = {r["kind"] for r in con.execute("SELECT kind FROM repo_imports WHERE source_id=? AND revision=? AND state<>'invalid'", (sid, sha))}
        if sha == src["last_revision"] and have >= set(docs.PARSERS):
            con.execute("UPDATE repo_sources SET last_success_at=?, last_error='', rate_limit_until=NULL WHERE id=?", (now(), sid))
            return {"state": "up_to_date", "revision": sha, "imported": [], "notes": ["Nothing changed since the last read."], "rate": reader.rate}
        for kind, path in docs.KINDS.items():
            if kind in have:
                continue
            f = reader.file(src["owner_repo"], path, sha)
            if f is None:
                notes.append(f"{path} does not exist at {sha[:7]}.")
                continue
            r = import_text(con, actor, pid, kind, f["text"], source_id=sid, revision=sha, origin=f"github:{src['owner_repo']}")
            done.append({"kind": kind, "state": r["state"], "changes": len(r["changes"]), "material": r["material"], "problem": r["problem"], "unchanged": bool(r.get("unchanged"))})
        runs = reader.checks(src["owner_repo"], sha)
        if runs:
            bad = [r for r in runs if r["conclusion"] in ("failure", "timed_out", "cancelled", "action_required")]
            waiting = [r for r in runs if r["status"] != "completed"]
            ok = len(runs) - len(bad) - len(waiting)
            product_service.record_status(con, actor, pid, "ci", f"{len(runs)} check runs at {sha[:7]}: {ok} passed, {len(bad)} failed, {len(waiting)} not finished", source="retrieved", origin=f"github:{src['owner_repo']} check-runs",
                                          verification="verified", version=sha[:7], connection="connected")
        else:
            notes.append(f"GitHub holds no check runs for {sha[:7]}.")
    except github.GitHubError as err:
        con.execute("UPDATE repo_sources SET last_error=?, rate_limit_until=? WHERE id=?", (f"[{err.stage}/{err.code}] {err.detail}", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(err.retry_at)) if err.retry_at else None, sid))
        activity_service.record(con, actor, "repository_refresh_failed", "product", pid, f"Reading {src['owner_repo']} failed at {err.stage}: [{err.code}] {err.detail}" + (f" ({len(done)} documents were read before it failed and are kept.)" if done else ""))
        con.commit()                                                                                 # what was read before the failure, and the failure itself, are kept
        raise Failure(err.stage, err.code, err.detail, 429 if err.stage == "rate_limit" else 502 if err.stage in ("network", "api") else 404 if err.code == "not_found" else 400) from err
    con.execute("UPDATE repo_sources SET last_success_at=?, last_revision=?, last_error='', rate_limit_until=NULL WHERE id=?", (now(), sha, sid))
    activity_service.record(con, actor, "repository_refreshed", "product", pid, f"{src['owner_repo']} was read at {sha[:12]}: {len(done)} documents arrived for review.")
    return {"state": "refreshed", "revision": sha, "imported": done, "notes": notes, "rate": reader.rate}


def facts(con: sqlite3.Connection, pid: str) -> dict:
    """What the repository says and how much to trust it, kind by kind, for the product's workspace."""
    srcs = sources(con, pid)
    kinds = {}
    for kind, path in docs.KINDS.items():
        cur = current(con, pid, kind)
        pending = con.execute("SELECT COUNT(*) FROM repo_imports WHERE product_id=? AND kind=? AND state='pending_review'", (pid, kind)).fetchone()[0]
        kinds[kind] = {"document": path, "accepted": bool(cur), "revision": cur["revision"] if cur else None, "retrieved_at": cur["fetched_at"] if cur else None, "reviewed_by": cur["reviewed_by"] if cur else None,
                       "pending_review": pending, "state": "reported" if cur else "unavailable"}
    notes = []
    rel, log = current(con, pid, "releases"), current(con, pid, "changelog")
    if rel and log and rel["parsed"]["latest"] != log["parsed"]["latest"]:
        notes.append(f"release/releases.json lists {rel['parsed']['latest']} as the newest version, but CHANGELOG.md's newest entry is {log['parsed']['latest']}. They are read at different commits or one is behind; Echo does not choose between them.")
    return {"sources": srcs, "documents": kinds, "inconsistencies": notes, "note": "“Reported” is what the repository's own document says, read at that commit. It is not checked by Echo, and a commit or a tag is never a distribution."}
