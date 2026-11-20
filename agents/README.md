# AI Agents

> **Status:** Preliminary / under design  |  **As of:** November 20, 2026  |  **Document type:** Living document — this file will change as we learn, test, and design the project.

Agent configuration, responsibilities and shared operating contracts belong here. This is **not** evidence that the listed agent roles are already deployed.

## Working design

Start with **one reliable, supervised agent**. Give it a specific work domain, clear acceptance criteria, minimum-necessary tools and an isolated workspace. Scale only after observed reliability and review capacity justify it.

Potential roles under consideration: `manager`, `developer`, `qa`, `implementer`, `documenter`. These are logical responsibilities, not necessarily five separate running models or computers. The existing Echo and Arya/Codex identities need to be mapped before assigning these roles.

## Minimum agent contract

- **Identity and purpose:** what the worker is, what it may do, and what it must not do.
- **Model and harness:** version, inference endpoint, context and execution environment.
- **Tools ('body'):** explicit allowlist of APIs, shell commands, file locations and network access.
- **Input/output:** structured task request, deliverable, logs, evidence and return status.
- **Communication:** report meaningful events, blockers, approvals and completed work; avoid noise.
- **Escalation:** request human approval for elevated access or production actions.
- **Review:** another worker or human checks the deliverable against the agreed acceptance criteria.

Agent prompts must be versioned. A rule like 'stay in your assigned role' is a behavioral instruction, **not** an access control; enforce restrictions using actual tool permissions and sandbox boundaries.

## Claude Apple

The proposed Mac-based Claude Apple worker should be added incrementally, beginning with a restricted test task rather than immediate production privileges. Its eventual responsibilities and security posture remain to be defined.
