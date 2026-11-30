# Architecture

Echo Employment Agency is one FastAPI process that serves a plain-JavaScript front end and two APIs on one SQLite file, plus a background worker thread. Version 4.1.0. The additions of this version are specified in [specs/](specs/): employees and the harness, routing and calls, execution and scheduling, models and devices, products and support, security and data.

```
Browser (frontend/) ──HTTP, cookie────────►  api/routes   ──►  services  ──►  db (SQLite)
AiNanban (iPhone)   ──HTTP, bearer token──►  api/routes/ext_v1  ──┘   │
                                                │                     ├── intelligence layer (placeholder)
                                          sign-in gate                ├── voice (coordinator, providers)
Worker thread (background.py) ──────────────────────────────────────►├── connectors (support mailbox)
```

## Layers

Each layer talks only to the one beneath it, so any of them can be replaced without touching the others.

| Layer | Where | Responsibility |
| --- | --- | --- |
| Browser authentication | `core/auth.py`, `account_service.py`, `routes/session.py`, `api/deps.py` | Password hashes, server-side sessions, sign-in rate limit. |
| Assistant authentication | `assistant_service.py`, `routes/ext_v1.py` | One-time link codes, hashed access and refresh tokens, scopes, revocation. Independent of the cookie and of Tailscale. |
| Storage | `db/models.py`, `db/session.py`, `db/seed.py` | Tables, triggers, schema version and upgrades, sample content. |
| Conversations | `chat_service.py`, `thinking_service.py` | Board Room, direct messages, groups, call chats; the trace of what agents did. |
| Meetings | `call_service.py`, `meeting_service.py`, `voice/coordinator.py` | Calls, consent, transcripts, notes, history; who may speak. |
| Support | `ticket_service.py`, `connectors/mail.py`, `background.py` | One ticket system for email and API, approved replies, the feature lifecycle, the worker. |
| Intelligence | `intelligence/__init__.py`, `voice/layers.py` | The only way anything thinks or replies. **Placeholder:** `NotConnected`. |
| Rules | `task_service.py`, `approval_service.py`, `memory_service.py`, `org_service.py`, `onboarding_service.py`, `announcement_service.py`, `usage_service.py`, `autopilot_service.py`, `activity_service.py`, `audit_service.py`, `model_service.py` | What may happen and what gets written down. |
| Policy | `core/policy.py` | Roles, levels, scopes, task states, sensitive actions, ticket and feature vocabularies. |
| Interface | `frontend/` | Ten tabs, no build step. |

## Data

Schema version 3 in `PRAGMA user_version`. A 2.0.0 database is upgraded in place (`db/session.py`, `_from_2`: two tables are rebuilt because SQLite cannot change a CHECK, columns are added, nothing is dropped). Anything older, or newer, stops start-up with a plain message.

| Table | Holds |
| --- | --- |
| `people` | Everyone, including AiNanban (`origin='external'`): profile, level, status, reporting line, voice, extra details. |
| `users`, `sessions` | Accounts (platform role, hash, preferences) and server-side sessions. |
| `channels`, `channel_members`, `messages` | Conversations: `board`, `direct`, `group`, `call`; private or shared; groups can be archived. |
| `thinking` | What the platform recorded about an agent's work in a room. |
| `calls`, `call_participants` | A call, who was invited, joined, left, muted. |
| `meetings`, `meeting_consent`, `transcript_segments`, `meeting_items`, `meeting_metrics` | A meeting per call, consent, consented transcript, proposals and decisions, measured times. |
| `tasks`, `approvals`, `memory`, `usage`, `announcements`, `praise` | Work, approvals (classes: operational, feature development, production release), memory, usage, promotions. |
| `assistants`, `link_codes`, `assistant_tokens`, `ext_events`, `ext_audit` | The linked assistant, its one-time codes, hashed tokens, outbox, and append-only audit. |
| `tickets`, `ticket_messages` | Support tickets and every message, each under a unique message ID. |
| `activity_log`, `decision_log`, `ext_audit` | Append-only: triggers abort any change or removal. |
| `idempotency`, `models`, `meta` | Request keys, selectable models, small facts such as the mailbox cursor. |

Account role (`users.role`) and organizational level (`people.rank`) are separate columns in separate tables.

## How each requirement is met

| Requirement | Implementation |
| --- | --- |
| Persistent conversations and memory | Messages and memories are never deleted; paging by cursor. |
| Private and shared separation | `channels.visibility`, `memory.scope`, enforced in services. Someone invited to a call gets that call, not the room's history. |
| Approvals | `approval_service`: decided once, used once, only for the action approved; three classes; a decision on a feature gate moves the feature. A reply to a customer is its own approved action. |
| Duplicate execution | `Idempotency-Key` for the browser API; `request_id` for the assistant API; a message ID is stored once. |
| Append-only logs | SQLite triggers on `activity_log`, `decision_log`, `ext_audit`. |
| Consent | A transcript is written only while every person in the call has agreed. Audio has no table and no code. |
| Untrusted text | Email and API text is stored and shown. Nothing parses it for instructions; no reply is sent without a person approving it. |
| Plain-English errors | Browser API: `{"detail": ...}`. Assistant API: `{"ok": false, "error": {"code", "message"}}`. Failed sends and mailbox calls keep their stage, HTTP status and the provider's own words. |
| No commits, pushes or deploys | No code path runs a program or git (a test scans `backend/app`). A release is recorded after people did it. |

## APIs

