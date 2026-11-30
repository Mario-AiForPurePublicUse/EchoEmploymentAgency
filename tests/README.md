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
| `unit/test_launcher.py` | Paths, line endings, the launcher on both systems |

## What these tests are, and are not

They are deterministic. Workers are function calls, the provider is a mock, devices are simulated, the mailbox is a fake, and time is changed by editing a timestamp. They show that the rules hold. They do not show how a real model, a real phone, a real mailbox or real audio behaves, and they say nothing about speed on real hardware. The front end is tested as files and through the server; no browser test runs in CI, and the screens were looked at by hand on a scratch server.

An agent reporting that tests passed is a claim to check, not evidence: run the commands above.
