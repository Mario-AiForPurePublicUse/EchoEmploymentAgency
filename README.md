# Echo Employment Agency

> **Status:** Preliminary / under design  \|  **As of:** November 20, 2026  \|  **Document type:** Living document \- this file will change as we learn, test, and design the project.

Echo Employment Agency is a proposed AI-assisted software development and operations environment being developed with **AI for Pure Public Use**. The intention is to turn an existing multi-agent proof of concept into a reliable, measurable and maintainable workflow for completing real tasks.

**This repository is a working design space, not a statement that all its proposed components are implemented.** Technologies, roles, directory names and responsibilities may change after technical discovery and discussion with Krish.

## What is known as of November 20

- Krish has an existing proof-of-concept frontend where Claude-powered agents communicate with an agent called Echo and produce updates and reports.  
- Example agent messages are currently being exchanged through shared Google Drive files. The actual execution, code storage, integration and deployment mechanisms still need to be mapped and verified.  
- Several Windows systems, a MacBook and a ZimaCube are registered on the business Tailscale tailnet; their precise specifications and service roles are being inventoried.  
- A ZimaCube/NAS has accessible shared areas identified as `/agents`, `/models`, `/ops` and `/shared`.  
- The current project structure is a proposed place to organize work. Empty file placeholders do **not** mean services, models, tests, or controls are operational.

## Immediate MVP objective

**Prove that one supervised agent can receive a clear task, execute within a restricted development environment, produce a verifiable deliverable, and complete a documented review-and-approval cycle.** Only then consider scaling to two, three, or more agents. Additional agent capacity depends on hardware, task complexity and human oversight.

## Principles

1. Preserve and learn from the existing prototype before proposing replacement architecture.  
2. Make source code and agent instructions version-controlled; use reviewable changes, not untracked edits.  
3. Define each agent's role, tools, permitted actions, communication triggers and acceptance criteria.  
4. Separate development/testing from production; a `sandbox/` directory alone is **not** security isolation.  
5. Do not store passwords, access tokens, private keys or sensitive audit evidence in Git.  
6. Prefer reuse of existing infrastructure and free/open-source tools where practical; validate costs before committing.  
7. Require observable outcomes and human authorization for consequential changes.

## Repository map

| Directory | Intended responsibility |
| :---- | :---- |
| `agents/` | Agent contracts, roles, tool permissions, configuration |
| `orchestrator/` | Proposed task routing, state changes and coordination |
| `models/` | Model inventory, test comparisons and selection criteria |
| `backend/` | Candidate application API and service layer |
| `frontend/` | Candidate dashboard and operational interface |
| `infrastructure/` | Networks, compute, NAS, deployment and recovery |
| `projects/` | Project planning, task requirements and release gates |
| `tests/` | Verification plans and test automation |
| `sandbox/` | Proposed isolated experiment environment |
| `audit/` | Human-maintained IT governance and control testing |
| `docs/` | Architecture, decisions, runbooks and inventory |

## Proposed task flow (to validate)

`Approved requirement → Agent assignment → Sandbox implementation → Automated checks → Independent review → Human approval → Controlled deployment → Documentation and closure`

## Version control and safety

A private Git repository is planned, **not yet confirmed established**. Before the first commit, write and review `.gitignore`; confirm that generated files, secrets, personal data and private evidence are excluded. Do not connect agents to production systems by default.

## Near-term discovery questions

- Where is Krish's current frontend/backend code actually stored? Are Git history and backups already available?  
- What processes run on each machine, and how do agents discover and communicate with one another?  
- Which model and coding harness does each agent use? What tools and credentials are granted?  
- What does a genuinely completed task look like, including independent tests and approval?  
- Which part of the existing dashboard and workflow should be retained for the MVP?

## Document status

Owner, architecture, frameworks, deployment approach and business scope remain under review. Update this README when decisions are recorded in `docs/DECISIONS.md`; distinguish observed facts from proposals and open questions.
