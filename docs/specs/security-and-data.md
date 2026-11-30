# Permissions, threat model, schema, migration and contracts

Version 4.1.0.

## Permission architecture

Authorization is code, never prompt. Layers, outermost first:

1. **Network.** Echo listens on 127.0.0.1 or the Tailscale address. Reachability grants nothing.
2. **Identity.** Browser: a signed-in cookie (hashed token, expiry, revocation, rate-limited sign-in). Assistant link: scoped bearer tokens. Devices: scoped bearer credentials, one per device, hashed, revocable. Each uses its own prefix (`/api/`, `/api/ext/v1/`, `/api/device/v1/`); a device credential does not open the browser API and a cookie does not open the device bridge.
3. **Role.** `policy.CAPABILITIES`: administrator, super user, moderator, user. New capabilities `products` and `infrastructure` (devices, models, jobs, backups, emergency stop, administration). Rank is separate and grants nothing.
   Reading employee configuration, harnesses, history, jobs, the model and device registries and the scheduler needs `infrastructure` too, because they hold owner preferences, device addresses and work payloads; tested with a colleague account (`Http.test_a_colleague_without_the_administrator_role...`).
4. **Product access.** Administrator, owner or assigned person. It covers the product's own screens and also its tasks (list, read, change, comment, evidence, dependencies), knowledge (search, listing, history), and the activity log, decision log and approvals lists, which leave out lines about a product the viewer may not open.
5. **Employee authority.** Lifecycle (only Active works), default-deny tool list, knowledge scopes, resources, privacy, limits; never-granted tools; no self-change.
6. **Approvals.** Only a person decides; one use; bound to action, target, parameters, limits and expiry.
7. **Lease and fencing.** Work carries a token and expiry; stale holders are refused.
8. **Audit.** The activity log and decision log are append-only. Security-relevant events (refused tools, refused pairing, device approval and revocation, lifecycle changes, model state changes, stops, conversation revocations) appear on Administration, Security.

## Threat model

