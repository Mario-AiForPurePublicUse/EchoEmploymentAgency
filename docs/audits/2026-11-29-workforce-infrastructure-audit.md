# Workforce infrastructure audit and production-readiness update

Date: 2026-11-29. Previous version: 3.1.0 (uncommitted at the time). This version: 4.0.0. Follows [2026-11-28-cross-platform-and-app-store-readiness.md](2026-11-28-cross-platform-and-app-store-readiness.md), whose findings that this work does not touch are unchanged.

## Summary

Echo now has the operating infrastructure for a workforce: employee identity and lifecycle, harnesses, routing, durable work, a model and computer registry with device pairing, products with AiNanBan first, support routing and acknowledgments, notifications, administration, checked backups and an installable app. **None of it has run against a real model, a real device, a real mailbox, a real store account or a real voice call.** No AI employee was created or activated, no model was called, nothing was sent, no account was connected, the NAS and `/Volumes/agents/` were not touched, and nothing was committed.

## How it was checked

| Check | Result |
| --- | --- |
| Baseline before the work | 248 integration, 25 coordinator and 19 launcher tests passing |
| After the work | 389 integration and 94 unit tests passing, on macOS with Python 3.15. Windows: not run here; the GitHub Actions workflow runs both folders on Windows and macOS on the first push |
| Existing tests | All kept. Four expectations changed on purpose (see Conflicts) |
| Screens | Looked at on a scratch server in light and dark and at phone width, with synthetic data. Three defects found and fixed that way (below). No browser test runs in CI |
| Upgrade | A database built by the committed v3.0.0 code (agent added through onboarding, task, memory, group chat, email ticket, approval, call) was upgraded by the new code in a scratch folder: version 3 to 4, integrity check ok, no foreign key problems, every row and every old column identical, one extra activity line, tickets from before products existed placed in AiNanBan, agents Approved. Running the start-up twice changed nothing |
| Real database | `data/echo.sqlite3` (version 3, in use by the owner's server) was not opened by any command of this work except one read-only look at its version number (3: it has not been upgraded). It upgrades on the first start of 4.0.0 |
| Independent review | Two reviewers read the code without editing it: security and concurrency, and correctness, migration and front end. Their findings are in the last section |

## Conflicts between the brief and the existing code

| Existing | Brief | Settled by |
| --- | --- | --- |
| The coordinator woke an agent whenever its name appeared anywhere, and woke only the coordinator for "everyone" | A mention is not an address; a request to everyone is answered in turn | The new router decides. Three coordinator tests were changed on purpose |
| A group message told every agent in it | Only the addressed employee receives it | `routing_service.route_message`; one thinking test changed |
| `approvals.consume` checked the action only | Approvals bound to exact target, parameters, limits and expiry | `binding` and `expires_at` on approvals |
| Any person row could post, join and be invited | Draft employees cannot act | Lifecycle gates in chat, calls, jobs, scheduler and tools |
| A feature could be marked Released after the release approval alone | No release without verified distribution evidence | Released needs a distributed release of the same product with evidence; one test changed |
| Only Claude models could be chosen | Local models later | A local model is selectable only when the model registry approves it |

## Findings

Status is Resolved only where a test or a recorded check shows it.

| # | Finding | Status | Evidence |
| --- | --- | --- | --- |
| 1 | Name mentions woke agents who were not addressed | Resolved | `tests/unit/test_routing.py` |
| 2 | An agent not yet approved could send messages and join calls | Resolved | `Employees.test_a_draft_cannot_send...` |
| 3 | An approval could be reused for a different target; an AI could decide one through the service layer | Resolved | `Jobs.test_an_employee_cannot_approve...`, `test_an_approval_that_expired...` |
| 4 | A stale worker could finish work after its authority was withdrawn | Resolved | `Jobs`, `Channels` (lease, cancel, stop, suspension) |
| 5 | An external action whose outcome is unknown could be retried | Resolved | `Jobs.test_work_that_may_have_changed...` |
| 6 | No product or review queue for tickets; mail could be routed by its own claims | Resolved | `Products` |
| 7 | A duplicate email, webhook or retry could create two acknowledgments | Resolved | `Products.test_the_same_email_twice...`, database constraint |
| 8 | Feature released without proof | Resolved | `Governance` |
| 9 | No backup, restore check or health check | Resolved on a Mac | `Operations`. Not run on Windows |
| 10 | The database could sit in a synchronized or network folder unnoticed | Partly | A health warning exists; nothing prevents it |
| 11 | A quarantined model could be chosen or scheduled | Resolved | `Scheduling`, `ModelRegistry` |
| 12 | A device could pair twice with one code or keep access after revocation | Resolved with simulated devices | `Devices` |
| 13 | Untrusted text could be mistaken for instructions | Resolved at the permission layer | Tools come from the database; `Harness.test_words_in_untrusted_content...`. No real model was tried against an injection |
| 14 | Spending limits cannot be enforced (no prices are recorded) | Open | Stored only |
| 15 | No isolated working environment for coding or tool-running employees | Open | Not built |
| 16 | No real voice, group audio, speech recognition or synthesis | Open | Evaluated in [routing-and-calls.md](../specs/routing-and-calls.md); not measured |
| 17 | Tool calling and structured output of real providers are unverified | Open | Declared only |
| 18 | `Echo.bat` and the new Windows paths have not run on a Windows PC | Open | CI on first push |
| 19 | Mailbox and store credentials are not encrypted at rest (they live in the environment) | Open | Unchanged |
| 20 | Echo does not run as a service by itself | Open | Templates in `infrastructure/service/` |

Defects in this work, found and fixed before handoff:
- **Tests wrote scratch backups into `data/backups`.** The worker's backup step ran inside tests and used the real data folder. 137 scratch files were created there and removed; the test helpers now point `ECHO_BACKUP_DIR` at a temporary folder. The owner's database was not involved.
- **Backup files left `-wal` and `-shm` files beside them.** Backups are now switched to a plain journal before they are closed.
- **The Organization screen failed after the wizard saved a draft** (the people list was stale). Fixed by reloading people first.
- A loading bar left on screen on Administration, a chip clipped on a phone, and a ticket title squeezed to one word per line once product, owner and priority were added to the header.

## Not done, or not complete

Attachments on tickets; web push and native notifications (in-app only); QR rendering (the pairing link is given as text); a scheduler of owner-approved recurring work (the job tables support it); the read-only migration of historical agents (specified, not built); isolated environments for coding employees; spending enforcement; live read-only integrations (GitHub, App Store Connect, Google Play, crash and analytics services, health endpoints); saved before-and-after screenshots; a keyboard-only and screen reader walkthrough; installing Unslop (needs approval); a measured voice benchmark; the HTTPS install of the app (needs `tailscale serve`).

## External dependencies and what activation needs

Nothing below was done. Each needs the owner's approval.
1. A model and a provider account, supplied through the provider's own billing, and a real adapter that passes `ProviderContract` and the capability tests.
2. A worker that claims jobs, calls the adapter, and reports through `job_service`. The queue, leases and failure handling are ready; the worker is not.
3. A computer to run local models, a bridge app on it that speaks the device protocol, and the owner's approval of it.
4. Real qualification: run the six tests against the real model and record them. Then approve, then set `ECHO_ALLOW_ACTIVATION=1`, then activate one employee deliberately.
5. For the mailbox: the Gmail credentials, then `Echo.command` worker check, then the owner's approval of live acknowledgments.
6. For voice: a recognizer, a synthesizer and, for group audio, a LiveKit server with TURN and a certificate, tested with a second device.

## Independent review

Two reviewers read the finished code without editing it, and ran experiments on scratch databases: one for security and concurrency, one for correctness, migration and the front end. They reported 26 distinct defects, almost all confirmed by a reproduction. Every one below was fixed and has a regression test (`tests/integration/test_review_fixes.py`, `test_routing.py`, `test_coordinator.py`), except where stated.

| Area | What was wrong | Status |
| --- | --- | --- |
| Product isolation | A colleague without access to a product could read and change its tasks, add evidence, see its releases in the approvals, activity and decision feeds, and read its knowledge by id | Fixed: task access checks, feed filtering, knowledge history and listing filtered |
| Knowledge | Any account could write into an employee's private memory and publish approved company knowledge or correct verified knowledge | Fixed: own memory only; shared knowledge from anyone but the administrator is a proposal |
| Acknowledgments | `PATCH /products/{id}` could set live mode and skip the approval; turning acknowledgments off did not stop prepared ones; mail could be routed to another product by its To header; an acknowledgment could go to a forged From address | Fixed: settings are not writable there, off stops sending, routing uses the mailbox Echo read from, an unverified sender gets nothing |
| Devices | Any approved device could take any job (a local-only employee's job on a remote service, a voice job on a phone, tool work); two simultaneous credential collections could both succeed | Fixed: placement, privacy, phone and model rules at claim, inference jobs only, an atomic one-time claim |
| Job fencing | A stale worker could turn a cancelled job into a success when a stop landed between its check and its write; an emergency stop cancelled uncertain jobs, so they could never be reconciled; jobs with outside effects delegated through the manager were retried blindly | Fixed |
| Delegation | A child under a budgeted request needed no budget; omitting the parent started a fresh chain that skipped loop, depth and fan-out limits; delegated tools were never checked at use; the same idempotency key made two approvals | Fixed; delegated knowledge scope is now enforced too |
| Audit | A refused tool left no record because the refusal rolled the record back | Fixed |
| Authority | An employee could change its own delegation, knowledge scopes or qualification through the service layer (only the route's capability stopped it); the untrusted-content fence ignored case and a quote in the source | Fixed |
| Routing | A second name after the one addressed woke both; statements such as "Team lunch is at noon" or "Ola shipped it yesterday" woke people; spoken and typed lines in a call were routed differently (aliases, titles, humans, ambiguity), and an ambiguous name produced silence | Fixed. Gratitude ("Thanks Claude for that") is now a statement. One old coordinator test changed on purpose |
| Speaking floor | Nothing called the lease, disconnect, revoke or permission code | Fixed for lease, disconnect, reconnect and revoke (also on suspension and by an administrator's endpoint). `grant_speak` still has no endpoint or screen |
| Migration | A legacy agent with long non-Latin responsibilities could stop start-up; no copy of the old database was kept; upgraded tickets sat unplaced | Fixed: lengths are safe, a `.v3.bak` copy is written first, old tickets are placed in AiNanBan |
| Installable app | A signed-out page on HTTPS or localhost looped on a 401 from the version call | Fixed: the version is public |
| Releases | A declined release approval was a dead end | Fixed |
| Notifications | A task and a ticket assigned to the same person collided; approving a reply left an "approval needed" notice | Fixed |
| Front end | Shell listeners were added again on every redraw | Fixed |
| Backups | A failed backup was a bare 500 | Fixed: it returns its stage and cause |

Not fixed, and why:
- A `[SUP-n]` tag in an email subject reopens any email ticket. It predates this work and was reported by the review; it is a known limitation until the thread match also compares the sender.
- Several products cannot share one mailbox: with the To header rightly distrusted, no trusted fact says which product a message is for. A product with its own address needs its own mailbox connector.
- Acknowledgment sender verification relies on the mail provider's `Authentication-Results` header. A live message without a passing result gets no acknowledgment; only test messages that lack the field are treated as verified.
- Tests changed to match the fixes: devices now claim only `inference` jobs and need the resource on the employee's list; email test messages name the mailbox they were read from.

## Update in 4.1.0 (the rows above are unchanged)

The [4.1.0 operational readiness audit](2026-11-29-operational-readiness-audit.md) moves these findings: **14** (spending limits): resolved for synthetic work, no real provider; **15** (isolated working environment): resolved on macOS, off elsewhere; **16** (real voice): audio between browsers verified once with synthetic tones on one Mac, recognition, synthesis, LiveKit and devices still open; **18** (Windows): still unverified until CI; **20** (service): bounded templates, not installed. Findings 17 and 19 are unchanged.

