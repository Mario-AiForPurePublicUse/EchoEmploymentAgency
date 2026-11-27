# Architecture

Echo Employment Agency is one FastAPI process that serves a plain-JavaScript front end and the JSON API behind it, on one SQLite file. Version 2.0.0.

```
Browser (frontend/)  ──HTTP, cookie──►  api/routes  ──►  services  ──►  db (SQLite)
                                           │               │
                                      sign-in gate     intelligence layer (placeholder)
```

## Layers

Each layer talks only to the one beneath it, so any of them can be replaced without touching the others.

| Layer | Where | Responsibility |
| --- | --- | --- |
| Authentication | `core/auth.py`, `services/account_service.py`, `api/routes/session.py`, `api/deps.py` | Password hashes, server-side sessions, sign-in rate limit, who is signed in. |
| Storage | `db/models.py`, `db/session.py`, `db/seed.py` | Tables, triggers, schema version, connection, sample content. |
| Communications | `services/chat_service.py`, `api/routes/chat.py` | Conversations and messages, private or shared, paged. |
| Intelligence | `intelligence/__init__.py` | The only way anything thinks or replies for Claude Krish. **Placeholder:** `NotConnected`. |
| Rules | `services/task_service.py`, `approval_service.py`, `memory_service.py`, `org_service.py`, `activity_service.py`, `home_service.py`, `model_service.py` | What may happen and what gets written down. |
| Policy | `core/policy.py` | Account roles, ranks, task states, which actions are sensitive. |
| Interface | `frontend/` | Five tabs, no build step. |

## Data

Schema version 2, held in `PRAGMA user_version`. An older database stops start-up with a plain message.

| Table | Holds |
| --- | --- |
| `people` | Everyone in the organization: name, job title, rank, employee type, status, `reports_to`, responsibilities, picture, model. |
| `users`, `sessions` | Sign-in accounts (role, password hash, preferences) and server-side sessions (SHA-256 of the cookie token, expiry). |
| `channels`, `channel_members`, `messages` | Conversations. `visibility` is `private` or `shared`. The Board Room is the private channel `board:krish`. |
| `tasks` | `TSK-0001`-style keys, status, priority, owner, reviewer, parent, blocked reason. |
| `approvals` | `APR-0001`-style keys, action, status, decided and consumed times. |
| `memory` | Claude Krish's memory, `scope` private or shared. |
| `activity_log`, `decision_log` | Append-only. Triggers abort any `UPDATE` or `DELETE`. |
| `idempotency` | Request keys and the answer each produced. |
| `models`, `meta` | Selectable models; the sample flag. |

Account role and organizational rank are separate columns in separate tables. `users.role` (`admin`) is checked by `requires(...)` on routes; `people.rank` is only displayed and drawn.

## How each requirement is met

| Requirement | Implementation |
| --- | --- |
| Persistent conversations | `messages` rows are never deleted; `GET /channels/{id}/messages?before=` pages backwards. |
| Persistent memory | `memory` table, `memory_service`; add and forget are both logged. |
| Private / shared separation | `channels.visibility` and `memory.scope`, enforced in `chat_service` and `memory_service`. |
| Structured tasks, unique IDs | `task_key(id)` gives `TSK-0001`; statuses in `policy.TASK_STATUSES`; completion only from In Review; reviewer is never the owner; blocking requires a reason. |
| Approval controls | `policy.SENSITIVE_ACTIONS`. `approval_service.request` (no HTTP route, so a screen cannot fake one), `decide` (once, 409 after), `consume` (once, only for the approved action). |
| Append-only logs | Four SQLite triggers; `activity_service.record` and `record_decision` are the only writers. |
| Duplicate-execution prevention | `Idempotency-Key` header; `core/idempotency.run_once` runs the action inside `BEGIN IMMEDIATE`, stores the answer, and replays it for a repeated key. The same key with a different request is refused. |
| Modular layers | The layers above. `intelligence.set_backend(...)` is how a model is connected. |
| Plain-English errors | `core/errors.py` and the handlers in `main.py` return `{"message": ...}`; the front end shows it as is. |
| Sign-in and sessions | PBKDF2-SHA256, 600,000 iterations, per-password salt. Cookie is HttpOnly, SameSite=Strict, Secure on https. `sign_in_gate` in `main.py` refuses every `/api` call except sign-in and health when there is no live session. |
| Extensible organization | `reports_to` defines the chart. `org_service.create_person` adds someone; the chart and profiles need no change. No screen calls it. |

## API

All under `/api`. Everything except `POST /login` and `GET /health` needs a signed-in session.

| Area | Routes |
| --- | --- |
| Session | `GET /session`, `POST /login`, `POST /logout`, `POST /password`, `PUT /preferences`, `GET /sessions`, `POST /sessions/end-others`, `DELETE /sessions/{id}` |
| People | `GET /people`, `GET /people/{id}`, `PATCH /people/{id}`, `PUT` and `DELETE /people/{id}/picture`, `GET /org`, `GET /manager` |
| Conversations | `GET /channels`, `GET /channels/{id}`, `GET` and `POST /channels/{id}/messages` |
| Tasks | `GET` and `POST /tasks`, `GET` and `PATCH /tasks/{id}`, `POST /tasks/{id}/comments` |
| Approvals | `GET /approvals`, `POST /approvals/{id}/decision`, `GET /decisions` |
| Memory | `GET` and `POST /memory`, `DELETE /memory/{id}` |
| Home and logs | `GET /home`, `GET /activity` |
| Models | `GET` and `POST /models`, `DELETE /models/{id}`, `PUT /agents/models` |
| Other | `GET /changelog`, `GET /health` |

## Extending

- **Connect a model:** implement `ProjectManagerBackend` (`status`, `on_message`) and pass it to `intelligence.set_backend`. A reply goes into the same conversation through `chat_service.post`; a sensitive action starts with `approval_service.request` and runs only after `approval_service.consume`.
- **Add a person:** call `org_service.create_person` with a `reports_to`. The chart places them under that person.
- **Add a sensitive action:** add it to `SENSITIVE_ACTIONS` in `core/policy.py`. Settings lists it automatically.
- **Change the schema:** raise `SCHEMA_VERSION` in `core/config.py` and add the migration; `init_db` currently refuses anything older than the current version.

## Running on Windows and over Tailscale

`scripts/echo.py` is the one launcher; the `.sh` and `.cmd` files only call it. It picks `.venv/Scripts/python.exe` or `.venv/bin/python`, sets `PYTHONUTF8=1`, reads passwords as UTF-8, and `--host tailscale` binds to the address from `tailscale ip -4` (the macOS app path and the two Windows install paths are tried when `tailscale` is not on `PATH`). A non-local host without any password set is refused. `.gitattributes` keeps `.sh` files LF and `.cmd` files CRLF. `main.py` registers the `.js`, `.css`, `.json` and `.html` MIME types, because Windows takes them from its registry, where `.js` is sometimes plain text and the browser then refuses to run the script modules.

Tailscale binding and sign-in were exercised on a Mac. The Windows paths are covered by unit tests of the path, line-ending and Tailscale-lookup logic, and have not been run on a Windows PC.

Plain `http://100.x.x.x` is not a secure context, so the browser's `crypto.randomUUID` is missing; the front end builds request keys from `crypto.getRandomValues`.
