"""Parsing and comparing a product repository's own records: release/releases.json, CHANGELOG.md, docs/audit.md, docs/roadmap.md, docs/testing.md.

These are plain functions of text. They use only json.loads, regular expressions and string handling: nothing in a document is evaluated, executed, rendered as a page, fetched, or
followed (a link in a Markdown file is text; a code block is text). A document that does not have the expected shape is invalid with the line or field that was wrong, never partly
accepted. What a document says is a *report*: that a release is "released" or a finding is "Implemented" is the repository's claim, and a commit or a tag is never taken to mean a
distribution (only a recorded release with evidence does that, see product_service).

`diff` compares two parsed versions of the same kind and lists what changed, marking the changes that matter to a reader: a finding or release removed, a status or severity that changed,
a version that went backwards, a count of tests that fell, a claim of "implemented" with no test evidence, and any audit identifier that was not kept.
"""
import json
import re

MAX_BYTES = 1_000_000
KINDS = {"releases": "release/releases.json", "changelog": "CHANGELOG.md", "audit": "docs/audit.md", "roadmap": "docs/roadmap.md", "testing": "docs/testing.md"}
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
STATUSES = ("open", "partially implemented", "implemented", "simulated", "physically verified", "production-ready")
CLAIMS_NEEDING_EVIDENCE = ("implemented", "simulated", "physically verified", "production-ready")


class Invalid(ValueError):
    """The document is not what it should be. The message says where."""


def _text(text: str) -> str:
    if not isinstance(text, str) or "\x00" in text:
        raise Invalid("The document is not text.")
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise Invalid(f"The document is larger than {MAX_BYTES // 1000} KB.")
    return text.replace("\r\n", "\n")


def _no_constants(name):
    raise Invalid(f"The JSON contains {name}, which is not valid JSON.")


def parse_releases(text: str) -> dict:
    text = _text(text)
    try:
        doc = json.loads(text, parse_constant=_no_constants)
    except json.JSONDecodeError as err:
        raise Invalid(f"release/releases.json is not valid JSON: line {err.lineno}, column {err.colno}: {err.msg}.") from err
    if not isinstance(doc, dict) or not isinstance(doc.get("releases"), list):
        raise Invalid("release/releases.json needs an object with a “releases” list.")
    if doc.get("schema") != 1:
        raise Invalid(f"release/releases.json has schema {doc.get('schema')!r}; this reader understands schema 1.")
    releases, last = [], None
    for n, r in enumerate(doc["releases"], 1):
        where = f"release {n}"
        if not isinstance(r, dict):
            raise Invalid(f"{where} is not an object.")
        v, b = r.get("version"), r.get("build")
        if not isinstance(v, str) or not SEMVER.match(v):
            raise Invalid(f"{where}: version {v!r} is not a version number like 1.2.3.")
        if not isinstance(b, int) or isinstance(b, bool) or b < 0:
            raise Invalid(f"{where} ({v}): build {b!r} is not a whole number.")
        key = tuple(int(x) for x in v.split("-")[0].split("+")[0].split("."))
        if last is not None and key >= last:
            raise Invalid(f"{where} ({v}): releases must be listed newest first, with no version twice.")
        last = key
        for field in ("title", "summary", "status"):
            if not isinstance(r.get(field, ""), str):
                raise Invalid(f"{where} ({v}): “{field}” must be text.")
        lists = {}
        for field in ("features", "limitations", "engineering", "fixes", "compatibility"):
            value = r.get(field, [])
            if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
                raise Invalid(f"{where} ({v}): “{field}” must be a list of text.")
            lists[field] = value
        releases.append({"version": v, "build": b, "status": r.get("status", ""), "title": r.get("title", ""), "summary": r.get("summary", ""), "date": str(r.get("date", "") or ""),
                         **{k: len(x) for k, x in lists.items()}, "limitations_text": lists["limitations"]})
    if not releases:
        raise Invalid("release/releases.json lists no releases.")
    return {"schema": 1, "compatibility": doc.get("compatibility") if isinstance(doc.get("compatibility"), dict) else {}, "releases": releases, "latest": releases[0]["version"],
            "latest_build": releases[0]["build"], "latest_status": releases[0]["status"]}


def parse_changelog(text: str) -> dict:
    text = _text(text)
    entries, current, section = [], None, None
    for n, line in enumerate(text.split("\n"), 1):
        m = re.match(r"^##\s+(\d+\.\d+\.\d+\S*)(?:\s+\(build\s+(\d+)\))?(?:,\s*(\d{4}-\d{2}-\d{2}))?\s*$", line)
        if m:
            current = {"version": m.group(1), "build": int(m.group(2)) if m.group(2) else None, "date": m.group(3) or "", "sections": {}, "line": n}
            entries.append(current)
            section = None
        elif current is not None and (h := re.match(r"^###\s+(.+?)\s*$", line)):
            section = h.group(1)
            current["sections"][section] = []
        elif current is not None and section and (b := re.match(r"^[-*]\s+(.+)$", line)):
            current["sections"][section].append(b.group(1).strip())
    if not entries:
        raise Invalid("CHANGELOG.md has no version headings like “## 1.2.3 (build 4), 2026-01-31”.")
    seen = set()
    for e in entries:
        if e["version"] in seen:
            raise Invalid(f"CHANGELOG.md lists version {e['version']} more than once (line {e['line']}).")
        seen.add(e["version"])
    return {"entries": [{k: v for k, v in e.items() if k != "line"} for e in entries], "latest": entries[0]["version"]}


