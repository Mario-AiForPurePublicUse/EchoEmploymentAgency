# Products, monitoring, support and release governance

Version 4.1.0. Code: `services/product_service.py`, `ack_service.py`, `ticket_service.py`, `project_service.py`, `notification_service.py`, `connectors/mail.py`; screens `frontend/js/product.js`, `support.js`. Tests: `tests/integration/test_operations.py` (`Products`, `Acknowledgments`, `Governance`, `Monitoring`, `Access`, `Knowledge`, `Notifications`, `Http`), `test_ainanban.py`.

Nothing was connected: no mailbox, GitHub, App Store Connect, Google Play, crash service or analytics account. No email was sent. Support tests use a fake mailbox that records what would have been sent.

## Product registry

One framework for every commercial application. A product has a permanent id, name, icon, description, platform, status, owner, repository link (stored, never fetched), support address, assigned employees, and settings. Tasks, tickets and knowledge are the same tables as everywhere else with a `product_id`; a product workspace is a filtered view, not a second system.

**AiNanBan** is the first product (`ensure_ainanban`, created on first start and on upgrade): iOS, In Development, owner Krish, description "A personal AI secretary for iPhone. It works on its own and does not need Echo.", support address `support@aiforpurepublicuse.ai` routed to it, and the owner's feature-request acknowledgment template. Its version, build, test results, readiness and release dates start empty and show "Not recorded" until a person records them.

Add Product (Administration, Products) creates a product with its own tab in the menu (`#product/<id>`), built from the same five tabs: Overview, Development, Support, Releases, Settings.

### Who may open a product

Administrators, the product's owner, and people assigned to it (`can_access`). Nobody else, human or AI. It is checked on every product endpoint, when a task is given an owner, when a ticket is assigned, when knowledge is searched, and when work is delegated.

### The three versions

Never confused: the **development version** (a status record), the **latest verified build** (a status record that a person marked verified; a simulated or unverified record does not count), and the **distributed version** (a release recorded as distributed with approval and evidence). Repository activity is never shown as a release.

## Status records and monitoring

Every status fact has a kind, value, source (reported by a person, imported from a document, retrieved automatically, verified), origin, last-checked time, verification, version, owner and connection (not connected, simulated, connected, error). A fact older than 7 days is shown as stale. A kind nobody recorded is absent. Echo stores no download counts, subscriptions, crash statistics, analytics or health it was not given.

`integrations()` lists ten sources (GitHub, changelog, CI, readiness audits, release records, App Store Connect, Google Play, crash reporting, analytics, service health). All are Not connected; `simulate_sync` writes two clearly labelled Simulated records so the screens can be exercised, and they never count as verified. Live read-only adapters would implement the same record shape using credentials the owner approves separately; customers' own data is never sent to Echo for monitoring.

### Audit findings

Findings can be entered by a person or imported from a pasted document. An imported finding is Unreviewed and counts for nothing until the owner attaches it to the product. A finding is resolved only with written evidence of what changed and how it was checked.

## Support

One ticket system. A ticket has a reference (`SUP-0001`), product, category, requester, description, app version, priority, status, assignee, source message id, message history, approvals and timestamps. Attachments are not handled: the mailbox connector reads the text part only.

- **Routing** uses facts Echo set up: the mailbox Echo read the message from (the connector stamps it after checking the credentials belong to the support mailbox) mapped by `product_routes`, or the assistant that sent it. Never what the message says about itself, and not the To header, which the sender writes. Several products on one mailbox cannot be told apart by trusted data, so each product needs its own mailbox connector; today there is one. A request that cannot be placed has no product and waits in the Unplaced queue for a person (`POST /api/tickets/{id}/product`).
- **Duplicates.** A message id is never stored twice, so a repeated email, webhook or API retry makes one ticket and, at most, one acknowledgment.
- **Untrusted text.** Customer text is stored and shown, never obeyed. A reply is sent only after a person approves that exact text.
- **Replies in progress** and threads work as before (see [support-mailbox.md](../integrations/support-mailbox.md)).

### Acknowledgments

A fixed thank-you with the ticket's reference, per product and category (`ack_templates`), without a model. AiNanBan starts with the owner's feature-request text. A category with no template gets nothing. A template that promises a feature will be built is refused.

Mode per product: Off (prepared, not sent; the default), Simulated (recorded as sent, nothing leaves Echo, labelled), Live (sent from the mailbox). Live needs the owner's approval of an "enable automatic acknowledgments" request, used once and bound to the product, then a person turns it on. One acknowledgment per ticket ever (a database constraint), never to a sender whose address the provider did not verify (a passing DKIM, SPF or DMARC result in `Authentication-Results`), never to an automated sender (`noreply`, `mailer-daemon`, `Auto-Submitted`, `Precedence: bulk`, "Automatic reply" subjects) or to one of our own addresses, and at most three a day to one address. States: prepared, queued, sent, failed, delivered. Delivered is reserved for providers that report delivery; Gmail's send does not, so it is never set. A failure keeps its stage, the provider's answer and the HTTP status, and a failure that may already have gone out is not retried by itself. A send that was interrupted is marked failed with a note that it may have gone out.

## Feature requests and releases

Lifecycle: Submitted, Under Review, Under Analysis, Awaiting Human Approval, Approved or Rejected, Development, Testing, Awaiting Release Approval, Released; plus Blocked, Duplicate, Deferred and Cancelled from any open stage (closing a feature declines any approval it was waiting on, so it cannot move again). Skipping Under Review is allowed.

