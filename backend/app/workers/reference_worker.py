"""The reference worker: a small, real worker process that proves the device bridge and the job queue work together, so a future worker (a Mac, a PC, an iPhone, a NAS) has a
tested example to copy. It does no intelligence. Its jobs are synthetic: they echo text, take a while, change a file, or fail on request.

It uses only what any worker is given: the address of Echo and one credential (a device bearer token, from the environment, never from the command line).
It connects OUT to Echo; Echo never connects in. What it does, and why each step is there:
- It claims one job at a time. Echo decides, atomically, which worker gets which job, and hands over a lease: a secret token with an expiry.
- While it works it heartbeats with a checkpoint. If Echo answers that the job was cancelled, or refuses the heartbeat (lease expired, device revoked, emergency stop), it stops
  at once and says so; it never finishes work it no longer has authority for.
- A job that crashed in the middle is picked up again from its checkpoint (reference.slow) by whichever worker claims it next.
- When it cannot reach Echo it retries a bounded number of times with a growing pause, then exits with the real error (the failing step and the operating system's error), and
  the lease runs out on Echo's side. It never reports success it did not send.
- A result that was sent but not acknowledged is sent again with the same lease token. Echo answers a repeat of the same result with the same answer, once.

Run it: ECHO_DEVICE_TOKEN=... python -m app.workers.reference_worker --server http://127.0.0.1:8770
Exit codes: 0 idle (no more work), 3 Echo could not be reached, 4 the credential was refused (revoked or never valid).
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

EXIT_IDLE, EXIT_UNREACHABLE, EXIT_REFUSED = 0, 3, 4


class Unreachable(Exception):
    """Echo could not be reached. `step` is where, `cause` is the operating system's own description."""

    def __init__(self, step: str, cause: str):
        super().__init__(f"{step}: {cause}")
        self.step, self.cause = step, cause


