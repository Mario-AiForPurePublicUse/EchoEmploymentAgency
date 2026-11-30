# Tests and verification

Run from the repository root with the project's own Python (`.venv/bin/python`, or `.venv\Scripts\python.exe` on Windows):

```bash
.venv/bin/python -m unittest discover -s tests/integration
.venv/bin/python -m unittest discover -s tests/unit
```

GitHub Actions runs both on Windows and macOS (Python 3.11 and 3.13) on every push. Every test uses a scratch database in a temporary folder, and backups go to a temporary folder as well; nothing writes to `data/`.

| File | What it checks |
| --- | --- |
| `integration/test_api.py`, `test_auth.py`, `test_rooms.py`, `test_voice.py`, `test_growth.py` | Sign-in, rooms and groups, calls and meetings, agents, usage, upgrade from version 2 |
| `integration/test_ainanban.py` | The AiNanban link, support tickets and the feature lifecycle |
| `integration/test_workforce.py` | Employee lifecycle and identity, harness and default-deny tools, durable jobs (races, leases, retries, uncertain outcomes, cancellation, restart, approvals), the three channels and the emergency stop, delegation limits, scheduling, the model registry, device pairing and revocation |
| `integration/test_operations.py` | Products, routing and the Unplaced queue, acknowledgments, release governance, status records and audits, product access, knowledge, notifications, backups and health, upgrade from version 3, the new HTTP endpoints |
| `integration/test_frontend.py` | The installable app files, that every script's imports exist, that the new screens are wired in |
| `unit/test_routing.py`, `test_coordinator_floor.py`, `test_coordinator.py` | Routing rules and the speaking floor, by simulation, with a fake clock |
| `unit/test_providers.py` | The provider adapter contract; declared providers refuse honestly |
| `unit/test_launcher.py`, `test_launcher_supervisor.py` | Paths, line endings, the launcher on both systems; bounded restarts, a failed start not retried, clean stops, a taken port, changed packages, and a real launcher and server in a folder with spaces and Unicode |
| `unit/test_routing_speakers.py` | Several speakers, noisy transcripts, similar names, changes of addressee, interruptions, background speech |
| `integration/test_recovery.py` | Upgrades from the real 3.0.0 and 4.0.0 databases (read from Git), kill mid-upgrade, disk full, unreadable file, rollback, backup during concurrent writes |
| `integration/test_support_security.py`, `test_support_ops.py`, `test_attachments.py`, `test_agent_support.py` | Forged ticket references, outbound mail states and no promises, attachments, drafting by employees |
| `integration/test_activation.py`, `test_emergency_stop.py` | Activation at every entry point; the exact emergency stop |
| `integration/test_reference_worker.py` | A real server and real worker processes: claims, kill, lease expiry, fencing, revocation, stop |
| `integration/test_sandbox.py` | Containment of real programs (macOS; skipped where there is no boundary) |
| `integration/test_budgets.py` | Prices, budgets, atomic holds across threads and processes, settlement, approvals |
| `integration/test_calls_media.py` | Media credentials, the floor, the signalling WebSocket, suspension, cross-site requests, a real-server socket test (needs the `websockets` package) |
| `integration/test_pwa.py` | The installable app, API level refusal, what is forgotten on sign-out (the page's code is run under Node when Node is installed) |
| `integration/test_repository.py` | The read-only reader, the five documents, review and provenance (set `ECHO_LOCAL_AINANBAN` to parse real documents) |
| `integration/test_notifications_admin.py` | What a push may carry; that Administration covers every area |
| `integration/test_face_identity.py` | Faces: made once and kept through everything an employee goes through, concurrent and multi-process provisioning, approval and replacement, who may see and change what, integrity and recovery, the Companion's security policy |
| `unit/test_face.py` | The generator and checker (determinism, strict geometry, distinct faces, invalid definitions), the portrait, Echo's checker against the real renderer, the pinned renderer's hashes |
| `unit/test_face_engine_js.py` | Runs `face-engine/tests/node` under Node: the manager's lifecycle, limits and cleanup with a fake clock, states and precedence, speech, the Echo adapter, the Companion's decisions, and a scan that the engine has no network, storage or camera code |

`python scripts/benchmark.py` measures latency distributions on this computer ([results in the 4.1.0 audit](../docs/audits/2026-11-29-operational-readiness-audit.md)).

## What these tests are, and are not

They are deterministic. Workers are function calls, the provider is a mock, devices are simulated, the mailbox is a fake, and time is changed by editing a timestamp. They show that the rules hold. They do not show how a real model, a real phone, a real mailbox or real audio behaves, and they say nothing about speed on real hardware. The front end is tested as files and through the server; no browser test runs in CI, and the screens were looked at by hand on a scratch server.

An agent reporting that tests passed is a claim to check, not evidence: run the commands above.
