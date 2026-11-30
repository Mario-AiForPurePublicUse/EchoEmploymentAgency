# Workforce and product operations infrastructure (Echo 4.0.0)

Plan for the one assignment that adds employee, model, device, execution, routing, product, support and notification infrastructure to Echo.
No AI employee is created or activated, no model is called, no live account is connected, nothing is committed.

## Baseline (before any change)
- 248 integration tests, 25 coordinator tests, 19 launcher tests, all passing with `.venv/bin/python -m unittest discover -s tests/<folder>`.
- Database version 3. Existing: people, channels, tasks, approvals, memory, tickets with feature stages and approval gates, meetings and the coordinator, AiNanban link, mailbox connector.
- Conflicts with the brief, and how each is settled:
  - The coordinator wakes an agent when its name appears anywhere in a sentence. The brief says a mention is not an address. The new router decides, and the coordinator asks it.
  - Tickets have no product, no assignee, no `under_review` stage. Added.
  - A feature could be marked released without evidence. It now needs a distributed release record.
  - `approvals.consume` checks the action only. It now also checks the exact target, parameters, limits and expiry.
  - Any person row could post. Draft, suspended and retired agents cannot.

## Steps
- [x] 1 Inspect the repo and run the baseline
- [x] 2 Schema version 4, migration 3 to 4, policy vocabulary, failure errors with stage and code
- [x] 3 Employees, lifecycle, configuration history, harness versions, instruction hierarchy, default-deny tools
- [x] 4 Model registry, storage mappings, computing resources, device pairing and the device bridge
- [x] 5 Durable jobs: claim, lease, heartbeat, checkpoint, retry, cancel, reconcile, emergency stop, three channels
- [x] 6 Delegation limits, scheduler with workload classes, provider adapters and contract tests
- [x] 7 Routing (addressee rules, permissions), coordinator floor leases, voice provider interfaces
- [x] 8 Knowledge and project structure: provenance, review, versions, objectives, projects, milestones, evidence
- [x] 9 Products, AiNanBan, status records, audits, releases, ticket routing, acknowledgments, release governance
- [x] 10 Notifications, backup and restore, health, always-on service files, version endpoint
- [x] 11 API routes
- [x] 12 Front end: product workspace, administration, employee wizard, notifications, PWA, keyboard
- [x] 13 Unslop review, documentation, audit update, changelog, full test run, independent review, handoff
