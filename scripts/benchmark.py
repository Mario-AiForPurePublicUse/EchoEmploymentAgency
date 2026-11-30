#!/usr/bin/env python3
"""Measures how fast the parts of Echo that must be quick are, on this computer, with a scratch database. Prints a table of latency distributions (median, 95th and 99th percentile).

  python scripts/benchmark.py            run everything that can run here
  python scripts/benchmark.py --quick    fewer samples

It never touches data/echo.sqlite3, contacts no network service and uses no real model. The numbers are for THIS computer only: a Mac on a quiet desk. They say nothing about a NAS, a phone
or a Windows PC, and the targets they are compared with are provisional until measured on the machines that will run Echo. A step that cannot run here (the real-WebSocket step needs
the `websockets` package) says so instead of being left out.
"""
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
_tmp = tempfile.TemporaryDirectory()
os.environ.update({"ECHO_DB": str(Path(_tmp.name) / "bench.sqlite3"), "ECHO_BACKUP_DIR": str(Path(_tmp.name) / "b"), "ECHO_WORKER": "0", "ECHO_SAMPLE": "0", "ECHO_ALLOW_ACTIVATION": "1"})

from app.db.session import connect, init_db   # noqa: E402
from app.routing.router import Entry, route   # noqa: E402
from app.services import account_service, budget_service as money, employee_service, job_service   # noqa: E402
from app.voice.coordinator import Agent, Coordinator   # noqa: E402

# Provisional targets, in milliseconds, for the 99th percentile unless the name says otherwise. They are guesses to be replaced by what the owner needs.
TARGETS = {"message delivery (post, then read by the other person)": 50, "speaking floor acquisition (propose to speak)": 20, "interactive job claim while background work saturates (15 employees)": 50,
           "job recovery (expired lease, reaped, claimed again)": 100, "database: message post with 2000 rows already there": 50, "product sync (parse and compare five documents)": 200,
           "backup (checked copy)": 2000, "restore check (restore to a temp file and compare)": 2000, "routing decision": 5, "coordinator turn (hear, propose, interrupt)": 5, "job claim": 50, "job full cycle (enqueue, claim, complete)": 100, "budget reservation": 50,
           "floor interrupt to cut-off event": 100, "signalling relay round trip (real WebSocket, loopback)": 50, "API: sign-in-free /api/health": 20, "API: administration overview": 500}
rows = []


def percentile(samples: list[float], p: float) -> float:
    s = sorted(samples)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


def record(name: str, samples: list[float], note: str = "") -> None:
    ms = [x * 1000 for x in samples]
    rows.append({"name": name, "n": len(ms), "p50": statistics.median(ms), "p95": percentile(ms, 95), "p99": percentile(ms, 99), "max": max(ms), "target": TARGETS.get(name), "note": note})


def timed(fn, n: int) -> list[float]:
    out = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        out.append(time.perf_counter() - t)
    return out


