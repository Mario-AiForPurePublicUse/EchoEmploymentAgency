# Echo Employment Agency

![Version](https://img.shields.io/badge/version-4.2.0-0B5D52)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-009688)
![SQLite](https://img.shields.io/badge/SQLite-003B57)

A workplace for one human and a team of AI employees. Krish, the administrator, talks to Claude Krish and other agents in chat rooms and voice meetings, hands out work as tracked tasks, decides what needs his approval, and answers customers through a support desk. The same support desk takes feedback from **AiNanban**, a separate iPhone assistant, through a documented API.

Everything is kept: conversations, memory, decisions, meetings and logs. Anything sensitive waits for a person's approval first.

> **Where it stands.** The platform, its APIs and its tests are built. **No AI model is connected yet**, so agents do not reply, join calls or work on their own. The support mailbox needs credentials before it connects. [Status](#project-status) lists what is real and what is a placeholder.

## Contents

- [Features](#features)
- [Project status](#project-status)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Usage](#usage)
- [Architecture](#architecture)
- [APIs](#apis)
- [Security and privacy](#security-and-privacy)
- [Testing](#testing)
- [Project structure](#project-structure)
- [Documentation](#documentation)
- [Roadmap and known limitations](#roadmap-and-known-limitations)
- [Contributing](#contributing)
- [License](#license)

## Features

**Communication**
- A private **Board Room** with Claude Krish, direct messages with everyone, and group chats of up to 10 people that can be archived.
- Every room has **Chat**, **Thinking** (what the platform recorded about an agent's work) and **Meetings** tabs.
- **Voice meetings** from any room or an agent's profile: tiles with each person's activity, microphone and connection state, invite and remove people, a live transcript, and the call's own chat room.
- A **conversation coordinator** so only one agent speaks at a time, a person can always interrupt, and agents cannot trigger each other in a loop.
- **Audio between people** in a call, browser to browser and encrypted, set up over Echo's own signalling; a moderator controls who may speak (grant, revoke, invite, interrupt, mute); a media server (LiveKit) can be added later.
- A **face for every AI employee**, made automatically and kept for good, drawn in the browser with no GPU: it listens, speaks, thinks, works, waits for approval and shows a problem without ever turning into a symbol. Faces move in calls and profiles, appear as still portraits everywhere else, and have a standalone Companion page. See [face-engine/](face-engine/README.md).
- **Meeting notes** and history: decisions, action items and proposed tasks stay proposals until a person confirms them.

**Work and organization**
- **Tasks** with unique IDs, sub tasks, a review step before completion and a full history.
- An **organization chart**, fully editable profiles, adding agents with automatic onboarding, promotions with an announcement board, eight levels and four platform roles.
- **Usage** by agent and model choice (Claude models), and an **Autopilot** switch.

**Support**
- One **ticket system for email and the AiNanban API** with no duplicates, categories, threaded replies, and drafts that are only sent after approval.
- **Feature requests** with a lifecycle where development and release each need a person's approval. Echo never commits, pushes or deploys.
- A **background worker** that reads the support mailbox with no browser open.

**Trust**
- Sign-in with server-side sessions, account suspension that ends everything at once, protection against other sites' pages, an approval system (bound to who asked, what exactly, and their permissions; decided once, used once, revocable), and append-only activity, decision and audit logs.
- An **emergency stop** that has exact semantics (work cancelled or marked uncertain, voice cut, devices suspended, queued work held, resume only by a person), and **spending controls** (approved prices, budgets, atomic holds) that must pass before any paid work could start.
- A **sandbox** for running commands for future coding employees, only inside a proved operating-system boundary (macOS today; off elsewhere).
- A written meeting transcript only while everyone present agrees. Audio is never recorded.
- Light, Dark or System appearance.

## Project status

| Area | Status |
| --- | --- |
| Chat rooms, groups, tasks, approvals, memory, logs, organization, profiles, usage, Autopilot switch, appearance | **Implemented** |
| Voice meetings: records, consent, transcript, coordinator, notes, history, voice profiles, browser speech | **Implemented.** |
| Audio between people (WebRTC through Echo's signalling) | **Verified once, manually,** between two separately signed-in browsers on one Mac with synthetic tones; reconnect and live revocation too. **Not** verified on separate devices, over a NAT or relay, or with a microphone. No LiveKit or TURN server exists. |
| Floor control, media credentials, per-person routing | **Integration-tested.** Tokens were never accepted by a real media server. |
| Activation enforced everywhere, exact emergency stop, bound approvals | **Implemented and tested.** Nobody is activated. |
| Reference worker (a real process over the device bridge) | **Integration-tested** on macOS with real server and worker processes; synthetic jobs only. |
| Sandbox for commands | **Implemented and tested on macOS.** Off on other systems. |
| Prices, budgets, atomic holds | **Implemented and tested with synthetic work.** No paid provider is connected. |
| Support-ticket reference fix, attachments, review queue | **Implemented and tested.** The live mailbox stays disabled until you approve it. |
| Read-only repository reader and document imports | **Implemented and tested with a stand-in transport and AiNanBan's local documents.** Nothing was fetched from GitHub. |
| Bounded restart supervisor, upgrade and rollback proof | **Implemented and tested on macOS.** Not run on Windows. |
| Support tickets, feature lifecycle, background worker | **Implemented** and tested |
| AiNanban API (support and feedback) | **Implemented and tested** with requests that stand in for the app. The iPhone app does not call it yet. |
| Support mailbox `support@aiforpurepublicuse.ai` | **Connector written, not connected.** Needs credentials; tested only against a fake transport. |
| Employee lifecycle, harnesses, default-deny tools, New Employee wizard | **Implemented and tested.** Nobody is activated: activation is switched off. |
| Message and meeting routing, speaking floor, three channels per employee | **Implemented and tested** by simulation. No real audio or model. |
| Durable jobs, delegation, scheduler, provider adapters | **Implemented and tested** with deterministic workers and a mock provider. No real model ran. |
| Model registry, computing resources, device pairing and bridge protocol | **Implemented and tested** with simulated devices. The NAS was not read; no device was paired. |
| Products (AiNanBan first), status records, audits, releases, acknowledgments | **Implemented and tested.** No live account, store or mailbox is connected. |
| Administration, notifications, checked backups, health, installable app | **Implemented and tested.** The app installs only over HTTPS; not tried. |
| Every agent's intelligence | **Placeholder.** Messages are saved and wait; nothing answers, no agent joins a call, Autopilot starts no work. Real usage is zero. |
| Role and level permissions | **Created, not described yet** (only Administrator and Super User promotion are defined) |
| Local models on a NAS, local speech recognition and voices, LiveKit group audio | **Not built.** Evaluated in [docs/architecture/voice.md](docs/architecture/voice.md). |
| Windows and Mac | One launcher for both, double-clicked as `Echo.bat` or `Echo.command`. Run on a Mac, including a fresh first start. The tests are set to run on Windows and macOS in GitHub Actions on every push. **`Echo.bat` has not been run on a Windows PC.** |

Sample content (tasks, messages, usage) fills a new database until you start with `ECHO_SAMPLE=0`.

## Getting started

### Prerequisites

- Python 3.11 or newer on a Mac or a Windows PC ([python.org/downloads](https://www.python.org/downloads/); on Windows tick "Add python.exe to PATH")
- Chrome or Safari for voice calls (they provide speech recognition)
- Optional: [Tailscale](https://tailscale.com) to reach Echo from other devices

No database server and no front-end build are needed.

### Install and run

```bash
git clone https://github.com/Mario-AiForPurePublicUse/EchoEmploymentAgency.git
```

Then double-click the file for your system in the repository folder:

| System | Double-click | Or from a terminal |
| --- | --- | --- |
| Mac | `Echo.command` | `./Echo.command` |
| Windows | `Echo.bat` | `Echo.bat` |

Both do the same thing, through the one launcher `scripts/echo.py`. The first time, it makes the private Python environment (`.venv`, needs an internet connection), asks you to choose Krish's password (stored only as a salted hash), starts Echo and opens it in your browser at http://127.0.0.1:8770. Later starts skip straight to opening it. If Echo is already running, it only opens the browser. Stop it with Ctrl+C or by closing the window; Windows may then ask "Terminate batch job (Y/N)?", answer Y.

A Mac may refuse to open `Echo.command` after a download as a zip ("unidentified developer"); right-click it, choose Open, then Open. If it says it has no permission, run `chmod +x Echo.command` once. A clone made with git keeps the permission.

The same launcher takes options. Put them after the file name:

```bash
./Echo.command set-password krish        # change a password (Windows: Echo.bat set-password krish)
./Echo.command accounts                  # list the accounts and who has a password
./Echo.command start --port 9000         # another port; add --open to open the browser
./Echo.command setup                     # only make the private Python environment
```

Sign in as `krish` with the password you chose. The first start creates `data/echo.sqlite3`.

The microphone, camera and screen sharing need `http://127.0.0.1:8770` on the computer that runs Echo, or https. A plain `http://100.x.x.x` Tailscale address does not allow them.

### Reach it from other devices over Tailscale

```bash
./Echo.command start --host tailscale        # Windows: Echo.bat start --host tailscale
```

It listens on this computer's Tailscale address only, never the Wi-Fi or LAN address, and refuses to start on a non-local address until a password exists. On Windows, allow the port for the Tailscale range only (administrator PowerShell, once):

```powershell
New-NetFirewallRule -DisplayName "Echo Employment Agency" -Direction Inbound -Protocol TCP -LocalPort 8770 -RemoteAddress 100.64.0.0/10 -Action Allow
```

Tailscale decides who can reach Echo. Echo still requires its own sign-in, and AiNanban its own token.

### Upgrading

A 4.0.0 database (version 4) is upgraded to 4.1.0 (version 5) in place the first time it starts, with a read-only copy kept beside it. **Take a backup with the running version first and follow [the upgrade and rollback steps](docs/runbooks/backup-recovery.md).** A 2.0.0 database is upgraded in place the first time 3.0.0 starts and keeps everything. Stop Echo and copy `data/echo.sqlite3` first; `data/` is not tracked by git. A 1.0.0 database is refused with an explanation: delete the file once and start again.

A 4.1.0 database (version 5) opens in 4.2.0 as it is: Echo adds three tables for the faces and proposes a face for each existing employee, whose picture stays until you approve it. **Take a backup first** (see [the face notes in the backup runbook](docs/runbooks/backup-recovery.md#faces-420)).

### Running it without anyone signed in

The background worker lives inside the server, so Echo has to keep running to read the mailbox. `Echo.command start --supervise` keeps it running safely: a server that stops after working is started again at most 5 times in 10 minutes, one that fails to start is not started again, and after giving up it leaves `data/crash-loop.json` and stays off until you run `start --reset-crash-loop` (see [deployment](docs/runbooks/deployment.md)). Starting at boot is not set up; the options for Windows and macOS are in [docs/integrations/support-mailbox.md](docs/integrations/support-mailbox.md).

## Configuration

Settings come from the environment or a `.env` file in the repository root (not committed; copy [.env.example](.env.example)).

| Variable | Default | Meaning |
| --- | --- | --- |
| `ECHO_HOST` | `127.0.0.1` | `127.0.0.1`, `tailscale`, or an address |
| `ECHO_PORT` | `8770` | Port |
| `ECHO_DB` | `data/echo.sqlite3` | Database file |
| `ECHO_SAMPLE` | `1` | `0` starts a new database without sample content |
| `ECHO_PUBLIC_URL` | | The address shown to AiNanban when linking |
| `ECHO_SUPPORT_ADDRESS` | `support@aiforpurepublicuse.ai` | The one mailbox support may use; the connector refuses any other account |
| `ECHO_MAIL_PROVIDER`, `ECHO_GMAIL_CLIENT_ID`, `ECHO_GMAIL_CLIENT_SECRET`, `ECHO_GMAIL_REFRESH_TOKEN` | | Mailbox credentials. All four are needed. See the [mailbox guide](docs/integrations/support-mailbox.md). |
| `ECHO_WORKER`, `ECHO_WORKER_SECONDS` | `1`, `60` | Turn the background worker off with `0`; how often it runs |
| `ECHO_TRANSCRIPT_DAYS` | `30` | How long a consented transcript is kept |
| `ECHO_ALLOW_ACTIVATION` | `0` | Only `1` lets an employee be activated **and** work. Leave it `0`: no employee is connected |
| `ECHO_HTTPS`, `ECHO_ALLOWED_ORIGINS` | | `1` when Echo is reached over https (the cookie becomes Secure); extra https origins that may open the call socket and send changes. See [tailscale-https](docs/runbooks/tailscale-https.md) |
| `ECHO_STUN_URLS`, `ECHO_TURN_URLS`, `ECHO_TURN_SECRET` | | Network servers for calls across networks. None by default |
| `ECHO_LIVEKIT_URL`, `ECHO_LIVEKIT_API_KEY`, `ECHO_LIVEKIT_API_SECRET` | | A media server for larger calls. Not deployed |
| `ECHO_SANDBOX_EXECUTABLES`, `ECHO_WORKSPACES` | none, `data/workspaces` | The programs a sandboxed command may run (full paths); where task workspaces are made |
| `ECHO_GITHUB_TOKEN` | | A fine-grained read-only token for one repository (Metadata, Contents, Checks, Commit statuses: read). Nothing is fetched unless you press Refresh |
| `ECHO_BACKUP_HOURS`, `ECHO_BACKUP_KEEP`, `ECHO_BACKUP_DIR` | `24`, `14`, `data/backups` | Scheduled backups |
| `ECHO_ASR`, `ECHO_TTS`, `ECHO_VOICE_TRANSPORT` | `browser` | Speech recognition, voices and audio transport. Only `browser` exists. |

## Usage

1. **Sign in** and open **Home** to see what needs you and the announcement board.
2. **The Board Room** or **Chat Rooms**: write to Claude Krish. With no model connected the message is saved and the Thinking tab says it is waiting.
3. **Press Call** in a room to start a voice meeting. Allow a transcript if you want one, review the notes afterwards, and confirm what should become a task.
4. **Tasks**: create, assign, review and complete work. **Home** lists approvals waiting for you.
5. **Organization**: open any profile, change it, add an agent (it is onboarded straight away), or promote someone.
6. **Link AiNanban**: Organization, External Agents, Link. Give the app the one-time code and the server address. See the [handoff](docs/integrations/ainanban-handoff.md).
7. **Support**: work the ticket queue, draft a reply and approve it to send, and move feature requests through their lifecycle.
8. **Help** explains every screen, the levels and roles, and what is real. **Update Log** lists every version.

## Architecture

One FastAPI process serves the interface, two APIs and a background worker on one SQLite file.

```
Browser ──cookie──►  /api (routes) ──► services ──► SQLite
AiNanban ─bearer──►  /api/ext/v1   ──┘      │
Worker thread ───────────────────────────────┴── intelligence (placeholder), voice, mailbox connector
```

| Layer | Responsibility |
| --- | --- |
| `backend/app/api` | Routes and the sign-in gate |
| `backend/app/services` | The rules: chat, calls, meetings, tasks, approvals, tickets, assistants, usage, onboarding |
| `backend/app/voice` | The conversation coordinator and the speech provider interfaces |
| `backend/app/connectors` | The support mailbox connector |
| `backend/app/intelligence` | Where a model connects. Today a placeholder that says nothing is connected. |
| `backend/app/db` | Tables, triggers, the 2 to 3 upgrade |
| `frontend/` | Plain HTML, CSS and JavaScript modules. No build step. |

The full description, the data model and how each requirement is met are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## APIs

- **Browser API**, under `/api`, authenticated by the sign-in cookie. Used by the interface.
- **AiNanban API**, under `/api/ext/v1`, authenticated by bearer tokens from a one-time link code, scoped and revocable, with its own error envelope. Specification: [docs/integrations/ainanban-api-v1.md](docs/integrations/ainanban-api-v1.md).
- `GET /api/health` answers without a sign-in.

## Security and privacy

- Passwords are salted PBKDF2-SHA256 hashes. Sessions live on the server and can be listed and ended. Wrong passwords and wrong link codes are rate limited.
- Assistant tokens are random, stored only as hashes, scoped, revocable, and rotated on refresh; reusing a refresh token revokes everything from that registration.
- Reaching the server over Tailscale proves nothing: every call is authenticated.
- Nothing leaves Echo without a person's approval. An approval is decided once and used once. Feature development and release each need their own human approval.
- Text from outside (emails, tickets, attachments, meetings, repository documents) is stored and shown as text. It is never interpreted as an instruction. A ticket number or a `[SUP-n]` tag in a subject is not a credential: only a stored message reference from the same customer to the same mailbox continues a ticket.
- Pages on other sites cannot make your browser change anything here, or open a call socket; a suspended account is out everywhere within a second.
- The activity log, decision log and assistant audit cannot be changed or removed.
- Audio is never recorded. A transcript exists only while everyone present agrees, is readable only by people who were there, and is removed after the retention period.
- The support connector checks that its credentials belong to the support mailbox and refuses any other account.
- `.env` and `data/` are ignored by git. Never commit a password, token or database.

Report a vulnerability privately to the maintainers. Do not open a public issue for it.

## Testing

```bash
.venv/bin/python -m unittest discover -s tests/integration   # API, sign-in, rooms, meetings, support, AiNanban, workforce, products, operations, front end files, upgrade
.venv/bin/python -m unittest discover -s tests/unit          # routing, the speaking floor, provider contract, the coordinator, the launcher
```

On Windows the interpreter is `.venv\Scripts\python.exe`. [The workflow](.github/workflows/tests.yml) runs all three commands on Windows and macOS, Python 3.11 and 3.13, on every push. Tests use scratch databases and never touch `data/`. Real audio, a real mailbox and a real iPhone are not part of them.

## Project structure

```
frontend/            the interface (index.html, css/, js/)
face-engine/         the Face Engine: browser engine, bundled Open Bot Avatar renderer, Companion page, specifications, tests
backend/app/         api/, services/, voice/, connectors/, intelligence/, db/, core/, schemas/, background.py, main.py
Echo.command, Echo.bat   the two files to double-click (Mac, Windows); both call scripts/echo.py
scripts/             echo.py, the one launcher: setup, start, set-password, accounts, backup, health, check-backup, restore
tests/               integration/ and unit/
docs/                architecture, integrations, decisions, runbooks, the update log
data/                the database (created on first start, not tracked)
agents/, audit/, infrastructure/, models/, orchestrator/, projects/, sandbox/
                     design notes from the planning phase (see MASTERREADME.md); not used by the running app
```

## Documentation

| Document | What it covers |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Layers, data, APIs, extension points |
| [docs/architecture/voice.md](docs/architecture/voice.md) | Voice meetings, the coordinator, consent, performance and limits |
| [docs/specs/employees-and-harness.md](docs/specs/employees-and-harness.md) | Identity, lifecycle, harness, instruction hierarchy, historical agents |
| [docs/specs/routing-and-calls.md](docs/specs/routing-and-calls.md) | Routing rules, speaking floor, three channels, voice providers, LiveKit evaluation |
| [docs/specs/execution-and-scheduling.md](docs/specs/execution-and-scheduling.md) | Jobs, leases, delegation, scheduler, provider adapters |
| [docs/specs/models-and-devices.md](docs/specs/models-and-devices.md) | Model registry, computing resources, pairing and the device bridge |
| [docs/specs/products-and-support.md](docs/specs/products-and-support.md) | Products, monitoring, support, acknowledgments, release governance, notifications |
| [docs/specs/security-and-data.md](docs/specs/security-and-data.md) | Permission architecture, threat model, schema and migration, API contracts |
| [docs/runbooks/backup-recovery.md](docs/runbooks/backup-recovery.md) | Backups, restore, health, always-on |
| [docs/design/ui-and-unslop.md](docs/design/ui-and-unslop.md) | UI guidelines, accessibility, the installable app, the Unslop review |
| [docs/audits/2026-11-29-workforce-infrastructure-audit.md](docs/audits/2026-11-29-workforce-infrastructure-audit.md) | What was built, what was verified, findings and blockers |
| [docs/integrations/ainanban-api-v1.md](docs/integrations/ainanban-api-v1.md) | The complete AiNanban API contract |
| [docs/integrations/ainanban-handoff.md](docs/integrations/ainanban-handoff.md) | A short integration guide for the AiNanban developer |
| [docs/integrations/support-mailbox.md](docs/integrations/support-mailbox.md) | Connecting the support mailbox |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Dated decisions and why |
| [docs/changelog.json](docs/changelog.json) | The update log shown in the app |
| [docs/runbooks](docs/runbooks) | Backup, deployment, incident response |
| [docs/audits/2026-11-28-cross-platform-and-app-store-readiness.md](docs/audits/2026-11-28-cross-platform-and-app-store-readiness.md) | What differs between Windows and Mac, what was fixed, and what an app store release still needs |
| [MASTERREADME.md](MASTERREADME.md) | The wider design notes and open questions |
| [backend/README.md](backend/README.md), [frontend/README.md](frontend/README.md) | Module maps and rules per side |

## Roadmap and known limitations

Next, roughly in order:

1. **Connect a model** through `intelligence.set_backend`, so agents reply, join calls and work on Autopilot.
2. **Connect the support mailbox** by setting its credentials, then verify it against the real mailbox.
3. **AiNanban's side of the link**, then testing from a real iPhone (including whether iOS accepts the Tailscale address over plain HTTP).
4. **Group voice beyond a handful of people**: a self-hosted audio server (LiveKit) and TURN, checked with real devices ([the checklist](docs/runbooks/calls-and-media.md)), plus local speech recognition and voices.
5. **Local models** stored on the NAS server, added to the model picker.
6. **Describe each level and platform role**, then enforce them.
7. **Run it on the Windows host**: double-click `Echo.bat` there once, then set up starting at boot.

Known limits today: no agent answers; call audio is browser to browser only (verified between two browsers on one computer, not on separate devices or across networks); obsolete AI speech can take up to about 0.8 s to stop in the browser; browser speech recognition quality varies, and in Chrome the audio goes to Google; only one AiNanban registration is active at a time.

## Contributing

- Run the three test commands above before sending a change, and add a test for what you change.
- Keep errors in plain English and keep the real cause (stage, status, the provider's own message). Do not turn different failures into one generic message.
- Do not add a dependency, an agent or a service without a stated purpose and cost.
- Every release gets an entry at the top of `docs/changelog.json` and follows semantic versioning: a major version for a major improvement, a minor one for a feature or small improvement, a patch for a fix.
- Update the docs and the [Project status](#project-status) table when what is real changes.
- Do not commit secrets, `.env` or `data/`.

## License

No license has been chosen yet, so the code is not licensed for use or reuse by others. Add a `LICENSE` file to set the terms.