class Link:
    """One credential and the address of Echo. Every call returns (status, body); only "could not reach Echo" raises."""

    def __init__(self, server: str, token: str, timeout: float = 5.0, tries: int = 3, pause: float = 0.2):
        self.base, self.token, self.timeout, self.tries, self.pause = server.rstrip("/") + "/api/device/v1", token, timeout, tries, pause

    def post(self, path: str, body: dict | None = None) -> tuple[int, dict]:
        request = urllib.request.Request(self.base + path, data=json.dumps(body or {}).encode(), method="POST",
                                         headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        last = ""
        for attempt in range(self.tries):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as reply:
                    return reply.status, json.loads(reply.read() or b"{}")
            except urllib.error.HTTPError as err:                              # Echo answered: that is an answer, not a lost connection
                return err.code, json.loads(err.read() or b"{}")
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as err:
                last = f"{type(err.reason).__name__ if isinstance(err, urllib.error.URLError) else type(err).__name__}: {err}"
                time.sleep(self.pause * 2 ** attempt)
        raise Unreachable(f"POST {path} (after {self.tries} tries)", last)


def say(**event) -> None:
    print(json.dumps(event, default=str), flush=True)


def work(link: Link, job: dict, name: str) -> dict:
    """Do one job. Returns {"outcome": ...} describing what happened to it, which is also what is reported."""
    jid, token, payload, kind = job["id"], job["lease_token"], job.get("payload") or {}, job["kind"]
    path = f"/work/{jid}"

    def beat(done: int) -> str:
        status, body = link.post(f"{path}/heartbeat", {"lease_token": token, "checkpoint": {"done": done}})
        if status != 200:
            say(event="authority_lost", job=jid, status=status, detail=body.get("detail", ""), code=body.get("code", ""))
            return "lost"
        return "cancel" if body.get("cancel") else "ok"

    if kind == "reference.echo":
        link.post(f"{path}/progress", {"lease_token": token, "text": f"{name} is echoing", "kind": "step"})
        return report(link, job, {"echo": payload.get("text", ""), "worker": name})
    if kind == "reference.slow":
        start = int((job.get("checkpoint") or {}).get("done", 0))              # a job that crashed resumes where its last heartbeat said it was
        for i in range(start, int(payload.get("steps", 5))):
            time.sleep(float(payload.get("step_seconds", 0.1)))
            state = beat(i + 1)
            if state == "lost":
                return {"outcome": "lost"}
            if state == "cancel":
                status, _ = link.post(f"{path}/cancelled", {"lease_token": token})
                return {"outcome": "cancelled", "status": status}
        return report(link, job, {"steps": int(payload.get("steps", 5)), "resumed_from": start, "worker": name})
    if kind == "reference.effect":                                              # changes something outside Echo: a line in a file, once per key
        file, key = payload["effect_file"], payload["key"]
        existing = open(file, encoding="utf-8").read().splitlines() if os.path.exists(file) else []
        if key not in existing:
            with open(file, "a", encoding="utf-8") as out:
                out.write(key + "\n")
        if payload.get("die_after_effect"):                                    # the process ends after the change and before it can say so
            os._exit(9)
        return report(link, job, {"effect": key, "worker": name})
    if kind == "reference.draft":                                               # a reply draft made by rule, not by a model: for testing the support path end to end
        return report(link, job, {"draft": f"[reference draft, written by rule and not by a model] Thank you for writing about {payload.get('ticket', 'your request')}. A person will read it.", "worker": name})
    if kind == "reference.fail":
        status, body = link.post(f"{path}/fail", {"lease_token": token, "stage": "reference_worker", "code": payload.get("code", "simulated_failure"),
                                                   "detail": payload.get("detail", "A failure this worker was asked to produce."), "retryable": bool(payload.get("retryable", True))})
        return {"outcome": "failed", "status": status}
    status, body = link.post(f"{path}/fail", {"lease_token": token, "stage": "reference_worker", "code": "unsupported_kind", "detail": f"This worker does not do “{kind}”.", "retryable": False})
    return {"outcome": "refused_kind", "status": status}


def report(link: Link, job: dict, result: dict) -> dict:
    """Send the result. A repeat of the same result with the same lease is safe, so an unacknowledged one is simply sent again (Link retries)."""
    status, body = link.post(f"/work/{job['id']}/complete", {"lease_token": job["lease_token"], "result": result})
    return {"outcome": "completed" if status == 200 else "not_accepted", "status": status, "detail": body.get("detail", "")}


def run(link: Link, name: str, idle_seconds: float = 2.0, poll: float = 0.1) -> int:
    idle_since = None
    while True:
        try:
            link.post("/heartbeat", {"load": 0})
            status, body = link.post("/work/claim")
        except Unreachable as err:
            say(event="unreachable", step=err.step, cause=err.cause)
            return EXIT_UNREACHABLE
        if status in (401, 403):
            say(event="refused", status=status, code=body.get("code", ""), detail=body.get("detail", ""))
            return EXIT_REFUSED
        job = body.get("job") if status == 200 else None
        if job is None:
            if status == 423:                                                  # the emergency stop: wait, do not give up
                say(event="stopped", detail=body.get("detail", ""))
            idle_since = idle_since or time.monotonic()
            if time.monotonic() - idle_since > idle_seconds:
                return EXIT_IDLE
            time.sleep(poll)
            continue
        idle_since = None
        say(event="claimed", job=job["id"], kind=job["kind"], attempt=job["attempts"], worker=name)
        try:
            outcome = work(link, job, name)
        except Unreachable as err:
            say(event="unreachable", job=job["id"], step=err.step, cause=err.cause)
            return EXIT_UNREACHABLE
        say(event="finished", job=job["id"], **outcome)
        if outcome["outcome"] == "lost":
            return EXIT_REFUSED


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--server", required=True, help="the address of Echo, for example http://127.0.0.1:8770")
    parser.add_argument("--name", default=f"reference-{os.getpid()}")
    parser.add_argument("--idle-seconds", type=float, default=2.0, help="exit after this long with no work")
    args = parser.parse_args(argv)
    token = os.environ.get("ECHO_DEVICE_TOKEN", "")
    if not token:
        print("Set ECHO_DEVICE_TOKEN to the device credential.", file=sys.stderr)
        return 2
    return run(Link(args.server, token), args.name, args.idle_seconds)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