Browser (cookie), all under `/api`. Session, people (profiles, add agent, promote), channels (rooms, groups, direct, archive, thinking, meetings), calls (start, join, leave, invite, remove, end), meetings (state, consent, transcript, items, review, task, finalize, attention, events, metrics), tasks, approvals, memory, announcements, autopilot, usage, models, assistants (link code, revoke, scopes, audit), support (overview, tickets, drafts, approve, analysis, stage, poll), home, changelog, health.

Assistant (bearer token), under `/api/ext/v1`: `register`, `token/refresh`, `token/revoke`, `health`, `support/tickets`, `features`, `events`, `activity`. Full contract: [integrations/ainanban-api-v1.md](integrations/ainanban-api-v1.md).

## Extending

- **Connect a model:** implement `ProjectManagerBackend` (`status`, `on_message`, `on_call_invite`, `on_autopilot`, `on_meeting_event`) and pass it to `intelligence.set_backend`. Answer through `chat_service.post`, `meeting_service.agent_speak` and `agent_update`, and record runs with `usage_service.record`.
- **Another mailbox provider:** one class with `status`, `fetch`, `send` in `connectors/mail.py` and the same mailbox guard.
- **Better speech or group audio:** implement the interfaces in `voice/providers.py`; see [architecture/voice.md](architecture/voice.md).
- **Describe a role or level:** fill `CAPABILITIES` or `LEVEL_ABILITIES` in `core/policy.py`; Help shows it automatically.
- **Add a person:** `org_service.create_person`, or Add Agent on screen.

## Running on Windows and over Tailscale

`scripts/echo.py` is the one launcher. `Echo.command` (Mac) and `Echo.bat` (Windows) in the repository root only find a Python 3.11 or newer and call it; with no command it starts Echo and opens the browser. It picks `.venv/Scripts/python.exe` or `.venv/bin/python` (the one place the two systems differ for good), sets `PYTHONUTF8=1`, reads passwords as UTF-8 and `.env` as UTF-8 with or without a marker, and `--host tailscale` binds to the address from `tailscale ip -4`. It checks `/api/health` first, so a second start only opens the browser, and gives the server time to close its database after Ctrl+C. A relative `ECHO_DB` is read from the repository root, so the launcher, the server and the account commands always open the same file. A non-local host with no password set is refused. `main.py` registers the `.js`, `.css`, `.json` and `.html` MIME types because Windows takes them from its registry, where `.js` is sometimes plain text.

Tailscale decides who can reach the server. The browser API needs a sign-in and the assistant API needs its own token: reaching the server proves nothing. A customer-facing deployment would put a gateway in front of `/api/ext/v1`; the API is versioned and each call is self-contained, so customers never need to join the company's tailnet.

Tailscale binding, sign-in and a first start from a fresh copy were exercised on a Mac. The tests run on Windows and macOS in GitHub Actions ([.github/workflows/tests.yml](../.github/workflows/tests.yml)). `Echo.bat` has not been run on a Windows PC. See [audits/2026-11-28-cross-platform-and-app-store-readiness.md](audits/2026-11-28-cross-platform-and-app-store-readiness.md).

Plain `http://100.x.x.x` is not a secure context: `crypto.randomUUID` is missing (request keys use `getRandomValues`) and the microphone, camera and screen sharing are refused by the browser.

## Added in 4.1.0

```
Browser ──WebSocket /api/calls/{id}/signal (origin + session checked every second)──► api/routes/signalling  (relays offers, answers, candidates; audio goes browser to browser)
Reference worker / device ──HTTP, device bearer token──► api/routes/device_bridge ──► services/job_service (leases, fencing) ──► db
services/employee_service.work_blocker ◄── every place an employee acts (jobs, delegation, tools, models, voice, backend, recovery)
services/sandbox_service ──► app/sandbox (Seatbelt on macOS; off elsewhere)      services/budget_service ──► inference_service (hold before any paid call)
services/repo_service ──► connectors/github (GET only, on Refresh) + importers/docs (text only)      services/attachment_service (quarantine, random names, scanner hook)
scripts/echo.py --supervise (bounded restarts) ◄── launchd / Task Scheduler templates
```

New dependencies: `websockets` (so uvicorn can serve the signalling socket). New packages: `app/sandbox` (the only code that runs a program), `app/workers` (the reference worker), `app/importers`. Details: [specs/](specs/). What each claim rests on, and what was only simulated: [the 4.1.0 audit](audits/2026-11-29-operational-readiness-audit.md).

## Added in 4.2.0: the Face Engine

```
Browser page (call tile, profile, Visual Appearance, Companion)
   └─ frontend/js/face.js ──► /face/engine (manager ─ governor ─ providers ─ states ─ speech)      served by Echo from face-engine/web (StaticFiles)
                                  ├─ provider open-bot-avatar ──► face-engine/web/vendor/open-bot-avatar (MIT, unmodified, pinned by hash)
                                  ├─ provider static-portrait     (SVG from DOM calls)          provider audio2face: prepared, unavailable
                                  └─ nothing else: no network, storage, camera or microphone
Browser ──HTTP──► api/routes/face ──► services/face_service ──► app/face (geometry, generator, portrait)
                                          └─► db: visual_identities, visual_history (append-only), visual_prefs
services/employee_service.create_draft, services/org_service.create_person, db/session.init_db ──► face_service.provision
face_service.replace ──► services/approval_service (action replace_visual_identity, bound to employee and revision, one use)
```

Faces are drawn by each viewer's browser from the stored definition. They are not jobs: no lease, device, scheduler or registry entry is involved, and no video track exists. New tables only (the schema version stays 5). New package `backend/app/face`; new top-level module `face-engine/` (browser engine, bundled renderer, specifications, tests). No new dependency: the renderer is bundled as static files and Node is needed only to run the browser-code tests. Details: [face-engine/README.md](../face-engine/README.md).