| Threat | Control | Evidence |
| --- | --- | --- |
| Instructions hidden in email, web pages, files or transcripts | Retrieved content is fenced as untrusted; permissions come from the database | `Harness.test_words_in_untrusted_content...` |
| An employee grants itself a tool, approves its own request, changes its lifecycle | Only a person decides; refused in code | `Employees`, `Jobs.test_an_employee_cannot_approve...` |
| Unbounded delegation or loops | Depth, fan-out, open-piece caps, loop check, narrowing only | `Delegation` |
| A request that approves one thing used for another | Approval binding and expiry | `Jobs.test_an_employee_cannot_approve...`, `Governance` |
| Duplicate execution (retry, race, restart) | Atomic claim, idempotency key, leases, `uncertain` state | `Jobs` |
| A stale worker finishing work it no longer owns | Token and expiry checks, authority re-check | `Jobs`, `Channels` |
| A rogue or replayed device | Single-use hashed code, approval step, scoped hashed credential, revocation, own-job check, rate limit | `Devices` |
| A customer email routing to the wrong product or being acted on | Routing from the mailbox Echo read it from (the To header is the sender's claim and is not used); text shown, never obeyed; no product, no acknowledgment | `Products`, `Mail` |
| An acknowledgment sent to a forged From address | Not sent unless the provider reports a passing DKIM, SPF or DMARC result; one per ticket, 3 a day per address | `Mail` |
| Product settings changed around the acknowledgment approval | Settings are not writable through the product update; live mode only through its approval | `KnowledgeWrites.test_product_settings...` |
| A plain account writing into an employee's memory or publishing company knowledge | Own memory only; shared knowledge from anyone but the administrator is a proposal | `KnowledgeWrites` |
| Acknowledgment loops and floods | One per ticket, automated senders skipped, 3 a day per address | `Acknowledgments` |
| A quarantined model used | Not schedulable, not selectable | `Scheduling`, `ModelRegistry` |
| Release claimed without proof | Needs approval for that version plus evidence | `Governance` |
| Database loss or corruption | Checked backups, restore check, never overwrite | `Operations` |
| Database in a synced or network folder | Health warning | `Operations` |

Not covered, by design or by lack of a feature: a compromised owner account or computer; malicious code on the Echo host; denial of service from inside the tailnet beyond the queue limits; a device lying about its capabilities (the owner approves it; the scheduler only trusts what a person approved); prompt-level jailbreaks of a real model (no model is connected, and tools are enforced by code regardless); isolated working environments for coding employees (a design requirement, no sandbox exists yet); Echo does not yet record prices, so spending limits cannot be enforced; secrets are not encrypted at rest beyond hashing tokens and passwords (mailbox credentials live in the environment, never in the database).

## Schema and migration

SQLite, version 4 (`PRAGMA user_version`, `config.SCHEMA_VERSION`). New tables: `employees`, `employee_history`, `harness_versions`, `storage_mappings`, `model_registry`, `resources`, `resource_models`, `device_invites`, `device_credentials`, `jobs`, `job_events`, `employee_channels`, `delegations`, `routing_state`, `conversation_permissions`, `objectives`, `projects`, `milestones`, `task_dependencies`, `task_evidence`, `products`, `product_members`, `product_releases`, `product_status`, `product_audits`, `product_routes`, `ack_templates`, `acknowledgments`, `notifications`, `notification_prefs`. New columns on `tickets` (product, assignee, app version, release), `tasks` (product, project, milestone, objective, due date, acceptance), `memory` (product, category, title, verification, review, version, superseded by, provenance, reviewer, retention), `approvals` (binding, expires).

The step from 3 to 4 only adds: `CREATE TABLE IF NOT EXISTS` for the new tables and `ALTER TABLE ADD COLUMN` with defaults for the new columns. No existing row is rewritten or removed, existing memory becomes `general`, `approved`, `unverified`, version 1, and an agent from an older database gets an `employees` row as Approved. The step can be run again if it stops halfway, and it runs on every start for the column check. Before it starts, a copy of the database as it was is written next to it (`echo.sqlite3.v3.bak`, once). A legacy agent's responsibilities are cut to the 12 lines of 200 characters the old rule allowed before they go into its harness, so no existing content can stop start-up. Version 2 databases upgrade to 3 and then 4. A database newer than the program, or older than 2, stops with a plain message. The test builds a version 3 database, removes the new objects, and checks that every old row survives.

## API additions (all under `/api`, cookie-authenticated unless stated)

| Area | Endpoints |
| --- | --- |
| Employees | `GET/POST /employees`, `GET/PATCH /employees/{id}`, `POST /employees/{id}/lifecycle`, `/qualification`, `/controls`, `GET /employees/{id}/history`, `/channels`, `GET/PUT /employees/{id}/harness`, `POST /controls/emergency-stop` |
| Work | `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/cancel`, `/reconcile`, `GET /scheduler/preview`, `POST /delegations`, `GET /admin/delegations` |
| Registry | `GET/POST /registry/models`, `PATCH /registry/models/{id}`, `POST .../integrity`, `.../state`, `POST /registry/import-reported`, `POST /registry/storage`, `GET/POST /registry/resources`, `POST /registry/resources/{id}/approve`, `/revoke`, `GET /registry/providers`, `POST /devices/invites` |
| Device bridge (device credential) | `POST /device/v1/pair`, `/credentials`, `/heartbeat`, `/capabilities`, `/work/claim`, `/work/{id}/heartbeat`, `/progress`, `/complete`, `/fail`, `/cancelled` |
| Products | `GET/POST /products`, `PATCH /products/{id}`, `GET /products/{id}/overview`, `/development`, `/support`, `/releases`, `/settings`, members, routes, releases, status, audits, templates, ack mode, `POST /releases/{id}/request-approval`, `/distributed`, `POST /tickets/{id}/product`, `/assign`, `/priority` |
| Knowledge and plans | `GET /knowledge/search`, `/knowledge/proposed`, `POST /knowledge`, `/knowledge/{id}/review`, `/verify`, `/correct`, `GET /knowledge/{id}/history`, `GET/POST /objectives`, `/projects`, `/milestones`, task evidence and dependencies |
| Notifications | `GET /notifications`, `POST /notifications/read`, `GET/PUT /notifications/prefs` |
| Administration | `GET /admin/overview`, `/admin/health`, `GET/POST /admin/backups`, `POST /admin/backups/check`, `GET /version` (also readable signed out, so the installable page cannot loop) |

Changed: `POST /api/support/tickets/{id}/stage` accepts `release_id` and the longer lifecycle; `POST /api/channels/{id}/messages` returns `routing`; `GET /api/home` includes the unread notification count; `GET /api/people` includes each person's `lifecycle` and the vocabulary has new lists. Errors from queues, devices, providers and the scheduler return `{"detail", "stage", "code"}`. API compatibility level 1: every change is additive except that stage `released` now needs `release_id`, which is a stricter rule on an existing endpoint.

Events: `job_events` (queued, claimed, checkpoint, step, tool, evidence, blocker, chunk, retry_scheduled, requeued, uncertain, succeeded, failed, cancelled, dead) carry the job's correlation id; the assistant event stream (`/api/ext/v1/events`) is unchanged.

## Versioning

One entry per release at the top of `docs/changelog.json`. `GET /api/version` returns the application version, a build (`<version>+<date>`), the database schema version, the API compatibility level and the harness schema version together; the service worker is registered with the build so a new build gets a new cache; harness versions record the schema version they were written with. Echo's own history is the Update Log; each product's release history is in its own tab.

## Added in 4.1.0

**Database version 5** (additive; every older row is kept, see [backup-recovery.md](../runbooks/backup-recovery.md)). New tables: `pricing`, `budgets`, `budget_reservations`, `attachments`, `repo_sources`, `repo_imports`, `sandbox_runs`, `media_grants`, `push_subscriptions`, `routing_context` (replaces the single-conversation `routing_state` for new databases; an upgraded database keeps the old, unused table). New columns: `tickets.review_reason`, `resources.work_kinds`, `device_credentials.suspended_at`, `users.suspended_at`, `approvals.permission_version/revoked_at/revoked_by`, `call_participants.moderated`, `ticket_messages.drafted_by`. `acknowledgments` was rebuilt to add the states `attempted` and `uncertain`. The first start of an upgrade keeps a read-only, never-replaced copy as `echo.sqlite3.v4.bak`.

**Authentication and the private network.** Sessions are server-side, hashed, listable and revocable; passwords are salted PBKDF2. New: accounts can be **suspended** (every session ends, sign-in refused, open WebSockets close within a second, media credentials and push subscriptions revoked; not yourself, not the last administrator). The cookie is `HttpOnly`, `SameSite=Strict`, `Secure` over https or behind Tailscale Serve (`ECHO_HTTPS`, or `X-Forwarded-Proto` from this computer only). **State-changing requests with a foreign `Origin`, or `Sec-Fetch-Site: cross-site`, are refused** (403); WebSockets require an allowed `Origin` (`ECHO_ALLOWED_ORIGINS`). Device credentials and AiNanBan tokens are separate bearer tokens that reach only their own routes. HTTPS comes from Tailscale Serve ([tailscale-https.md](../runbooks/tailscale-https.md)); Funnel is never used. Roles and product permissions are unchanged and are enforced on records, search, notifications, attachments and exports.

**Browser app.** The page sends `X-Echo-Client: <api level>`; a different level is answered 426 and the page clears what it saved (Echo's cached files, remembered UI state except the appearance choice) and reloads. Sign-out does the same. The service worker keeps only the page's static files, never `/api/` and never a WebSocket.

**Untrusted content** is unchanged and extended: support email bodies, subjects, attachment names and contents, repository documents, imported documents and anything an employee reads from outside are data. Attachments are limited, type-checked by content, stored under random names outside served folders, quarantined, scanned by a hook, and downloaded only as files ([products-and-support.md](products-and-support.md)). Repository documents are parsed as text and never executed.

**Secrets.** Provider, mailbox, GitHub, LiveKit, TURN and VAPID credentials come from the environment (`.env`), never from the database, a log, an audit line or an error message. The sandbox passes a secret to a command only for that one run and does not record it.

**What is not done.** Mailbox and store credentials are still not encrypted at rest; there is no two-factor sign-in; password recovery is by the launcher on the computer that runs Echo.
