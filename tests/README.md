# Tests and Verification

> **Status:** Preliminary / under design  |  **As of:** November 20, 2026  |  **Document type:** Living document — this file will change as we learn, test, and design the project.

The current files are **placeholders**, not passing or implemented tests. No production readiness can be inferred from these filenames.

## Planned layers

- `unit/` — narrow component behavior.
- `integration/` — communication between APIs, agents, tools, and data stores.
- `security/` — permissions, authentication, isolation and unsafe action handling.
- `e2e/` — complete human-to-agent-to-reviewed-deliverable workflow.

Tests should link to versioned code and exact environments. Record failures, known limitations and manual verification. An agent reporting 'tests passed' is a claim to validate, not independent evidence.
