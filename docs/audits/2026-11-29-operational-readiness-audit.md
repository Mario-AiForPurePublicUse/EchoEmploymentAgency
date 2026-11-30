# Operational readiness audit (version 4.1.0)

Date: 2026-11-29. Previous version: 4.0.0 (commit `b6d431b`, pushed by the owner). This version: 4.1.0, uncommitted. Follows [the 4.0.0 audit](2026-11-29-workforce-infrastructure-audit.md); its finding numbers 1 to 20 are unchanged, and the ones this release moves are listed at the end of that file and again below.

## Summary

4.1.0 does not make Echo production-ready and does not activate anyone. It builds and proves the safety around activation: nothing an AI employee could do works while activation is off, work and money are controlled before they happen, calls carry real audio between people, the support mailbox cannot be steered by a forged reference, and an upgrade can be checked and undone. No model, account, mailbox, NAS, device, paid service or live GitHub repository was contacted. The owner's database and running server were not touched.

Every figure below was measured on one MacBook (macOS, Python 3.15.2) with scratch databases. Where something was checked only in a simulation, only on this Mac, or not at all, it says so in the row.

## How it was checked

| Check | Result |
| --- | --- |
| Integration tests | See "Test evidence" at the end. All pass on macOS; tests that need a boundary, a library or a local checkout the computer does not have are skipped with their reason, not dropped |
| Unit tests | All pass |
| Real server and worker processes | A uvicorn process and separate worker processes over the device bridge (`test_reference_worker.py`), 4 processes claiming 24 jobs, kill -9 and revocation mid-job |
| Real browser audio | Two browser tabs with separate sessions (`127.0.0.1` and `localhost`, so separate cookies), real WebRTC through Echo's signalling, synthetic 440 Hz and 880 Hz tones. Each side received the other's tone (dominant frequency 439 Hz and 879 Hz from the receivers' own analysers; about 4 KB/s of audio; the audio energy counter rose). See Gate B |
| Screens | Costs and Access tabs looked at on a scratch server (dark theme); no console errors |
| Upgrade | Databases made by the real 3.0.0 and 4.0.0 code (read from Git) upgraded with the 4.1.0 code, every row compared; killed mid-upgrade; disk-full; unreadable file; rollback |
| Real documents | AiNanBan's five documents parsed from the local checkout, read-only (62 findings, 11 blockers, 10 phases, 224 tests, newest release 0.5.0, changelog newest 0.4.0 - the importer reports that disagreement) |
| Windows | Not run. See "Windows" |

## Gates

Each is Passed, Failed, Partially Verified or Blocked, with what shows it. Nothing here is a production-readiness claim.

| Gate | Result | Evidence and what is missing |
| --- | --- | --- |
| **A. Operational Reliability** | **Partially Verified** | Isolated install (a copy of the launcher in a folder with spaces and Unicode, its own venv and database, a second start refused, a clean termination): `tests/unit/test_launcher_supervisor.py::RealLauncher`; the package-update logic is tested with a pretend pip, and a real `pip install` was not run (no network was used). Upgrade from real 3.0.0 and 4.0.0 databases with every row compared, kill mid-upgrade then restart, disk full, unreadable file, a database from the future, repeated upgrades, rollback to 4.0.0 with the version 4 copy, backup during concurrent writers with an unflushed WAL: `tests/integration/test_recovery.py` (9 tests). Restart recovery: a stale lease is settled at start-up by the rules in force (`test_activation.py`), the emergency stop survives a restart (`test_emergency_stop.py`), a supervised server is restarted at most 5 times in 10 minutes and never after a failed start. **Missing:** none of it has run on Windows (CI is the first chance), a real power cut and a real full disk were simulated not caused, and the live instance was deliberately not migrated: the exact owner steps are in [backup-recovery.md](../runbooks/backup-recovery.md) |
| **B. Communications** | **Partially Verified** | Real audio between two separately authenticated browser clients (above), through the real signalling WebSocket of a real server, with a reconnect after the server was restarted underneath them and a live revocation (suspending an account closed its socket with "your session ended" within a second and dropped the peer). Directed requests, one AI voice at a time, per-speaker follow-ups, floor grant/revoke/invite/interrupt/clear/moderation with stale-audio refusal, lease expiry, reconnection, simultaneous requests, text independent of voice and execution: `tests/unit/test_routing_speakers.py`, `tests/integration/test_calls_media.py` (30 tests), `test_reference_worker.py::Availability`. Media credentials: signed, room-scoped, short-lived, revoked on leave/removal/suspension/end/stop, administration calls verified against a stand-in. **Missing:** no LiveKit server exists, so tokens were verified for content and signature only, never accepted by a real server; audio was synthetic and on one computer (no NAT, no TURN, no second physical device, no microphone or speaker); the synthetic-audio demonstration is a manual record in this file, not an automated test; speech recognition, synthesis and an AI voice answering are not connected. Simulated transcript routing is not counted as audio |
| **C. Concurrent Execution** | **Passed** (macOS) | A reference worker process claims and processes synthetic jobs over the device bridge while text and a call start stay available (requests under 1 s while a worker ran): progress, cancellation reaching a running worker at its next heartbeat, stale lease rejection (a stale worker's heartbeat, progress and result refused with 409), repeated results answered once, restart recovery (kill -9, expired lease, another worker resumes from the checkpoint), uncertain external effects never repeated, bounded retries keeping the real cause, revocation and emergency stop reaching a worker in another process, 4 processes claiming 24 jobs exactly once each: `test_reference_worker.py` (16 tests). 15 employees on one device with 60 queued background jobs: background took 4 of 6 slots and two voice jobs were claimed at once (benchmarks). **Missing:** Windows; a real model; a phone as the worker |
| **D. Security and Isolation** | **Passed** (sandbox on macOS only) | Activation: an Active employee does nothing with `ECHO_ALLOW_ACTIVATION` off at job queueing, claiming, delegation, placement, assignment, tool use, model calls, voice, the model backend, background recovery and start-up recovery; a draft does nothing even with activation on; fixture identities run only reference work: `test_activation.py`. Emergency stop: exact semantics, devices suspended, voice cut, held work, explicit resume, survives restart: `test_emergency_stop.py`. Out-of-scope worker access: a device takes only the kinds it was approved for and only for employees that list it; a narrow scope is refused: `test_reference_worker.py::Authority`. Approvals bound to the requester, exact action and parameters, permission version, expiry, revocation, single use: `test_budgets.py::Approvals`. Sandbox: real programs inside a Seatbelt boundary cannot read fake SSH keys, Git credentials, cookies, tokens, other repositories, a stand-in NAS, another employee's workspace, cannot write outside the workspace even by `..`, symbolic or hard links, cannot reach a TCP port or a Unix socket, run only approved programs, get an empty environment, are stopped by wall, CPU, output, file and memory limits, and leave no process behind; the same probe without the boundary does read every canary: `test_sandbox.py` (21 tests). Cross-site requests, WebSocket origin, suspension and revocation of live connections: `test_calls_media.py`. **Missing:** the sandbox exists only on macOS. On Linux and Windows the capability is off (tested), because no boundary is verified there; memory is polled and a process that detaches within one polling interval can outlive a run (stated in [sandbox.md](../specs/sandbox.md)) |
| **E. Budget Enforcement** | **Passed** (synthetic) | Atomic reservations: 16 threads and 4 processes (24 attempts) against a shared budget admitted exactly as many as fit, in whole micro-units: `test_budgets.py` (22 tests). Pricing records are versioned and unusable until a person approves them, and go stale after 90 days; budgets at employee, task, product and organization level in one currency; a refused paid job dispatches nothing; a call that failed after sending counts in full as an estimate until a person reconciles; estimated, reserved, reported and invoiced stay apart; a local employee is never charged or sent to a paid provider. **Missing:** no real provider, price or invoice exists, so the first real use will need its price and budget set and its usage fields mapped; provider billing can differ from published prices (stated in [spending.md](../specs/spending.md)) |
| **F. Product Operations** | **Partially Verified** | AiNanBan's real documents parse from the local checkout; synthetic fixtures in the same shape drive the tests: five document kinds, validation with the line or field that was wrong, nothing executed, comparison with the accepted reading, material changes marked (removed findings and releases, status and severity changes, a version going backwards, fewer tests, "Implemented" with no test evidence), lost audit identifiers needing an explicit acknowledgment and reason, provenance (document and commit) on every imported fact, development version / verified build / distributed version kept apart (a release entry in a document is never a distribution), stale / unavailable / reported / verified, product access on every route: `test_repository.py` (22 tests). A GitHub reader with an injectable transport: only GET, five paths, rate limits waited out, partial reads kept, failures with stage, code and GitHub's words. **Missing:** nothing was fetched from GitHub (no token was supplied or asked for), so the real API's responses were never seen; CI results, tags and the real rate-limit headers are known only from GitHub's documentation |
| **G. Customer Support Security** | **Passed** | Guessed numbers, forged `[SUP-n]` tags, forged thread and reference headers, a spoofed sender, a reference to someone else's ticket, a cross-product mailbox, replays and malicious subjects cannot read, reopen or join another customer's ticket; the message is kept apart in the review queue and nothing is acknowledged or said to the sender; a person decides: `test_support_security.py` (11 tests). Duplicates stored once. Attachments: limits, content-based type, name cleaning, random storage ids outside served folders, archive expansion limits, quarantine, authorized downloads only as files with safe headers, retention, deletion, a scanner hook: `test_attachments.py` (18 tests). Acknowledgments: simulated, states with their meaning, an unknown outcome is never retried by itself, no promises: `test_support_ops.py`. **Missing:** the live mailbox stays disabled until the owner approves; the built-in scanner checks structure and the EICAR string and is not an antivirus engine; no real provider was contacted |
| **H. Development Quality** | **Partially Verified** | Existing functionality: the earlier tests still pass; two earlier tests changed because the rules changed on purpose (listed in "Tests that changed"). Documentation, this audit, the version history entry, upgrade and rollback instructions, a benchmark script and results are included. **Missing:** a green run on Windows and macOS CI (the last two CI runs on `b6d431b` failed on Windows for a reason nobody could read; fixes and an error-reporting step were added, but the new result is unknown until the owner pushes); nothing was committed, tagged or pushed |

## Findings

Continues the numbering of the 4.0.0 audit. Status is Resolved only where a test or a recorded check shows it.

| # | Finding | Status | Evidence |
| --- | --- | --- | --- |
| 21 | **A ticket reference was a credential.** A `[SUP-n]` tag in a subject, a thread id or a quoted reference let any sender add a message to, reopen and read acknowledgments of another customer's ticket | Resolved | `test_support_security.py`; the join rule is stored message reference + same sender + authenticated sender + same product mailbox, else the review queue |
| 22 | Activation was checked only at the lifecycle step. An employee already Active in a database (an older one, a restore, an edit) could work with activation off | Resolved | `test_activation.py`; one rule (`employee_service.work_blocker`) used by every entry point |
| 23 | The emergency stop destroyed queued work, called an uncertain job cancelled, left devices and speech running and cleared nothing explicitly | Resolved | Held work, uncertain external jobs listed, devices suspended, speakers cut off, backend closed, resume needs a person and a choice; `test_emergency_stop.py` |
| 24 | An approval could be used by someone other than the requester, after the requester's permissions changed, after being revoked, and one approval could gate two jobs | Resolved | `test_budgets.py::Approvals` |
| 25 | `approve_reply` marked a draft approved before checking the approver was a person (an employee's failed attempt left the state changed within one transaction) | Resolved | Found by `test_agent_support.py`; the check now comes first |
| 26 | An employee's spoken words could wake another employee by name | Resolved | The coordinator drops it; a person or a structured invitation is the only way; unit tests updated |
| 27 | One follow-up context was kept for a whole conversation, so one person's follow-up went to the employee another person was talking to | Resolved | Per conversation and per person; `routing_context`; `test_routing_speakers.py` |
| 28 | A partial transcript or a voice heard back through a microphone could trigger routing | Resolved | `final` and `source=synthesized` are never stored or routed |
| 29 | No protection against another site's page making the browser change things; WebSockets would have had none either | Resolved | Origin and `Sec-Fetch-Site` check on state-changing requests; origin required on the WebSocket; `test_calls_media.py::Csrf` |
| 30 | A suspended account could not be stopped at once | Resolved | `users.suspended_at`; sessions ended; open sockets closed within a second; media credentials and push subscriptions removed |
| 31 | **The call signalling WebSocket could not work on a real server.** The test client does not need a WebSocket library; uvicorn without one refuses every upgrade ("No supported WebSocket library detected"). Found only by running a real server | Resolved | `websockets` added to `requirements.txt`, a health check "Call audio", a test against a real server process (skipped without the package), `Echo.command` now updates packages when the list changes |
| 32 | The no-cache middleware overwrote a download's `Cache-Control: private, no-store` | Resolved | `test_attachments.py::Access` |
| 33 | Nothing stopped a command run for an employee from reading keys, cookies, other repositories or the network (a working directory or a command filter is not a sandbox) | Resolved on macOS, off elsewhere | Commands run only inside an operating-system boundary proved on this computer by a probe; where there is none the capability is disabled |
| 34 | The service templates restarted Echo without limit (launchd `KeepAlive true`, Task Scheduler 999 tries) | Resolved | Bounded supervisor (5 restarts in 10 minutes, none for a failed start, then a marker and exit 0), launchd and Task Scheduler restarts bounded |
| 35 | A page kept by a browser from before an update could send requests to a changed API | Resolved | `X-Echo-Client` level; 426 with a reload; sign-out and 426 forget saved copies and remembered state (`test_pwa.py`, run under Node) |
| 36 | A failed Windows CI could not be diagnosed (job logs need admin rights) | Partly | Annotation reporting of test failures added (`scripts/ci_report.py`); causes found by reasoning (default text encoding, SQLite file URIs) were fixed; the real cause is unconfirmed |
| 37 | An upgrade could leave no protected copy, overwrite the first one, or fail with a bare traceback | Resolved | Read-only `.vN.bak` made via a `.partial` file, never overwritten; plain messages; `test_recovery.py` |
| 38 | The importer refused a real AiNanBan document: its test heading had become "### Swift (393 tests, plus 1 that only runs on a physical iPhone)" and the reader required the count to be the last words | Resolved | Found by parsing the local checkout; `test_repository.py::Parsing::test_a_suite_heading_with_a_note_after_the_count_still_counts`. The reader said exactly what it could not read, and accepted nothing |

Moved by this release (4.0.0 audit numbers, statuses there unchanged): **14** spending limits: Resolved for synthetic work, no real provider. **15** isolated working environment: Resolved on macOS, off elsewhere. **16** real voice: group audio between browsers verified with synthetic tracks on one Mac; recognition, synthesis, an AI voice, LiveKit and physical devices still open. **18** Windows paths: unverified until CI. **20** service: bounded templates, still not installed by Echo. Findings 17 and 19 are unchanged.

## Defects found by the work, and fixed

Each has a regression test. 21 to 37 above are the ones with consequences; smaller ones: the `restore_to` and `verify` calls used a file URI that breaks on Windows paths (fixed with `Path.as_uri()`); test reads used the system's text encoding (fixed with `utf-8`); a voice participant's `connected` flag was set true after an inactivity cut-off for someone who had not joined; a leaked patch in one test hid later failures; a launcher run with an unchanged package list reinstalled nothing but one with a changed list was never noticed.

## Tests that changed

- The old tag-and-thread join test (a reply joins a ticket by its tag) became the reference-and-sender test. A tag alone no longer joins: that was the vulnerability.
- Emergency stop: it now cancels running jobs and holds queued ones (the old test expected all to end).
- The "agents trigger each other until a loop guard stops them" unit test now expects that an employee's words wake nobody.
- An unpriced paid provider is refused by the spending check before the provider's own "not connected" refusal.
- The static check that nothing in the backend runs a program now allows exactly one package (`app/sandbox`) and checks that only `sandbox_service` runs anything.
- The administration overview's exact key set grew.

No test was weakened or deleted to pass.

## Not done, or not complete

Real intelligence; a connected employee; microphone and speaker selection in a call (the browser's defaults are used); a pushed (instead of polled) interruption event; a LiveKit server, TURN relay and certificate (the evaluation and the owner's validation procedure are in [calls-and-media.md](../runbooks/calls-and-media.md)); speech recognition and synthesis through real providers; web push sending (subscriptions and a private payload are ready; sending needs VAPID keys and a library); a live GitHub read; the live mailbox; Windows and Linux sandbox providers; a Windows run of anything; anything on a phone; the Windows and macOS service installation. Untested claims are not made in the README.

## What the owner has to decide or do (none of it was done)

1. Push 4.1.0 and read the CI result (Windows included), then, if you want, run the supervised-server and sandbox tests on a Windows PC.
2. Run the upgrade with [the steps in the runbook](../runbooks/backup-recovery.md). Take the backup with the running 4.0.0 first.
3. `Echo.command setup` (or the launcher's automatic package update) installs `websockets`, which calls need.
4. HTTPS for the tailnet address: [tailscale-https.md](../runbooks/tailscale-https.md). Never Funnel.
5. To use any of the following later, each needs your approval and your credential: a fine-grained read-only GitHub token (`ECHO_GITHUB_TOKEN`), LiveKit and TURN, VAPID keys, a paid provider with its price approved and a budget set, `ECHO_SANDBOX_EXECUTABLES` for the programs a coding employee may run.

## Benchmarks

One Mac, scratch database, Python 3.15.2, `python scripts/benchmark.py`. Targets are provisional engineering guesses and are not measurements of anything; they will change when real machines are measured. Latency is the distribution of many samples; the maximum is shown because a single favourable number would hide the tail.

| Step | n | p50 ms | p95 ms | p99 ms | max ms | target p99 ms |
| --- | --- | --- | --- | --- | --- | --- |
| Routing decision | 10000 | 0.011 | 0.022 | 0.025 | 0.899 | 5 |
| Coordinator turn (hear, propose, interrupt) | 10000 | 0.023 | 0.025 | 0.039 | 0.155 | 5 |
| Message delivery (post, then read by the other person) | 1000 | 2.669 | 3.197 | 3.575 | 6.201 | 50 |
| Speaking floor acquisition (propose to speak) | 100 | 0.091 | 0.105 | 0.117 | 0.121 | 20 |
| Floor interrupt to cut-off event (in process) | 100 | 0.107 | 0.138 | 0.156 | 0.206 | 100 |
| Job full cycle (enqueue, claim, complete) | 1000 | 5.510 | 6.881 | 9.276 | 97.879 | 100 |
| Job claim, 4 threads | 195 | 1.901 | 2.404 | 5.957 | 262.548 | 50 |
| Interactive job claim while 15 employees' background work fills the device | 2 | 2.023 | 2.104 | 2.104 | 2.104 | 50 |
| Job recovery (expired lease, reaped, claimed again) | 40 | 1.961 | 2.149 | 2.244 | 2.244 | 100 |
| Budget reservation, 4 threads, one shared budget | 1000 | 1.016 | 1.824 | 23.165 | 781.771 | 50 |
| Database: message post with 2000 rows | 500 | 1.500 | 1.912 | 2.336 | 3.241 | 50 |
| Product sync (parse and compare five documents) | 200 | 0.452 | 0.539 | 0.628 | 1.090 | 200 |
| API `/api/health` | 1000 | 4.125 | 5.422 | 7.209 | 14.233 | 20 |
| API administration overview | 100 | 14.416 | 15.654 | 35.069 | 94.332 | 500 |
| Signalling relay round trip (real WebSocket, loopback) | 150 | 11.699 | 17.194 | 20.369 | 32.243 | 50 |
| Backup (checked copy), 2.2 MB database | 1 | 15.578 | | | | 2000 |
| Restore check | 1 | 20.602 | | | | 2000 |

Read with care. The claim and reservation tails (a few hundred milliseconds at the maximum) are write-lock waits when four threads contend for one SQLite file; their 95th percentiles are 2 ms. The floor interrupt number is the server's part only: the browser fetches events every 800 ms, so a person who interrupts can wait up to that long before the voice stops, which is over the 300 ms target for obsolete audio; closing that gap means the event must be pushed (the signalling socket could carry it) and is not done. Real network latency, a real model and a phone are not in any number. UI responsiveness and the 15-employee conversation load were not measured in a browser; the 15-employee figure above is the queue only. Backup and restore were measured once on a small database.

## Windows

Reported separately from physical testing, as asked. **CI on Windows:** unknown. The two runs on `b6d431b` failed on Windows (the macOS jobs passed); the logs need repository admin rights to read. Two probable causes were reproduced and fixed (text read with the system's encoding instead of UTF-8, and a SQLite file URI built by hand), the workflow now runs Python 3.11 and 3.13 on Windows and macOS with UTF-8 forced, and a failing test now prints its failure as a visible annotation. Whether Windows passes is known only after the next push. **Physical Windows testing:** none. `Echo.bat` and the launcher's Windows branches (venv layout, port binding with `SO_EXCLUSIVEADDRUSE`, `netstat`) are untested on a PC.

## Test evidence

Last full runs on macOS (Python 3.15.2) after the final change: **581 integration tests and 120 unit tests, all passing.** With no optional inputs, 3 integration tests are skipped and say why: the sandbox test of the path for a system with no boundary (this Mac has one), the real-server WebSocket test (needs the `websockets` package, which this Mac's environment does not have until `Echo.command setup` is run), and the real-documents test (needs `ECHO_LOCAL_AINANBAN`). With the package supplied from a scratch folder and the local AiNanBan checkout named, the same run is 581 tests with 1 skipped (the non-macOS sandbox test), all passing.

Not part of those counts: the two-browser audio demonstration (done by hand, once), the benchmark run, and the visual check of the Costs and Access tabs. Not run at all: Windows, Linux, a phone, any real provider, mailbox, GitHub repository, LiveKit or TURN server.
