# Decisions

Dated records of what was decided and why. Newest first.

## 2026-11-30 · v4.2.0: a permanent face for every AI employee, drawn by the viewer's browser

**Decision.** Give each AI employee one automatically generated, permanent face and draw it in the viewer's browser with the open-source Open Bot Avatar renderer (MIT, bundled unmodified, pinned by file hash). Store the full definition and portrait once, never regenerate it, and make any new face a person's approved decision. Do not build an avatar service, a GPU path, a model for facial animation or a new scheduler.

**Why these shapes.**
- *Client-side rendering.* A face costs the viewer's own processor (measured: 0.1 to 0.9 ms per frame). Doing it on the server would make every face a job for the scheduler and a stream to deliver, to draw a few shapes.
- *Python generator, no Node at runtime.* Generation, checking and the portrait are portable Python that tests identically on a Mac and Windows; the renderer is plain static files. Node is for tests only, so Echo gains no permanent process or install.
- *Store the face, not the seed.* A later generator or renderer then cannot change a face that exists. The seed and nonce are kept so a damaged record can be proved equal and rebuilt, and a rebuild is accepted only if it reproduces the stored fingerprint.
- *Proposed, then approved, for employees that already exist.* Claude Krish already has an identity people know; his picture stays until the owner approves the face.
- *A replacement is an approval bound to the employee and the face's revision.* It reuses Echo's approval machinery (one use, the requester, expiry, revocation) instead of a second mechanism.
- *Conversation wins the face; everything else is one small mark.* The renderer's own `thinking` and `blocked` replace the body with a symbol, so Echo does not use them. Poses are written against the renderer's experimental custom-state API in one file, with tests.
- *The old face stays under the new until the new has painted.* Found by looking at it: a canvas exists before it has drawn anything, and glass and fluffy take seconds.
- *No faces from other places.* Portraits are drawn by Echo from the stored definition; nothing a client uploads becomes a face.

Cost of this: three tables, a package, a 400 KB bundled renderer (about 112 KB gzipped for the flat path), a module with its own versions, and a generator whose output must never change without a new revision (a golden test guards it). The alternative of drawing a picture per employee by hand does not scale and was ruled out by the brief.

## 2026-11-29 · v4.1.0: prove the safety around activation, still activate nobody

**Decision.** Build and test the controls that must exist before an AI employee can safely do anything: activation enforced at every entry point and an emergency stop with exact semantics; a reference worker as a real process; a sandbox that is a boundary or is off; atomic spending holds with approved prices; real audio between people with media credentials and floor control; the support-ticket reference fix; attachments; read-only product repository reading; upgrade and rollback proof; bounded restarts. Everything that needs a credential, hardware, a paid service or the owner's approval is built as far as it can be proved without them and left off.

**Why these shapes.**
- *One rule for "may this employee work".* Eight places each had their own check; one function now answers it, and a test turns activation off and tries every place.
- *Hold queued work on a stop, do not destroy it.* A stop is a pause the owner can reason about; destroying jobs on the way in made resuming a guess. Resuming asks what to do with them.
- *An unknown outcome counts in full.* A paid call or an external action whose result is not known is counted as spent, or left Uncertain, until a person says otherwise: it is cheaper to correct a hold than to find an unseen charge.
- *A sandbox is a boundary or it is off.* A working directory or a word filter is not one. The boundary is proved on the computer by a probe, and where none exists (everything but macOS) running commands is disabled instead of pretended.
- *Browser-to-browser audio first, LiveKit later.* It needs nothing deployed and was shown to work between two clients. Echo only relays set-up messages. A media server is a decision for when measured need appears, and it needs the owner's approval.
- *The signalling socket re-checks every second.* Revocation that relies on the client closing itself is not revocation.
- *Reading a repository is a request, not a feature that runs.* A person presses Refresh; documents wait for review; what they say is reported, never verified, and never a distribution.
- *A ticket number is a claim.* Only a stored message reference from the same customer to the same mailbox continues a ticket; anything else is kept apart for a person.
- *`websockets` is a new dependency.* It is the cost of the signalling socket: uvicorn serves WebSockets only with one (found when a real server refused every upgrade the test client had accepted).

