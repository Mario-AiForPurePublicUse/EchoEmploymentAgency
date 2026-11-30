"""Products: one framework for every commercial application the company builds, each with its own workspace.

A product is a record with an owner, the employees assigned to it, a repository (just a link), a support address, milestones, audits, status records
and releases. Tasks, tickets and knowledge are the same tables as everywhere else, filtered by product_id: there is no second task system per product.

What this module is careful about:
- Three versions are never confused: the development version (what is being built), the latest verified build, and the distributed version (what
  reached users). Repository activity is never evidence of a release: a release counts as distributed only with evidence a person wrote down.
- Every status fact says where it came from (reported by a person, imported from a document, retrieved automatically, verified), when it was
  checked, and how it is connected. A fact older than policy.STALE_DAYS is shown as stale. A number nobody reported is shown as not recorded, never filled in.
- A release needs its own approval, separate from approving a feature, and an approval cannot be used for a different version than the one it names.
- Customers of a product never need Echo. Echo only keeps what the owner records about the product and what support sends it.
"""
import json
import re
import sqlite3

from app.core import config, policy
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.util import now, seconds_since
from app.services import activity_service, approval_service, notification_service, org_service

ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
INTEGRATIONS = {"github": "GitHub repository", "changelog": "Development changelog", "ci": "CI and test results", "audit": "Production-readiness audits", "releases": "Release records",
                "app_store_connect": "App Store Connect", "google_play": "Google Play Console", "crash": "Crash reporting", "analytics": "Analytics and subscriptions", "health": "Service health endpoint"}


def _row(con: sqlite3.Connection, pid: str) -> sqlite3.Row:
    row = con.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    if row is None:
        raise NotFound(f"There is no product called {pid}.")
    return row


