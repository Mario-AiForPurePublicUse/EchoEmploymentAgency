# Echo Employment Agency

A communications and tasks interface for Krish. Krish is the only person and the administrator. **Claude Krish** is the one AI project manager and reports to Krish. Everything they discuss, decide and do is kept, and anything sensitive needs Krish's approval first.

The wider design notes, principles and open questions are in [MASTERREADME.md](MASTERREADME.md).

## The five tabs

| Tab | What it does |
| --- | --- |
| **Home** | What needs Krish (approvals, work to review, blocked work), how work stands, and what just happened. |
| **The Board Room** | A private conversation between Krish and Claude Krish. Every message is kept; earlier ones load on request. |
| **Tasks** | Requested, Active, Blocked, In Review and Completed panes. Unique IDs (`TSK-0001`), sub tasks, a review before completion, and a history for each task. |
| **Organization** | A top-down chart drawn from each person's reporting line. Every picture or name opens that person's profile. |
| **Settings** | Account, Sessions, Permissions, Intelligence (which model Claude Krish runs on), Preferences, Logs, and About (what works, what does not, the update log). |

## What is implemented and what is a placeholder

| Area | Status |
| --- | --- |
| Sign in, sign out, password change | **Implemented.** Passwords are stored as salted PBKDF2-SHA256 hashes. With no password set, nobody can sign in. |
| Sessions | **Implemented.** Kept on the server, listed in Settings, can be ended one at a time or all but the current one. A password change ends every other session. |
| Account permissions vs. organizational rank | **Implemented.** The account role (`admin`) decides what can be done in the program. Rank (Owner, Manager, ...) only describes the chart. Changing one never changes the other. |
| Board Room, private conversations | **Implemented.** Stored, ordered, paged. Private and shared conversations are kept apart by the service, not just the screen. |
| Tasks | **Implemented.** Statuses, unique IDs, sub tasks, reviewer is never the owner, blocking needs a reason, completion only after review, full history. |
| Organization chart and profiles | **Implemented.** Edit picture, job title, rank, status and responsibilities. |
| Claude Krish's memory | **Implemented** as storage: add, list and clear. Private memory is separated from shared. |
| Approvals | **Implemented.** Decided once; an approved action can be carried out once and only for the action that was approved. |
| Activity log and decision log | **Implemented.** The database refuses to change or remove a row. |
| Duplicate-execution prevention | **Implemented.** A repeated `Idempotency-Key` runs once. |
| Model choice for Claude Krish | **Implemented** as a setting. Nothing uses it yet. |
| Windows and Tailscale | **Implemented.** Tailscale was exercised on a Mac. It has not been run on a Windows PC. |
| Claude Krish's intelligence | **Placeholder.** No model is connected. A message is saved and waits; nothing replies. The connection point is `backend/app/intelligence/`. |
| Memories added automatically | **Placeholder.** Memories are added by hand. |
| Approval requests sent by Claude Krish | **Placeholder.** `approval_service.request` exists; nothing calls it yet. The one pending request is sample content. |
| Adding team members on screen | **Not built.** `org_service.create_person` exists and the chart grows from it. |
| Infrastructure settings | **Not built.** |
| Sample tasks, messages, activity | **Placeholder content.** Start with `ECHO_SAMPLE=0` for an empty database. |

## Run it

Python 3.11 or newer.

macOS / Linux:

```bash
scripts/setup.sh                 # once: a private Python environment in .venv/
scripts/set-password.sh krish    # once: choose Krish's password
scripts/start.sh                 # then open http://127.0.0.1:8770
```

Windows (Command Prompt or PowerShell):

```bat
scripts\setup.cmd
scripts\set-password.cmd krish
scripts\start.cmd
```

### Reach it from other devices over Tailscale

```bash
scripts/start.sh --host tailscale        # Windows: scripts\start.cmd --host tailscale
```

It listens on this computer's Tailscale address only (the `100.x.x.x` address from `tailscale ip -4`), not on the Wi-Fi or LAN address. Open `http://<that address>:8770` from another device on the tailnet. It will not start on any non-local address until a password exists.

On Windows, allow the port through the firewall for the Tailscale range only (administrator PowerShell, once):

```powershell
New-NetFirewallRule -DisplayName "Echo Employment Agency" -Direction Inbound -Protocol TCP -LocalPort 8770 -RemoteAddress 100.64.0.0/10 -Action Allow
```

Starting automatically when the PC boots is not set up.

### Settings

| Variable | Meaning |
| --- | --- |
| `ECHO_HOST` | `127.0.0.1` (default), `tailscale`, or an address. |
| `ECHO_PORT` | Default `8770`. |
| `ECHO_DB` | Database file. Default `data/echo.sqlite3`, created on first start. |
| `ECHO_SAMPLE` | `0` starts a new database without sample content. |

Put them in `.env` (not committed; see `.env.example`) or in the environment.

### Moving from v1.0.0

The v1.0.0 database has a different shape and is not carried over. v2.0.0 refuses to open it and says so. Delete `data/echo.sqlite3` once, then start again.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests/integration -v                 # 60 tests: API, sign-in, rules, logs, duplicate requests
.venv/bin/python -m unittest discover -s tests/unit -p 'test_launcher.py' -v  # 9 tests: paths, line endings, Tailscale lookup
```

On Windows the interpreter is `.venv\Scripts\python.exe`.

## Layout

| Path | What is in it |
| --- | --- |
| `frontend/` | `index.html`, `css/app.css` and plain JavaScript modules in `js/`. No build step. |
| `backend/app/` | `api` (routes, sign-in check), `services` (the rules), `core` (settings, auth, policy), `db` (tables and sample content), `intelligence` (where a model connects). |
| `scripts/` | `echo.py` (the launcher) and `setup`, `start`, `set-password` wrappers for `.sh` and `.cmd`. |
| `docs/` | [Architecture](docs/ARCHITECTURE.md), [decisions](docs/DECISIONS.md) and the [update log](docs/changelog.json) that Settings shows. |
| `tests/` | `integration/` and `unit/`. |

Releases follow semantic versioning: a major version is for a major improvement, a minor one for a feature or small improvement, a patch for a fix. Each release gets an entry at the top of `docs/changelog.json`.