Cost of this: about ten more tables, a package (`app/sandbox`) that runs programs, a WebSocket endpoint and a longer launcher. The alternative was to leave each of these as prose, which is what the previous audit's open findings were.

## 2026-11-29 · v4.0.0: build the workforce infrastructure, activate nobody

**Decision.** Add what a workforce needs to be connected safely later, and keep every real connection off: employee lifecycle and harnesses, a model registry, a computing resource registry with device pairing, durable jobs and delegation, a scheduler, provider adapters with only a deterministic test provider, a product framework with AiNanBan first, support routing and acknowledgments, notifications, administration, checked backups and an installable app. No employee was created or activated, no model called, nothing sent, no account connected, no device paired, the NAS not read.

**Why these shapes.**
- *One database, no broker.* Jobs, leases and queues are SQLite tables claimed in one write transaction. The load is a handful of employees; a broker or a second database would add a failure mode and an install step with no measured need.
- *Lifecycle and availability are separate.* An owner's decision (Approved) and whether someone can answer now (Offline) change for different reasons. Existing agents migrate as Approved, because nothing runs them.
- *Activation is a flag that is off.* The brief asks for the activation path to exist but not to be used. A switch that tests turn on keeps the path honest without a second code path.
- *Permissions in code.* Tools are default-deny and read from the database; prompts cannot widen them. Approvals bind to the exact target and parameters so one approval cannot be reused for something else.
- *The router replaces name-anywhere waking.* A mention is not an address. Three expectations of the old coordinator tests changed deliberately.
- *Products are filtered views.* One task, ticket and knowledge table with a product id. Separate tables per product would have made cross-product planning impossible and duplicated every fix.
- *Facts carry their source.* A status without a source, a time and a verification would be a number nobody can trust, so Echo shows "Not recorded" instead.
- *One new nav entry, Administration.* Fifteen more sections in Settings would have buried the account settings. Everything else extends an existing screen.
- *One shared form dialog (`forms.js`).* Eleven screens ask for a few facts; one helper keeps them identical and short.
- *Unslop reviewed, not installed.* It redesigns by default, can generate images and runs browser tooling, which conflicts with a fixed identity; it needs the owner's approval and a constraining brief ([ui-and-unslop.md](design/ui-and-unslop.md)).

Cost of this: about thirty new tables and a larger Python surface to maintain. The alternative was a smaller change that left every one of these as prose.

## 2026-11-28 · v3.1.0: two files to double-click, one launcher behind them

**Decision.** `Echo.command` (Mac) and `Echo.bat` (Windows) sit in the repository root. Each finds a Python 3.11 or newer and calls `scripts/echo.py`, which does everything else. The six `.sh` and `.cmd` wrappers in `scripts/` are removed. With no command, the launcher sets up what is missing, asks for the first password, starts Echo and opens the browser. `start` without `--open` stays for startup tasks. A GitHub Actions workflow runs the tests on Windows and macOS.

**Why.** A single file name cannot be double-clicked on both systems: Windows runs `.bat` and a Mac runs `.command`. Two thin files and one program keeps the logic in one place and the system differences to a line each. The workflow is the only way to run the tests on Windows without a Windows PC.

## 2026-11-27 · v3.0.0: AiNanban is linked for customer support and feedback only

**Decision.** AiNanban appears under Organization as an *external agent*. Its link to Echo covers customer support and feedback: registration, support tickets, feature requests, replies and status updates back to the app, a connection check, and a read-only feed of the audit for its own tickets. It does not delegate tasks, relay approvals, share a chat thread or upload activity. Echo's voice and meeting features are independent of AiNanban.

**Why.** The later instruction limited the link to support and feedback, and AiNanban keeps its user's knowledge, contacts and calendar itself. A smaller contract is easier to secure and to extend.

## 2026-11-27 · The assistant API has its own sign-in, on top of Tailscale

