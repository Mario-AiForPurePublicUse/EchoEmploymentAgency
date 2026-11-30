"""Server-side costs of the Face Engine, measured on this computer: making a character, drawing its portrait, checking it, and giving 100 employees a face in a scratch database.

    .venv/bin/python face-engine/scripts/benchmark.py            prints a table
    .venv/bin/python face-engine/scripts/benchmark.py --json     prints JSON

It writes nothing outside a temporary folder and never touches data/. The browser side is measured by face-engine/tests/browser/benchmark.js.
"""
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def stats(samples_ms: list[float]) -> dict:
    s = sorted(samples_ms)
    pick = lambda p: s[min(len(s) - 1, int(p * len(s)))]
    return {"n": len(s), "mean_ms": round(statistics.fmean(s), 3), "p50_ms": round(pick(0.50), 3), "p95_ms": round(pick(0.95), 3), "p99_ms": round(pick(0.99), 3), "max_ms": round(s[-1], 3)}


def timed(fn, n):
    out = []
    for i in range(n):
        t = time.perf_counter()
        fn(i)
        out.append((time.perf_counter() - t) * 1000)
    return out


def main() -> dict:
    with tempfile.TemporaryDirectory() as folder:
        os.environ["ECHO_DB"] = str(Path(folder) / "bench.sqlite3")
        os.environ["ECHO_SAMPLE"] = "0"
        os.environ["ECHO_BACKUP_DIR"] = str(Path(folder) / "backups")
        from app.db.session import connect, init_db
        from app.face import generator, geometry, portrait
        from app.services import employee_service, face_service

        results = {}
        results["generate_one_face_no_neighbours"] = stats(timed(lambda i: generator.generate(f"bench-{i}", []), 500))
        taken: list[dict] = []

        def with_taken(i):
            c = generator.generate(f"EMP-{i:08d}", taken)
            taken.append({"family": c.family, "body_color": c.body_color, "signature": c.signature})
        results["generate_one_face_among_100"] = stats(timed(with_taken, 100))
        c = generator.generate("portrait", [])
        results["portrait_svg"] = stats(timed(lambda i: portrait.portrait_svg(c.definition, c.body_color, c.eye_color), 2000))
        results["strict_check"] = stats(timed(lambda i: geometry.check(c.definition, strict=True), 500))
        results["portrait_bytes"] = len(portrait.portrait_svg(c.definition, c.body_color, c.eye_color).encode())
        results["definition_bytes"] = len(json.dumps(c.definition).encode())

        init_db()
        with connect() as con:
            def employ(i):
                employee_service.create_draft(con, "krish", {"name": f"Bench {i:03d}", "job_title": "Analyst", "rank": "Analyst", "reports_to": "claude-krish" if False else "krish",
                                                            "provider": "mock", "tools": ["send_message"]})
            try:
                results["create_employee_with_face"] = stats(timed(employ, 100))
            except Exception as err:                      # reported, not hidden: a failure here is a finding
                results["create_employee_with_face"] = {"error": f"{type(err).__name__}: {err}"}
            ids = [r["person_id"] for r in con.execute("SELECT person_id FROM visual_identities")]
            results["faces_stored"] = len(ids)
            results["verify_one_face"] = stats(timed(lambda i: face_service.verify(con, ids[i % len(ids)]), min(200, len(ids) * 2)))
            results["list_all_faces_ms"] = round(min(timed(lambda i: face_service.listing(con, True), 20)), 3)
            sig = {r["signature"] for r in con.execute("SELECT signature FROM visual_identities")}
            results["distinct_signatures"] = len(sig)
            row = con.execute("SELECT length(definition)+length(portrait)+length(integrity) AS n FROM visual_identities LIMIT 1").fetchone()
            results["stored_bytes_per_identity"] = row["n"] if row else 0
    return results


if __name__ == "__main__":
    out = main()
    if "--json" in sys.argv:
        print(json.dumps(out, indent=2))
    else:
        for k, v in out.items():
            print(f"{k:34} {v}")