def _table(text: str, must_have: tuple[str, ...]):
    """Every row of the first Markdown table whose header names all of `must_have` (case-insensitively), as dicts keyed by the header."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|?\s*$", lines[i + 1]):
            head = [c.strip().strip("*").strip() for c in line.strip().strip("|").split("|")]
            if all(any(h.lower() == m.lower() for h in head) for m in must_have):
                rows = []
                for row in lines[i + 2:]:
                    if not row.startswith("|"):
                        break
                    cells = [c.strip() for c in re.split(r"(?<!\\)\|", row.strip().strip("|"))]
                    rows.append(dict(zip(head, cells + [""] * (len(head) - len(cells)))))
                return head, rows
    return None, None


def parse_audit(text: str) -> dict:
    text = _text(text)
    head, rows = _table(text, ("ID", "Finding", "Severity", "Status"))
    if rows is None:
        raise Invalid("docs/audit.md has no status register: a table whose header has ID, Finding, Severity and Status.")
    findings, seen = [], set()
    for n, r in enumerate(rows, 1):
        fid = re.sub(r"[`*]", "", r.get("ID", "")).strip()
        if not re.match(r"^[A-Z]{1,3}\d{1,3}$", fid):
            raise Invalid(f"audit register row {n}: “{fid}” is not an audit identifier like P1 or E12.")
        if fid in seen:
            raise Invalid(f"audit register: identifier {fid} appears twice.")
        seen.add(fid)
        status = r.get("Status", "").strip()
        known = status.lower() in STATUSES
        findings.append({"id": fid, "title": r.get("Finding", ""), "severity": r.get("Severity", ""), "status": status, "status_known": known, "version": r.get("Version", ""),
                         "implementation": r.get("Implementation evidence", ""), "tests": r.get("Test evidence", ""), "remaining": r.get("Remaining", "")})
    verdict = re.search(r"\*\*Verdict\*\*\s*\|\s*(.+?)\s*\|", text) or re.search(r"^\*\*Verdict:?\*\*:?\s*(.+)$", text, re.M)
    by_status: dict[str, int] = {}
    for f in findings:
        by_status[f["status"].lower()] = by_status.get(f["status"].lower(), 0) + 1
    return {"findings": findings, "count": len(findings), "by_status": by_status, "verdict": re.sub(r"[*`]", "", verdict.group(1)).strip()[:300] if verdict else "",
            "blockers": sum(1 for f in findings if f["severity"].lower().startswith("blocker"))}


def parse_roadmap(text: str) -> dict:
    text = _text(text)
    head, rows = _table(text, ("Phase", "Status"))
    if rows is None:
        raise Invalid("docs/roadmap.md has no phases table: a table whose header has Phase and Status.")
    return {"phases": [{"number": r.get("#", ""), "phase": r.get("Phase", ""), "status": r.get("Status", "")[:400]} for r in rows if r.get("Phase")],
            "headings": [h for h in re.findall(r"^##\s+(.+?)\s*$", text, re.M)][:40]}


def parse_testing(text: str) -> dict:
    text = _text(text)
    suites = [{"name": m.group(1).strip(), "tests": int(m.group(2))} for m in re.finditer(r"^###\s+(.+?)\s*\((\d+)\s+tests?\b[^)]*\)\s*$", text, re.M)]
    when = re.search(r"Results below are from (\d{4}-\d{2}-\d{2})", text)
    version = re.search(r"at version (\d+\.\d+\.\d+)", text)
    if not suites:
        raise Invalid("docs/testing.md has no suite headings like “### Swift (152 tests)”.")
    return {"suites": suites, "total_tests": sum(s["tests"] for s in suites), "results_date": when.group(1) if when else "", "results_version": version.group(1) if version else "",
            "unverified_mentions": len(re.findall(r"\bunverified\b", text, re.I))}


PARSERS = {"releases": parse_releases, "changelog": parse_changelog, "audit": parse_audit, "roadmap": parse_roadmap, "testing": parse_testing}


def parse(kind: str, text: str) -> dict:
    if kind not in PARSERS:
        raise Invalid(f"“{kind}” is not a document kind. The kinds are: {', '.join(PARSERS)}.")
    return PARSERS[kind](text)


# --- comparing two readings of the same document --------------------------------------------------------------------

def _c(kind: str, key: str, field: str, old, new, material: bool, why: str = "") -> dict:
    return {"change": kind, "key": key, "field": field, "old": old, "new": new, "material": material, "why": why}


def _vkey(v: str):
    return tuple(int(x) for x in re.split(r"[-+]", v)[0].split("."))


def diff(kind: str, old: dict | None, new: dict) -> list[dict]:
    """What changed between the accepted reading and this one. Material changes are the ones a person must look at before accepting."""
    out: list[dict] = []
    if old is None:
        return [_c("first", kind, "", None, None, True, "Nothing was accepted before, so everything here is new and needs a first review.")]
    if kind == "releases":
        a, b = {r["version"]: r for r in old["releases"]}, {r["version"]: r for r in new["releases"]}
        for v in a.keys() - b.keys():
            out.append(_c("removed", v, "release", a[v]["title"], None, True, "A release that was in the accepted record is gone."))
        for v in b.keys() - a.keys():
            out.append(_c("added", v, "release", None, b[v]["title"], False))
        for v in a.keys() & b.keys():
            for f, material in (("status", True), ("build", True), ("title", False), ("summary", False), ("date", False), ("limitations", True)):
                if a[v].get(f) != b[v].get(f):
                    out.append(_c("changed", v, f, a[v].get(f), b[v].get(f), material and not (f == "limitations" and b[v][f] >= a[v][f]),
                                  "The number of known limitations fell." if f == "limitations" else ""))
        if _vkey(new["latest"]) < _vkey(old["latest"]):
            out.append(_c("changed", "latest", "version", old["latest"], new["latest"], True, "The newest version went backwards."))
    elif kind == "changelog":
        a, b = {e["version"]: e for e in old["entries"]}, {e["version"]: e for e in new["entries"]}
        for v in a.keys() - b.keys():
            out.append(_c("removed", v, "entry", a[v]["date"], None, True, "A changelog entry that was accepted is gone."))
        for v in b.keys() - a.keys():
            out.append(_c("added", v, "entry", None, b[v]["date"], False))
        for v in a.keys() & b.keys():
            if a[v]["date"] != b[v]["date"] or a[v]["build"] != b[v]["build"]:
                out.append(_c("changed", v, "date/build", (a[v]["date"], a[v]["build"]), (b[v]["date"], b[v]["build"]), True, "The date or build of a past version changed."))
            elif a[v]["sections"] != b[v]["sections"]:
                out.append(_c("changed", v, "notes", None, None, False))
    elif kind == "audit":
        a, b = {f["id"]: f for f in old["findings"]}, {f["id"]: f for f in new["findings"]}
        for i in sorted(a.keys() - b.keys()):
            out.append(_c("removed", i, "finding", a[i]["title"], None, True, "AUDIT IDENTIFIER NOT KEPT: an original finding was removed or renumbered. Identifiers must stay."))
        for i in sorted(b.keys() - a.keys()):
            out.append(_c("added", i, "finding", None, b[i]["title"], False))
        for i in sorted(a.keys() & b.keys()):
            for f in ("status", "severity"):
                if a[i][f] != b[i][f]:
                    out.append(_c("changed", i, f, a[i][f], b[i][f], True))
            if a[i]["title"] != b[i]["title"]:
                out.append(_c("changed", i, "title", a[i]["title"], b[i]["title"], False))
        for i, f in b.items():
            if f["status"].lower() in CLAIMS_NEEDING_EVIDENCE and re.fullmatch(r"[—–-]*", f["tests"].strip()):
                out.append(_c("warning", i, "evidence", None, f["status"], True, f"{i} says {f['status']} but lists no test evidence."))
        if old["verdict"] != new["verdict"]:
            out.append(_c("changed", "verdict", "text", old["verdict"], new["verdict"], True))
    elif kind == "roadmap":
        a, b = {p["phase"]: p for p in old["phases"]}, {p["phase"]: p for p in new["phases"]}
        for p in a.keys() - b.keys():
            out.append(_c("removed", p, "phase", a[p]["status"], None, True))
        for p in b.keys() - a.keys():
            out.append(_c("added", p, "phase", None, b[p]["status"], False))
        for p in a.keys() & b.keys():
            if a[p]["status"] != b[p]["status"]:
                out.append(_c("changed", p, "status", a[p]["status"], b[p]["status"], True))
    elif kind == "testing":
        a, b = {s["name"]: s for s in old["suites"]}, {s["name"]: s for s in new["suites"]}
        for s in a.keys() - b.keys():
            out.append(_c("removed", s, "suite", a[s]["tests"], None, True, "A test suite is no longer listed."))
        for s in b.keys() - a.keys():
            out.append(_c("added", s, "suite", None, b[s]["tests"], False))
        for s in a.keys() & b.keys():
            if a[s]["tests"] != b[s]["tests"]:
                out.append(_c("changed", s, "tests", a[s]["tests"], b[s]["tests"], b[s]["tests"] < a[s]["tests"], "The number of tests fell." if b[s]["tests"] < a[s]["tests"] else ""))
    return out