**Decision.** `/api/ext/v1` authenticates with bearer tokens, never the browser cookie. An administrator makes a one-time link code (15 minutes, used once). Registration returns an access token (60 minutes) and a refresh token (30 days). Tokens are random, stored only as SHA-256 hashes, carry scopes, and are revoked at once by the administrator. A refresh token works once; presenting a used one revokes everything from that registration. Another assistant's ticket is reported as not found. Server address and credentials are configuration.

**Why.** Reaching the server over Tailscale says nothing about who is calling. The same contract can later sit behind a gateway for customers who are not on the tailnet.

## 2026-11-27 · One ticket system for email and the API, with human gates

**Decision.** Every message is stored under its own ID (the email Message-ID or `api:<assistant>:<request_id>`) and an ID is never stored twice. Replies join their ticket by the `[SUP-0001]` tag, the Message-ID they answer, or the provider's thread. Text from outside is untrusted: shown, never obeyed. A reply is a draft until a person approves it, and that approval is recorded and used once. A feature request needs a person's approval before development and a second, separate one before release. Echo records these and runs no program, git or deployment.

**Why.** Customer messages can say anything. Sending outside Echo, starting work and releasing are the decisions that must stay with a person.

## 2026-11-27 · Every Echo agent is linked with one support mailbox, and only that one

**Decision.** `support@aiforpurepublicuse.ai` is the mailbox every Echo agent is linked with. The connector checks that its credentials belong to that address and refuses anything else. It is not connected until credentials exist, and the screen says so. A failure keeps its stage, HTTP status and the provider's words. Gmail is implemented and tested against a fake transport only.

**Why.** A personal account must never be read or written for support, and a connector that pretends to work hides the problem.

## 2026-11-27 · Voice meetings: browser speech first, a coordinator for turns, consent for words

**Decision.** Every call is a meeting. Speech recognition and voices come from the browser (no install, no cost). Audio is never recorded. A written transcript exists only while everyone present agrees, is read only by people who were there, and is removed after 30 days. A coordinator decides who may speak: one agent at a time, a person always interrupts, stale answers are dropped, agents are woken by name or by the coordinator, and agents cannot loop. Proposals from a meeting stay proposals until a person confirms them. The voice is a separate setting from the model.

**Why.** It gives a working call with Krish now and keeps every later choice open: LiveKit for several people, local recognition and voices, and a connected model plug into interfaces that already exist. See [architecture/voice.md](architecture/voice.md).

## 2026-11-27 · The database upgrades in place from 2.0.0

**Decision.** `init_db` carries a 2.0.0 database to schema 3 in one transaction, copying every row. Version 1 and anything newer are refused with an explanation.

**Why.** The 2.0.0 database holds a real password and real conversations.

## 2026-11-27 · Light, Dark or System

**Decision.** Light is the base look. Dark follows the system by default (System), or is chosen. The choice is saved per browser and applied before first paint. The call window follows it.

**Why.** Not everyone likes dark mode, and not everyone likes light.

## 2026-11-27 · v2.0.0: an organization of two, with sign-in, approvals, memory and logs

**Decision.** Krish is the only human, the administrator and the project owner. Claude Krish is the only AI agent and the project manager, and reports to Krish. The interface has five tabs: Home, The Board Room, Tasks, Organization and Settings. No further agents, departments, automated workflows or integrations are included.

**Why.** The project needs a small, working base that can grow. Everything beyond the two people is left to be added by data (a person with a `reports_to`), not by changing screens.

**Replaces.** "One manager and four role-based subagents", "No sign-in yet", and the Chat Room, group chats and Usage charts of v1.0.0. The four sample subagents were removed. Help moved into Settings, and choosing Claude Krish's model moved there too.

## 2026-11-27 · Account role and organizational rank are separate

**Decision.** `users.role` (only `admin` exists) decides what an account may do. `people.rank` (Owner, Manager, ...) only describes where someone sits in the chart. They live in different tables and neither is derived from the other.

**Why.** A rank can change on the chart without changing what the account can do, and the reverse.

## 2026-11-27 · Server-side sessions, one password per account, stored as a salted hash