def more(n: int, pid: str) -> None:
    """The parts of the brief's list that need a populated database: messages, the floor, a workforce of 15, recovery, size, product sync, backup and restore."""
    from app import ops
    from app.importers import docs
    from app.core import policy
    from app.services import call_service, chat_service, meeting_service, org_service, resource_service, ticket_service
    with connect() as con:
        group = chat_service.create_group(con, "krish", "Delivery", ["mira", "claude-krish"])
    cursor = [0]

    def deliver():
        with connect() as con:
            chat_service.post(con, group["id"], "krish", "A short message to the other person.")
        with connect() as con:
            got = chat_service.messages(con, group["id"], "mira", after=cursor[0])
            cursor[0] = got["items"][-1]["id"] if got["items"] else cursor[0]

    record("message delivery (post, then read by the other person)", timed(deliver, n // 2), "two requests: the sender's, then the receiver's next poll")
    posts = []
    for _ in range(max(200, n)):
        t = time.perf_counter()
        with connect() as con:
            chat_service.post(con, group["id"], "krish", "Filling the table so that it is a realistic size.")
        posts.append(time.perf_counter() - t)
    record("database: message post with 2000 rows already there", posts[-max(100, n // 4):], f"{len(posts)} messages written first")
    with connect() as con:
        call = call_service.start(con, group["id"], "krish")
        call_service.agent_state(con, call["id"], "claude-krish", "joined")
        mid = call["meeting_id"]
    floor = []
    for _ in range(min(n // 10, 100)):
        with connect() as con:
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, what is the status of the plan?")
            turn = meeting_service.state(con, mid, "krish")["turn"]
            t = time.perf_counter()
            out = meeting_service.agent_speak(con, mid, "claude-krish", "The plan is on track overall.", turn)
            floor.append(time.perf_counter() - t)
            assert out and out[0]["do"] == "speak"
            meeting_service.interrupt_speaker(con, mid, "krish")
    record("speaking floor acquisition (propose to speak)", floor, "idle floor; in process")

    with connect() as con:
        resource_service.register(con, "krish", {"id": "bench-box", "name": "Bench box", "kind": "mac", "runtimes": ["mlx"], "concurrency": 6, "reserve_interactive": 2}, simulated=True)
        resource_service.approve(con, "krish", "bench-box")
        crew = []
        for i in range(15):
            e = employee_service.create_draft(con, "krish", {"name": f"Fixture Crew {i}", "job_title": "Crew", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["x"], "tools": ["send_message"]})["id"]
            con.execute("UPDATE employees SET lifecycle='active', resources='[\"bench-box\"]' WHERE person_id=?", (e,))
            crew.append(e)
        for i in range(60):
            job_service.enqueue(con, employee_id=crew[i % 15], channel="execution", kind="reference.echo", created_by="krish", workload=5)
        running = [job_service.claim(con, "bench-w", resource_id="bench-box") for _ in range(8)]
        taken = sum(1 for r in running if r)
        voice = []
        for k in range(2):
            job_service.enqueue(con, employee_id=crew[k], channel="voice", kind="reference.echo", created_by="krish", workload=1)
    interactive = []
    for _ in range(2):
        t = time.perf_counter()
        with connect() as con:
            got = job_service.claim(con, "bench-w", resource_id="bench-box")
        interactive.append(time.perf_counter() - t)
        assert got and got["workload"] == 1, "a voice job must get a reserved slot while background work fills the rest"
    record("interactive job claim while background saturates (15 employees)", interactive, f"15 employees, 60 queued background jobs; background took {taken} of 6 slots (2 are kept for voice and text), then voice jobs were claimed at once")
    with connect() as con:
        lease = job_service.claim(con, "dies", resource_id="bench-box") or job_service.claim(con, "dies")
    recovery = []
    for _ in range(40):
        with connect() as con:
            job_service.enqueue(con, employee_id=crew[0], channel="execution", kind="reference.echo", created_by="krish", workload=2)
            job_service.claim(con, "dies", kinds=("reference.echo",), max_workload=2)
            con.execute("UPDATE jobs SET lease_expires_at='2020-01-01T00:00:00Z' WHERE state='running' AND lease_owner='dies'")
        t = time.perf_counter()
        with connect() as con:
            again = job_service.claim(con, "rescuer", kinds=("reference.echo",), max_workload=2)
        recovery.append(time.perf_counter() - t)
        with connect() as con:
            if again:
                job_service.complete(con, again["id"], again["lease_token"], {})
    record("job recovery (expired lease, reaped, claimed again)", recovery, "includes reaping every other expired lease on the way")

    audit = "# Audit\n\n| ID | Finding | Severity | Status | Version | Implementation evidence | Test evidence | Remaining |\n| --- | --- | --- | --- | --- | --- | --- | --- |\n" + "\n".join(
        f"| P{i} | Finding number {i} with a sentence about it | High | Partially implemented | 0.4.0 | `File{i}.swift` and notes | `Tests{i}` | Something remains |" for i in range(1, 63))
    texts = {"releases": json.dumps({"schema": 1, "releases": [{"version": f"0.{9 - i}.0", "build": 9 - i, "status": "released", "title": "t", "summary": "s", "features": ["f"] * 5, "limitations": ["l"] * 5} for i in range(8)]}),
             "audit": audit, "changelog": "## 0.4.0 (build 4), 2026-11-29\n\n### New\n\n- one\n", "roadmap": "| # | Phase | Status |\n| --- | --- | --- |\n" + "\n".join(f"| {i} | Phase {i} | Working |" for i in range(10)),
             "testing": "### Swift (152 tests)\n\n### Python (72 tests)\n"}
    state = {"old": None}

    def sync():
        for kind, text in texts.items():
            parsed = docs.parse(kind, text)
            docs.diff(kind, parsed, parsed)

    record("product sync (parse and compare five documents)", timed(sync, max(50, n // 10)), f"{sum(len(t) for t in texts.values()) // 1000} KB of synthetic documents shaped like AiNanBan's")
    size_mb = Path(os.environ["ECHO_DB"]).stat().st_size / 1e6
    t = time.perf_counter()
    result = ops.backup()
    backup_s = time.perf_counter() - t
    t = time.perf_counter()
    ops.restore_check(Path(result["path"]))
    check_s = time.perf_counter() - t
    record("backup (checked copy)", [backup_s], f"database {size_mb:.1f} MB, {result['rows']} rows (one sample)")
    record("restore check (restore to a temp file and compare)", [check_s], "one sample")


def main(quick: bool) -> None:
    n = 300 if quick else 2000
    init_db()
    people = [Entry("pm", ["Pat Manager", "Pat"], coordinator=True), Entry("ana", ["Ana Lyst", "Ana"]), Entry("bo", ["Bo Ring", "Bo"]), Entry("kay", ["Kay"], "human")]
    lines = ["Ana, what is the status?", "and the risks?", "Everyone, how is the launch?", "I made some coffee.", "Okay, so, Bo, um, can you check the logs?", "What do we think about the date?"]
    it = iter(range(10**9))
    record("routing decision", timed(lambda: route(lines[next(it) % len(lines)], "kay", people), n * 5))
    c = Coordinator([Agent("pm", "Pat Manager", coordinator=True), Agent("ana", "Ana Lyst"), Agent("bo", "Bo Ring")])

    def turn():
        c.hear("kay", "Ana, what is the status?")
        c.propose("ana", "The plan is on track overall.", c.turn)
        c.start_speaking("kay")

    record("coordinator turn (hear, propose, interrupt)", timed(turn, n * 5))

    with connect() as con:
        account_service.set_password(con, "krish", "benchmark password")
        pid = employee_service.create_draft(con, "krish", {"name": "Fixture Bench", "job_title": "Bench", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["x"], "tools": ["send_message"]})["id"]
        con.execute("UPDATE employees SET lifecycle='active' WHERE person_id=?", (pid,))

    def cycle():
        with connect() as con:
            j = job_service.enqueue(con, employee_id=pid, channel="execution", kind="reference.echo", created_by="krish")
        with connect() as con:
            lease = job_service.claim(con, "bench")
        with connect() as con:
            job_service.complete(con, lease["id"], lease["lease_token"], {})

    record("job full cycle (enqueue, claim, complete)", timed(cycle, n // 2), "three separate transactions, as three separate requests would be")
    from app.core import policy
    ready = min(n, policy.QUEUE_LIMIT[4] - 5)                                           # the queue refuses more than its limit, which is itself a rule worth keeping
    with connect() as con:
        for _ in range(ready):
            job_service.enqueue(con, employee_id=pid, channel="execution", kind="reference.echo", created_by="krish")
    claims = []

    def claimer():
        while True:
            t = time.perf_counter()
            with connect() as con:
                got = job_service.claim(con, "bench")
            if got is None:
                return
            claims.append(time.perf_counter() - t)

    threads = [threading.Thread(target=claimer) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    record("job claim", claims, "4 threads claiming at once")

    with connect() as con:
        money.add_price(con, "krish", provider="anthropic", model="m", currency="USD", input_micro=1_000_000, output_micro=5_000_000, effective_from="2026-01-01T00:00:00Z", source="benchmark fixture")
        money.approve_price(con, "krish", 1)
        money.set_budget(con, "krish", scope="organization", scope_id="", currency="USD", limit_micro=10**12)
    spent = []

    def reserver():
        for _ in range(n // 8):
            t = time.perf_counter()
            with connect() as con:
                money.reserve(con, employee_id=pid, provider="anthropic", model="m", input_tokens=100, max_output_tokens=100)
            spent.append(time.perf_counter() - t)

    threads = [threading.Thread(target=reserver) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    record("budget reservation", spent, "4 threads reserving against one shared budget")

    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        assert client.post("/api/login", json={"login": "krish", "password": "benchmark password"}).status_code == 200
        record("API: sign-in-free /api/health", timed(lambda: client.get("/api/health"), n // 2))
        record("API: administration overview", timed(lambda: client.get("/api/admin/overview"), max(20, n // 20)))

    floor_samples = []
    from app.services import call_service, chat_service, meeting_service, org_service
    with connect() as con:
        con.execute("UPDATE employees SET lifecycle='active' WHERE person_id='claude-krish'")
        org_service.create_person(con, id="mira", name="Mira", kind="human", job_title="x", rank="Analyst", reports_to="krish")
        group = chat_service.create_group(con, "krish", "Bench crew", ["mira", "claude-krish"])
        call = call_service.start(con, group["id"], "krish")
        call_service.agent_state(con, call["id"], "claude-krish", "joined")
        mid = call["meeting_id"]
        for _ in range(min(n // 10, 100)):
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, what is the status of the plan?")
            meeting_service.agent_speak(con, mid, "claude-krish", "The plan is on track overall.", meeting_service.state(con, mid, "krish")["turn"])
            start = time.perf_counter()
            meeting_service.interrupt_speaker(con, mid, "krish")
            cut = [e for e in meeting_service.events(mid)["events"] if e["type"] == "cancel"]
            floor_samples.append(time.perf_counter() - start)
            assert cut
    record("floor interrupt to cut-off event", floor_samples, "in process: the moment the cancel event exists for the browser to fetch; the browser's polling adds up to 800 ms on top")

    more(n, pid)
    try:
        from websockets.sync.client import connect as ws_connect
    except ImportError:
        rows.append({"name": "signalling relay round trip (real WebSocket, loopback)", "n": 0, "note": "NOT RUN: the websockets package is not installed here (run Echo.command setup)", "target": TARGETS["signalling relay round trip (real WebSocket, loopback)"]})
        return
    with connect() as con:
        account_service.set_password(con, "krish", "benchmark password")
        con.execute("INSERT INTO users(login,person_id,role) VALUES('mira','mira','user')")
        account_service.set_password(con, "mira", "benchmark password")
        call_service.join(con, call["id"], "mira")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"], cwd=ROOT / "backend", env=os.environ.copy())
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1).read()
                break
            except OSError:
                time.sleep(0.1)
        cookies = {}
        for who in ("krish", "mira"):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/login", data=json.dumps({"login": who, "password": "benchmark password"}).encode(), headers={"Content-Type": "application/json"})
            cookies[who] = urllib.request.urlopen(req).headers["Set-Cookie"].split(";")[0]
        url, origin = f"ws://127.0.0.1:{port}/api/calls/{call['id']}/signal", f"http://127.0.0.1:{port}"
        rtt = []
        with ws_connect(url, additional_headers={"Cookie": cookies["krish"], "Origin": origin}) as k, ws_connect(url, additional_headers={"Cookie": cookies["mira"], "Origin": origin}) as m:
            k.recv(); k.recv(); m.recv()
            for _ in range(min(n // 10, 150)):                                   # paced under the relay's own limit of 40 messages a second per connection
                time.sleep(0.04)
                t = time.perf_counter()
                k.send(json.dumps({"type": "candidate", "to": "mira", "payload": {"candidate": "x"}}))
                m.recv()
                m.send(json.dumps({"type": "candidate", "to": "krish", "payload": {"candidate": "y"}}))
                k.recv()
                rtt.append(time.perf_counter() - t)
        record("signalling relay round trip (real WebSocket, loopback)", rtt, "a message there and one back, through a real server process")
    finally:
        server.kill()
        server.wait()


if __name__ == "__main__":
    main("--quick" in sys.argv)
    print(f"{'step':58} {'n':>6} {'p50 ms':>8} {'p95 ms':>8} {'p99 ms':>8} {'max ms':>8} {'target p99':>10}  note")
    for r in rows:
        if r["n"]:
            ok = "" if r["target"] is None else ("  ok" if r["p99"] <= r["target"] else "  OVER")
            print(f"{r['name']:58} {r['n']:>6} {r['p50']:>8.3f} {r['p95']:>8.3f} {r['p99']:>8.3f} {r['max']:>8.3f} {str(r['target'] or ''):>10}{ok}  {r['note']}")
        else:
            print(f"{r['name']:58} {'-':>6} {'-':>8} {'-':>8} {'-':>8} {'-':>8} {str(r['target'] or ''):>10}  {r['note']}")
    print(f"\nPython {sys.version.split()[0]} on {sys.platform}; scratch database; provisional targets; this computer only.")
    _tmp.cleanup()
