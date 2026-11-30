# Documentation

> **Status:** Preliminary / under design  |  **As of:** November 20, 2026  |  **Document type:** Living document — this file will change as we learn, test, and design the project.

This directory captures **what is observed**, **what is proposed**, **what is decided**, and **how to operate the system**. It must not turn brainstorming into unverified claims.

## Planned documents

- `ARCHITECTURE.md` — current system diagram and proposed future state, explicitly separated.
- `PROJECT_SCOPE.md` — MVP scope, exclusions, responsibilities and success criteria.
- `SYSTEM_INVENTORY.md` — devices, OS, GPUs, storage, services and owners; source evidence required.
- `DECISIONS.md` — dated architecture decision records, rationale, alternatives and approvers.
- `ROADMAP.md` — staged delivery targets and decision gates.
- `SETUP.md` — safe, reproducible workstation and service setup steps.
- `CHANGELOG.md` — significant approved changes.
- `architecture/` — agent responsibilities, communications, data flows and network design.
- `runbooks/` — backup/recovery, deployment and incident response procedures.

## Current documents (version 4.2.0)

- [../face-engine/README.md](../face-engine/README.md): the Face Engine (permanent faces for AI employees), with its specifications, and the [acceptance demonstration](audits/2026-11-30-face-engine-acceptance.md).

- [specs/](specs/): employees and the harness, routing and calls, execution and scheduling, models and devices, products and support, security and data.
- [runbooks/backup-recovery.md](runbooks/backup-recovery.md), [design/ui-and-unslop.md](design/ui-and-unslop.md), [architecture/voice.md](architecture/voice.md), [integrations/](integrations/).
- [specs/sandbox.md](specs/sandbox.md), [specs/spending.md](specs/spending.md), [specs/media-and-floor.md](specs/media-and-floor.md).
- [runbooks/](runbooks/): [backup and upgrade and rollback](runbooks/backup-recovery.md), [deployment](runbooks/deployment.md), [incidents](runbooks/incident-response.md), [HTTPS over Tailscale](runbooks/tailscale-https.md), [calls and media](runbooks/calls-and-media.md).
- [audits/](audits/): the cross-platform and app store audit, the workforce infrastructure audit, and the [operational readiness audit](audits/2026-11-29-operational-readiness-audit.md) with its gates and benchmarks.
- [DECISIONS.md](DECISIONS.md), [changelog.json](changelog.json) (the Update Log).

## Documentation standard

Include status, last verified date, author, affected components and evidence links where available. For architecture notes, label each statement as **Existing / Proposed / Unknown**. Make operational commands copyable and review changes through Git.

## Next action

Map the real proof-of-concept systems before finalizing the target stack. Decisions about Next.js, FastAPI, PostgreSQL and orchestration tools are provisional.