**Decision.** Passwords are PBKDF2-SHA256 with 600,000 iterations and a salt. A sign-in creates a row in `sessions` holding the SHA-256 of a random token; the browser keeps the token in an HttpOnly, SameSite=Strict cookie (Secure on https). Ending a session deletes the row, so it stops working immediately. Five wrong tries in 60 seconds slow further tries. An account with no password cannot sign in.

**Why.** Sessions that live on the server can be listed and ended, which a signed cookie alone cannot do. Passwords are set with the launcher's set-password command so none is ever in a file or the repository.

## 2026-11-27 · Reach it over Tailscale only, and refuse to start without a password

**Decision.** The default listens on this computer only. `--host tailscale` binds to this computer's Tailscale address only, not the Wi-Fi or LAN address. Starting on any non-local address with no password set is refused with a message.

**Why.** The Wi-Fi or LAN address is reachable by every device on that network. The Tailscale address is reachable only by devices on the tailnet, and the password limits who can use it from there.

## 2026-11-27 · Sensitive actions need Krish's approval, once

**Decision.** `spend_money`, `send_external_message`, `share_private_information`, `delete_data`, `change_access` and `change_model` need an approval. An approval is decided once and can be consumed once, and only for the action it was approved for. There is no HTTP route to create an approval, so only code in the intelligence layer can ask.

**Why.** A decided or used approval cannot be replayed, and nothing on screen can pretend to be Claude Krish asking.

## 2026-11-27 · Logs the database will not change

**Decision.** `activity_log` and `decision_log` have triggers that abort any `UPDATE` or `DELETE`.

**Why.** The guarantee holds for every writer, including code added later, because it is in the database and not in one service.

## 2026-11-27 · Repeated requests run once

**Decision.** A request carrying an `Idempotency-Key` header runs once; sending it again returns the first answer. Reusing a key for a different request is refused. The front end creates a key per action.

**Why.** A double click or a retry on a slow connection must not create two tasks or send two messages.

## 2026-11-27 · The model is a placeholder behind one interface

**Decision.** Claude Krish's intelligence is a `ProjectManagerBackend` in `backend/app/intelligence/`. Only `NotConnected` exists. Messages are saved and wait.

**Why.** The screens, storage and sign-in can be built and tested now. A real model is connected later by implementing the two methods, with no change elsewhere.

## 2026-11-27 · A new schema version refuses an old database

**Decision.** Schema 2 is stored in `PRAGMA user_version`. `init_db` stops with a plain message when it finds the v1.0.0 database. It does not migrate it.

**Why.** v1.0.0 held only sample content, so a migration would carry no real data.

## 2026-11-27 · One launcher for macOS and Windows

**Decision.** `scripts/echo.py` does setup, start, set-password and accounts. (Since 3.1.0 two files in the repository root, `Echo.command` and `Echo.bat`, call it; `.gitattributes` keeps `.sh` and `.command` as LF and `.cmd` and `.bat` as CRLF.)

**Why.** The interface is developed on a Mac and hosted on a Windows PC, so there is one set of logic to keep correct.

## 2026-11-27 · Versions: a full version means a major improvement

**Decision.** A major version is for a major improvement. A feature or small improvement raises the minor number, and a fix raises the patch number. Every release gets an entry at the top of `docs/changelog.json`, which Settings shows. v1.1.0 was never released and is not in the log.

## 2026-11-27 · The interface stays apart from Krish's existing board

**Decision.** This project does not read from or post to Krish's existing team board, and does not reuse the names of the agents already running there.

**Why.** Anything posted here could appear on a board that is in daily use.

## 2026-11-27 · Stack: plain HTML and JavaScript, FastAPI, SQLite

**Decision.** The front end is plain HTML, CSS and JavaScript modules with no build step. The back end is FastAPI on SQLite. The empty Next.js placeholders in `frontend/` were removed.

**Why.** Nothing needs a build or a database server, so there is nothing to install besides Python.

## 2026-11-27 · Documentation folder renamed to `docs/`

**Decision.** The folder `Documentation ` (with a trailing space) is now `docs/`, the name the master README already uses.