def _view(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["repository"], d["settings"] = json.loads(d["repository"]), json.loads(d["settings"])
    d["status_label"] = policy.PRODUCT_STATUS.get(d["status"], d["status"])
    d["platform_label"] = policy.PLATFORMS.get(d["platform"], d["platform"])
    d["auto_ack"] = bool(d["auto_ack"])
    return d


def get(con: sqlite3.Connection, pid: str) -> dict:
    return _view(_row(con, pid))


def list_products(con: sqlite3.Connection, include_archived: bool = False) -> list[dict]:
    return [_view(r) for r in con.execute("SELECT * FROM products WHERE (?=1 OR archived_at IS NULL) ORDER BY name", (1 if include_archived else 0,))]


def _log(con: sqlite3.Connection, actor: str, kind: str, pid: str, text: str) -> None:
    activity_service.record(con, actor, kind, "product", pid, text)


def ensure_ainanban(con: sqlite3.Connection) -> None:
    """AiNanBan is the first product. Its profile starts with what is known for certain; versions, tests and release dates start empty and are recorded by people."""
    if con.execute("SELECT 1 FROM products WHERE id='ainanban'").fetchone():
        return
    con.execute("""INSERT INTO products(id,name,color,description,platform,status,owner_id,settings,support_address,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                ("ainanban", "AiNanBan", "#7A4CC2", "A personal AI secretary for iPhone. It works on its own and does not need Echo.", "ios", "in_development", config.OWNER,
                 json.dumps({"assistant_id": "ainanban"}), config.support_address(), now()))
    con.execute("INSERT OR IGNORE INTO product_routes(address,product_id) VALUES(?,?)", (config.support_address(), "ainanban"))
    con.execute("INSERT OR IGNORE INTO ack_templates(product_id,category,subject,body,enabled) VALUES(?,?,?,?,1)",
                ("ainanban", "feature_request", "Thank you for your AiNanBan feature request",
                 "Thank you for sharing your idea with us.\n\nOur team has received your feature request and will review it as we continue improving AiNanBan.\n\n"
                 "Your reference number is {reference}.\n\nWe appreciate your feedback.\n\nThe AiNanBan Team"))
    # Tickets made before products existed came in through the one support mailbox or the AiNanban link, which now route here: place them, so none sits in the review queue.
    placed = con.execute("UPDATE tickets SET product_id='ainanban' WHERE product_id IS NULL AND (assistant_id='ainanban' OR source='email')").rowcount
    _log(con, "system", "product_added", "ainanban", "AiNanBan was added as the first product workspace." + (f" {placed} earlier ticket{'s' if placed != 1 else ''} placed in it." if placed else ""))


def create(con: sqlite3.Connection, actor: str, data: dict) -> dict:
    pid = str(data.get("id", "")).strip().lower()
    if not ID.match(pid):
        raise Invalid("A product id is 3 to 40 lower-case letters, numbers and hyphens, and cannot start or end with a hyphen.")
    if con.execute("SELECT 1 FROM products WHERE id=? OR lower(name)=lower(?)", (pid, data.get("name", ""))).fetchone():
        raise Conflict("There is already a product with that id or name.")
    if not str(data.get("name", "")).strip():
        raise Invalid("A product needs a name.")
    if data.get("platform", "cross_platform") not in policy.PLATFORMS or data.get("status", "idea") not in policy.PRODUCT_STATUS:
        raise Invalid("Choose a listed platform and status.")
    owner = data.get("owner_id") or actor
    org_service.get_person(con, owner)
    color = data.get("color") or "#0E3A36"
    if not org_service.COLOR.match(color):
        raise Invalid("Choose a colour like #0E3A36.")
    con.execute("INSERT INTO products(id,name,color,description,platform,status,owner_id,repository,support_address,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (pid, data["name"].strip()[:80], color.upper(), str(data.get("description", ""))[:600], data.get("platform", "cross_platform"), data.get("status", "idea"), owner,
                 json.dumps(data.get("repository", {})), str(data.get("support_address", "")).strip().lower(), now()))
    if data.get("support_address"):
        route(con, actor, str(data["support_address"]).strip().lower(), pid)
    _log(con, actor, "product_added", pid, f"{org_service.get_person(con, actor)['name']} added the product {data['name']}.")
    return get(con, pid)


def update(con: sqlite3.Connection, actor: str, pid: str, patch: dict) -> dict:
    cur = get(con, pid)
    allowed = ("name", "description", "platform", "status", "owner_id", "repository", "color", "icon")       # settings (acknowledgment mode, routing) change only through their own steps
    sets = {}
    for k, v in patch.items():
        if k not in allowed:
            raise Invalid(f"{k} cannot be changed here.")
        if k == "platform" and v not in policy.PLATFORMS or k == "status" and v not in policy.PRODUCT_STATUS:
            raise Invalid("Choose a listed platform and status.")
        if k == "owner_id":
            org_service.get_person(con, v)
        if k == "icon" and v and not (org_service.PICTURE.match(v) and len(v) <= org_service.PICTURE_LIMIT):
            raise Invalid("Use a PNG, JPEG or WebP icon of about 100 KB or less.")
        if k == "color" and not org_service.COLOR.match(v or ""):
            raise Invalid("Choose a colour like #0E3A36.")
        if v != cur[k]:
            sets[k] = v
    if sets:
        con.execute("UPDATE products SET " + ", ".join(f"{k}=?" for k in sets) + " WHERE id=?", (*(json.dumps(v) if k == "repository" else v for k, v in sets.items()), pid))
        _log(con, actor, "product_updated", pid, f"{org_service.get_person(con, actor)['name']} updated {cur['name']} ({', '.join(sets)}).")
        if "status" in sets:
            notification_service.notify(con, _audience(con, pid), "product_status", f"{cur['name']} is now {policy.PRODUCT_STATUS[sets['status']]}", subject=("product", pid), product_id=pid, dedupe=f"status:{pid}:{sets['status']}")
    return get(con, pid)


# --- who may see a product -------------------------------------------------------------------------------------------

def members(con: sqlite3.Connection, pid: str) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT person_id, responsibility FROM product_members WHERE product_id=? ORDER BY person_id", (pid,))]


def set_member(con: sqlite3.Connection, actor: str, pid: str, person: str, responsibility: str = "") -> list[dict]:
    get(con, pid)
    p = org_service.get_person(con, person)
    if p["origin"] == "external":
        raise Invalid("An external assistant cannot be assigned to a product.")
    con.execute("INSERT INTO product_members(product_id,person_id,responsibility) VALUES(?,?,?) ON CONFLICT(product_id,person_id) DO UPDATE SET responsibility=excluded.responsibility", (pid, person, responsibility[:200]))
    _log(con, actor, "product_member", pid, f"{p['name']} was assigned to the product.")
    return members(con, pid)


def remove_member(con: sqlite3.Connection, actor: str, pid: str, person: str) -> list[dict]:
    con.execute("DELETE FROM product_members WHERE product_id=? AND person_id=?", (pid, person))
    _log(con, actor, "product_member", pid, f"{org_service.get_person(con, person)['name']} was removed from the product.")
    return members(con, pid)


def can_access(con: sqlite3.Connection, person: str, pid: str) -> bool:
    """An administrator, the product's owner, or someone assigned to it. Nobody else, human or agent."""
    p = _row(con, pid)
    if p["owner_id"] == person:
        return True
    if con.execute("SELECT 1 FROM users WHERE person_id=? AND role='admin'", (person,)).fetchone():
        return True
    return con.execute("SELECT 1 FROM product_members WHERE product_id=? AND person_id=?", (pid, person)).fetchone() is not None


def hidden_products(con: sqlite3.Connection, person: str) -> set[str]:
    """The products this person may not open. Empty for an administrator, so the common case costs one query."""
    if con.execute("SELECT 1 FROM users WHERE person_id=? AND role='admin'", (person,)).fetchone():
        return set()
    return {p["id"] for p in con.execute("SELECT id FROM products") if not can_access(con, person, p["id"])}


def hidden_subjects(con: sqlite3.Connection, person: str) -> dict[str, set[str]]:
    """Activity and decision subjects that belong to a product this person may not open: {"product": ids, "ticket": ids, "task": ids, "approval": ids, "delegation": ids}."""
    hidden = hidden_products(con, person)
    out = {k: set() for k in ("product", "ticket", "task", "approval", "delegation")}
    if not hidden:
        return out
    marks = ",".join("?" for _ in hidden)
    args = tuple(hidden)
    out["product"] = {str(p) for p in hidden}
    out["ticket"] = {str(r["id"]) for r in con.execute(f"SELECT id FROM tickets WHERE product_id IN ({marks})", args)}
    out["task"] = {str(r["id"]) for r in con.execute(f"SELECT id FROM tasks WHERE product_id IN ({marks})", args)}
    out["delegation"] = {str(r["id"]) for r in con.execute(f"SELECT id FROM delegations WHERE product_id IN ({marks})", args)}
    for a in con.execute("SELECT id, binding, ticket_id FROM approvals"):
        bound = json.loads(a["binding"]) if a["binding"] else {}
        if bound.get("product") in hidden or (a["ticket_id"] and str(a["ticket_id"]) in out["ticket"]):
            out["approval"].add(str(a["id"]))
    return out


def require_access(con: sqlite3.Connection, person: str, pid: str) -> None:
    _row(con, pid)
    if not can_access(con, person, pid):
        raise Forbidden("You do not have access to that product.")


def _audience(con: sqlite3.Connection, pid: str) -> list[str]:
    p = _row(con, pid)
    humans = [m["person_id"] for m in members(con, pid) if org_service.get_person(con, m["person_id"])["kind"] == "human"]
    return list(dict.fromkeys([*(notification_service.admins(con)), *([p["owner_id"]] if p["owner_id"] else []), *humans]))


# --- mail routing ----------------------------------------------------------------------------------------------------

def route(con: sqlite3.Connection, actor: str, address: str, pid: str) -> None:
    get(con, pid)
    address = address.strip().lower()
    if "@" not in address:
        raise Invalid("A mailbox address looks like name@example.com.")
    old = con.execute("SELECT product_id FROM product_routes WHERE address=?", (address,)).fetchone()
    if old and old["product_id"] != pid:
        raise Conflict(f"{address} already routes to {old['product_id']}.")
    con.execute("INSERT OR IGNORE INTO product_routes(address,product_id) VALUES(?,?)", (address, pid))
    _log(con, actor, "product_route", pid, f"Mail to {address} now goes to this product.")


def routes(con: sqlite3.Connection, pid: str) -> list[str]:
    return [r["address"] for r in con.execute("SELECT address FROM product_routes WHERE product_id=? ORDER BY address", (pid,))]


def product_for(con: sqlite3.Connection, *, to_address: str = "", assistant_id: str = "") -> str | None:
    """Which product a request belongs to, from facts Echo set up: the mailbox it arrived at, or the assistant that sent it. Never from what the message says about itself."""
    if to_address:
        row = con.execute("SELECT product_id FROM product_routes WHERE address=?", (to_address.strip().lower(),)).fetchone()
        if row:
            return row["product_id"]
    if assistant_id:
        for p in list_products(con):
            if p["settings"].get("assistant_id") == assistant_id:
                return p["id"]
    return None


# --- releases ---------------------------------------------------------------------------------------------------------

def _release(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["distribution_label"] = policy.DISTRIBUTION.get(d["distribution"], d["distribution"])
    d["test_label"] = policy.TEST_STATUS.get(d["test_status"], d["test_status"])
    return d


_RELEASE = "SELECT r.*, (SELECT status FROM approvals a WHERE a.id=r.approval_id) AS approval_status FROM product_releases r"


def releases(con: sqlite3.Connection, pid: str) -> list[dict]:
    return [_release(r) for r in con.execute(_RELEASE + " WHERE r.product_id=? ORDER BY r.id DESC", (pid,))]


def get_release(con: sqlite3.Connection, rid: int) -> dict:
    row = con.execute(_RELEASE + " WHERE r.id=?", (rid,)).fetchone()
    if row is None:
        raise NotFound("There is no release with that number.")
    return _release(row)


def add_release(con: sqlite3.Connection, actor: str, pid: str, data: dict) -> dict:
    get(con, pid)
    version = str(data.get("version", "")).strip()
    if not re.match(r"^\d+\.\d+\.\d+([+-][\w.]+)?$", version):
        raise Invalid("A version looks like 1.2.3.")
    if data.get("test_status", "unknown") not in policy.TEST_STATUS or data.get("distribution", "not_distributed") not in policy.DISTRIBUTION:
        raise Invalid("Choose a listed test status and distribution status.")
    if data.get("distribution", "not_distributed") == "distributed":
        raise Invalid("A release becomes Distributed only through its own approval and evidence. Add it as not distributed, then follow the release steps.")
    try:
        cur = con.execute("INSERT INTO product_releases(product_id,version,build,released_on,notes,test_status,distribution,limitations,source,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          (pid, version, str(data.get("build", "")).strip(), None, str(data.get("notes", ""))[:4000], data.get("test_status", "unknown"), data.get("distribution", "not_distributed"),
                           str(data.get("limitations", ""))[:2000], data.get("source", "manual"), actor, now()))
    except sqlite3.IntegrityError:
        raise Conflict(f"Version {version} (build {data.get('build', '') or 'none'}) is already recorded.")
    _log(con, actor, "release_added", pid, f"Release {version} was recorded as not distributed.")
    return get_release(con, cur.lastrowid)


def request_release_approval(con: sqlite3.Connection, actor: str, rid: int) -> dict:
    """Ask a person to approve releasing exactly this version and build. It is separate from approving any feature."""
    r = get_release(con, rid)
    if r["approval_id"] and r["approval_status"] != "declined":
        raise Conflict("A release approval was already requested for this version.")          # a declined one can be asked for again
    if r["test_status"] != "passing":
        raise Invalid("Record passing test results for this build before asking to release it.")
    a = approval_service.request(con, "release_to_production", f"Release {get(con, r['product_id'])['name']} {r['version']}", r["notes"][:500], actor,
                                 binding={"product": r["product_id"], "version": r["version"], "build": r["build"]})
    con.execute("UPDATE product_releases SET approval_id=? WHERE id=?", (a["id"], rid))
    notification_service.notify(con, notification_service.admins(con), "approval", f"Release approval needed: {r['version']}", subject=("approval", a["id"]), product_id=r["product_id"], urgency="high")
    return get_release(con, rid)


def mark_distributed(con: sqlite3.Connection, actor: str, rid: int, evidence: str, released_on: str | None = None) -> dict:
    """Record that this version reached users. Needs the release approval (decided by a person, used once, for this exact version and build) and the evidence."""
    r = get_release(con, rid)
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden("Only a person records a release as distributed.")
    if not evidence.strip():
        raise Invalid("Write down the evidence that it reached users: a store page, a store build number, a screenshot you checked.")
    if not r["approval_id"]:
        raise Forbidden("This release has no approval. Request one, and a person must approve it first.")
    approval_service.consume(con, r["approval_id"], "release_to_production", binding={"product": r["product_id"], "version": r["version"], "build": r["build"]})
    con.execute("UPDATE product_releases SET distribution='distributed', evidence=?, released_on=? WHERE id=?", (evidence.strip()[:1000], released_on or now()[:10], rid))
    _log(con, actor, "release_distributed", r["product_id"], f"{org_service.get_person(con, actor)['name']} recorded {r['version']} as distributed. Evidence: {evidence.strip()[:120]}")
    return get_release(con, rid)


def update_release(con: sqlite3.Connection, actor: str, rid: int, patch: dict) -> dict:
    r = get_release(con, rid)
    allowed = {k: v for k, v in patch.items() if k in ("notes", "test_status", "limitations", "build", "distribution")}
    if allowed.get("distribution") == "distributed" or (allowed.get("distribution") and r["distribution"] == "distributed"):
        raise Invalid("Distribution changes to Distributed only through the release steps.")
    if allowed.get("test_status", "unknown") not in policy.TEST_STATUS or allowed.get("distribution", "not_distributed") not in policy.DISTRIBUTION:
        raise Invalid("Choose a listed status.")
    if allowed:
        con.execute("UPDATE product_releases SET " + ", ".join(f"{k}=?" for k in allowed) + " WHERE id=?", (*allowed.values(), rid))
    return get_release(con, rid)


# --- status records: what is known, from where, and how fresh -----------------------------------------------------------

def record_status(con: sqlite3.Connection, actor: str, pid: str, kind: str, value: str, *, source: str = "manual", origin: str = "", verification: str = "unverified",
                  version: str = "", connection: str = "not_connected") -> dict:
    get(con, pid)
    if kind not in policy.STATUS_KINDS or source not in policy.SOURCE_KINDS or connection not in policy.CONNECTION or verification not in ("unverified", "verified"):
        raise Invalid("Choose a listed kind, source, connection and verification.")
    if not value.strip():
        raise Invalid("Write the value. If it is not known, record nothing.")
    if source == "verified" and verification != "verified":
        raise Invalid("A verified source needs verification “verified”.")
    cur = con.execute("INSERT INTO product_status(product_id,kind,value,source,origin,checked_at,verification,version,owner_id,connection) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (pid, kind, value.strip()[:500], source, origin[:100] or (actor if source == "manual" else ""), now(), verification, version[:40], actor if org_service.get_person(con, actor)["kind"] == "human" else None, connection))
    notification_service.notify(con, _audience(con, pid), "product_status", f"{get(con, pid)['name']}: {policy.STATUS_KINDS[kind]} updated", value[:120], subject=("product", pid), product_id=pid, dedupe=f"status:{pid}:{kind}:{cur.lastrowid}", urgency="low")
    return _status(con.execute("SELECT * FROM product_status WHERE id=?", (cur.lastrowid,)).fetchone())


def _status(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["kind_label"] = policy.STATUS_KINDS.get(d["kind"], d["kind"])
    d["source_label"] = policy.SOURCE_KINDS.get(d["source"], d["source"])
    d["connection_label"] = policy.CONNECTION.get(d["connection"], d["connection"])
    d["stale"] = seconds_since(d["checked_at"]) > policy.STALE_DAYS * 86400
    d["freshness"] = "stale" if d["stale"] else "current"
    d["simulated"] = d["connection"] == "simulated"
    return d


def statuses(con: sqlite3.Connection, pid: str) -> dict:
    """The latest record of each kind. A kind nobody has recorded is simply absent: nothing is made up."""
    out = {}
    for r in con.execute("SELECT * FROM product_status WHERE product_id=? ORDER BY id", (pid,)):
        out[r["kind"]] = _status(r)
    return out


def versions(con: sqlite3.Connection, pid: str) -> dict:
    """The three versions, kept apart. Each is None until a person or an integration recorded it."""
    st = statuses(con, pid)
    distributed = con.execute("SELECT * FROM product_releases WHERE product_id=? AND distribution='distributed' ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
    build = st.get("latest_build")
    return {"development": st.get("development_version"),
            "latest_verified_build": build if build and build["verification"] == "verified" and not build["simulated"] else None,
            "distributed": _release(distributed) if distributed else None}


def integrations(con: sqlite3.Connection, pid: str) -> list[dict]:
    st = statuses(con, pid)
    kinds = {"github": ("development_version", "latest_build"), "ci": ("ci", "tests"), "audit": ("readiness",), "crash": ("crashes",), "analytics": ("analytics", "subscriptions"), "health": ("health",)}
    out = []
    for key, label in INTEGRATIONS.items():
        seen = [st[k] for k in kinds.get(key, ()) if k in st]
        conn = "simulated" if any(s["simulated"] for s in seen) else "connected" if any(s["connection"] == "connected" for s in seen) else "not_connected"
        out.append({"key": key, "label": label, "connection": conn, "connection_label": policy.CONNECTION[conn], "last_checked": max((s["checked_at"] for s in seen), default=None),
                    "live_connection": False, "note": "Read-only adapters for live accounts are not connected. Records come from people, imported documents or simulation."})
    return out


def simulate_sync(con: sqlite3.Connection, actor: str, pid: str) -> list[dict]:
    """A deterministic stand-in for an integration, to exercise the screens. Every record it writes is labelled Simulated and never counts as verified."""
    out = []
    for kind, value in (("ci", "Simulated: 128 checks passed"), ("health", "Simulated: service answered")):
        out.append(record_status(con, actor, pid, kind, value, source="retrieved", origin="simulation", connection="simulated"))
    return out


# --- audits -----------------------------------------------------------------------------------------------------------

def _audit(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["reviewed"] = bool(d["reviewed"])
    return d


def audits(con: sqlite3.Connection, pid: str) -> list[dict]:
    return [_audit(r) for r in con.execute("SELECT * FROM product_audits WHERE product_id=? ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, id", (pid,))]


def add_audit(con: sqlite3.Connection, actor: str, pid: str, title: str, severity: str = "medium", detail: str = "", source: str = "manual", document: str = "") -> dict:
    get(con, pid)
    if severity not in ("low", "medium", "high", "critical") or source not in ("manual", "imported") or not title.strip():
        raise Invalid("A finding needs a title and a severity: low, medium, high or critical.")
    cur = con.execute("INSERT INTO product_audits(product_id,title,severity,detail,source,document,reviewed,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                      (pid, title.strip()[:200], severity, detail[:2000], source, document[:200], 0 if source == "imported" else 1, actor, now()))
    return _audit(con.execute("SELECT * FROM product_audits WHERE id=?", (cur.lastrowid,)).fetchone())


def import_audit(con: sqlite3.Connection, actor: str, pid: str, document: str, findings: list[dict]) -> list[dict]:
    """Findings from a document. They wait, unreviewed, until the owner has read them and attached them to this product."""
    return [add_audit(con, actor, pid, f.get("title", ""), f.get("severity", "medium"), f.get("detail", ""), "imported", document) for f in findings[:200]]


def review_audit(con: sqlite3.Connection, actor: str, aid: int, accept: bool) -> dict | None:
    row = con.execute("SELECT * FROM product_audits WHERE id=?", (aid,)).fetchone()
    if row is None:
        raise NotFound("There is no finding with that number.")
    if accept:
        con.execute("UPDATE product_audits SET reviewed=1 WHERE id=?", (aid,))
        return _audit(con.execute("SELECT * FROM product_audits WHERE id=?", (aid,)).fetchone())
    con.execute("DELETE FROM product_audits WHERE id=? AND reviewed=0", (aid,))
    return None


def resolve_audit(con: sqlite3.Connection, actor: str, aid: int, evidence: str, state: str = "resolved") -> dict:
    """A finding is resolved only with the evidence that it was: what changed and how it was checked."""
    if state not in ("resolved", "accepted"):
        raise Invalid("A finding is resolved or accepted as a known risk.")
    if len(evidence.strip()) < 10:
        raise Invalid("Write the evidence: what changed and how you checked it.")
    if not con.execute("SELECT 1 FROM product_audits WHERE id=?", (aid,)).fetchone():
        raise NotFound("There is no finding with that number.")
    con.execute("UPDATE product_audits SET state=?, evidence=?, resolved_at=? WHERE id=?", (state, evidence.strip()[:1000], now(), aid))
    return _audit(con.execute("SELECT * FROM product_audits WHERE id=?", (aid,)).fetchone())


# --- the workspace views -----------------------------------------------------------------------------------------------

def _blockers(con: sqlite3.Connection, pid: str) -> list[dict]:
    found = [{"kind": "audit", "id": a["id"], "text": a["title"], "severity": a["severity"]} for a in audits(con, pid) if a["state"] == "open" and a["severity"] in ("critical", "high") and a["reviewed"]]
    found += [{"kind": "task", "id": t["id"], "text": f"{t['title']}: {t['blocker']}", "severity": "high"} for t in con.execute("SELECT id,title,blocker FROM tasks WHERE product_id=? AND status='blocked'", (pid,))]
    return found


def overview(con: sqlite3.Connection, pid: str) -> dict:
    from app.services import ticket_service
    p = get(con, pid)
    st = statuses(con, pid)
    open_audits = [a for a in audits(con, pid) if a["state"] == "open" and a["reviewed"]]
    pending = []
    for a in approval_service.list_approvals(con, "pending"):
        bound = json.loads(a["binding"]) if a["binding"] else {}
        ticket_product = ticket_service.get_ticket(con, a["ticket_id"])["product_id"] if a["ticket_id"] else None
        if bound.get("product") == pid or ticket_product == pid:
            pending.append(a)
    return {"product": p, "versions": versions(con, pid), "readiness": st.get("readiness"), "audit_counts": {s: sum(1 for a in open_audits if a["severity"] == s) for s in ("critical", "high", "medium", "low")},
            "unreviewed_audits": sum(1 for a in audits(con, pid) if not a["reviewed"]), "blockers": _blockers(con, pid), "milestones": milestones(con, pid, upcoming=True),
            "activity": [dict(r) for r in con.execute("SELECT * FROM activity_log WHERE subject_type='product' AND subject_id=? ORDER BY id DESC LIMIT 12", (pid,))],
            "pending_approvals": pending, "integrations": integrations(con, pid), "statuses": st, "members": members(con, pid),
            "tickets": ticket_service.counts(con, product_id=pid), "recent_releases": releases(con, pid)[:3]}


def milestones(con: sqlite3.Connection, pid: str, upcoming: bool = False) -> list[dict]:
    rows = con.execute("SELECT * FROM milestones WHERE product_id=? AND (?=0 OR status='open') ORDER BY COALESCE(due_at,'9999'), id", (pid, 1 if upcoming else 0))
    return [dict(r) for r in rows]


def development(con: sqlite3.Connection, pid: str) -> dict:
    p = get(con, pid)
    tasks = [dict(r) for r in con.execute("SELECT id,title,status,priority,owner_id,due_at,blocker FROM tasks WHERE product_id=? ORDER BY CASE status WHEN 'completed' THEN 1 WHEN 'cancelled' THEN 1 ELSE 0 END, id DESC", (pid,))]
    st = statuses(con, pid)
    return {"product": p, "repository": p["repository"], "tasks": tasks, "milestones": milestones(con, pid), "audits": audits(con, pid), "tests": st.get("tests"), "ci": st.get("ci"),
            "responsibilities": members(con, pid), "versions": versions(con, pid), "verified_changes": [dict(r) for r in con.execute(
                "SELECT * FROM activity_log WHERE subject_type='product' AND kind IN ('release_distributed','audit_resolved') AND subject_id=? ORDER BY id DESC LIMIT 10", (pid,))]}