- Moving into Development needs a person's approval of that feature, used once. Approving or rejecting is a decision on the approval, not a move.
- Moving to Released needs a separate release approval and a release of the same product that was recorded as Distributed with evidence.
- A release (`product_releases`) is recorded as not distributed. Requesting its approval needs passing test results and creates an approval bound to that exact product, version and build. Recording it as Distributed needs that approval (decided by a person, used once, for those exact values) and written evidence. An approval for 1.0.0 cannot release 1.1.0. A declined approval can be asked for again. The Distributed button appears only once the approval is approved.
- Echo never runs git, commits, pushes or deploys, and an approved feature triggers none of it. Traceability: ticket, approval ids, release id and activity log link request to release.
- Feature analysis (customer need, duplicates, feasibility, privacy and security, proposal) is written by a person for now. Duplicate suggestions are word-overlap, not understanding.

## Agent-based support (not active)

When employees are activated the project manager would review and assign tickets, and specialists would investigate and draft replies, all through the same tickets, assignment (`assign` requires product access and a present employee), delegation and approval records, so the manual workflow is already the workflow. Until then nothing simulated is shown as customer service: there are no simulated replies.

## Projects, objectives and evidence

`objectives`, `projects`, `milestones`, `task_dependencies`, `task_evidence`; tasks gain `product_id`, `project_id`, `milestone_id`, `objective_id`, `due_at`, `acceptance`. A task cannot start while a dependency is open (no cycles). A task with acceptance criteria needs at least one piece of evidence before review. Evidence is verified by a person other than whoever added it. A milestone cannot be marked done while tasks in it are open. `GET /api/objectives` returns objectives with projects, milestones and task progress, so cross-product work reads as one picture while each product's access rules still apply to its tasks.

## Notifications

In-app only. Kinds: messages, meetings, task assignment, completed and blocked work, approvals, tickets, bugs, feature requests, product status, infrastructure, deadlines. Each event is delivered once per person (dedupe key); a busy conversation folds into one unread notification. Per person, and per product: muted kinds, lowest urgency, quiet hours (UTC; routine notifications are held and not counted, urgent ones come through). The bell is in the menu; settings are under Settings and each product's Settings. Web push and native notifications would read the same rows; none exists.

## Product independence

AiNanBan works without Echo. Customers need no Echo account, Tailscale membership, employee credential or access to the company network. The existing AiNanBan link ([ainanban-api-v1.md](../integrations/ainanban-api-v1.md)) carries support and feedback only, behind its own token API. Any future customer-facing support API must be separately secured and must not expose Echo. Private customer memory, calls, calendars, messages, credentials and documents are never sent to Echo.

## Added in 4.1.0

**A ticket reference is not a credential.** A `[SUP-n]` tag, a thread id and a quoted reference are things a sender writes. A message joins an existing ticket only if all of these hold: it references a message stored on that ticket, it comes from that ticket's customer, the provider did not flag the sender unauthenticated, and it arrived at the ticket's own product mailbox. Otherwise it becomes a new ticket in the **review queue** with the reason, the claimed ticket is untouched, no acknowledgment is prepared and the sender is told nothing (no confirmation that a number exists). A person decides: keep it as its own ticket, or add it to the one it claimed. The live mailbox stays disabled until the owner approves it.

**Outbound mail** is a persistent queue: an acknowledgment is `prepared`, `queued`, `attempted` (a send was claimed and started), `sent` (the provider accepted it; **not** a promise of delivery), `failed` (a refusal before sending, retryable) or `uncertain` (it may or may not have gone out; never retried by itself, a person reconciles). One acknowledgment per ticket, none to an automated sender, none that promises a feature, a fix or a date; live sending needs the owner's approval.

**Attachments**: [see the module notes](../../backend/app/services/attachment_service.py): limits, type from content, name cleaning, random storage outside served folders, quarantine, a scanner hook (the built-in check is not an antivirus engine), download only as a file with safe headers by someone who works support and may see the product, retention of 90 days, deletion, archive inspection without unpacking.

**Support by employees later**: an AI employee may draft a reply only if it is Active, has `draft_reply` on its own list, and may open the ticket's product; the draft names its author, is not a reply until a person approves it, and an employee cannot approve. Nothing else writes an outgoing message. A rule-following fixture worker stands in for testing; no employee words are made up.

**Repository reading** (`repo_service`, `connectors/github.py`, `importers/docs.py`): a read-only GitHub reader (only GET; the five documents; the CI result) used only when a person presses Refresh; documents are parsed as text, compared with the accepted reading, held for review with material changes marked, and accepted by a person (an audit whose identifiers were not kept needs an explicit acknowledgment and a reason). Every imported fact says it was imported, from which document and commit. Unavailable, stale, reported and verified are kept apart; a commit, a tag or a release entry is never a distribution, only a release a person recorded with evidence is. Not fetched from real GitHub in this release.

**Product workspace** is the existing Overview and Development views over these records: development version, latest verified build, latest distributed version, repository status and freshness, CI and test results, readiness, milestones, recent activity, pending approvals, blockers, support workload and integration health.

**Independence**: the product and its customers never depend on Echo. Customer-facing text names no internal platform; Echo reads a product's repository and mailbox, never the reverse, and nothing in a product's repository is required to know Echo exists.
