# Orchestrator (Proposed)

> **Status:** Preliminary / under design  |  **As of:** November 20, 2026  |  **Document type:** Living document — this file will change as we learn, test, and design the project.

This directory is reserved for future code coordinating task assignments, event routing, agent state and bounded resource use. It is **not** a running orchestrator yet.

The proof of concept already appears to exchange structured agent reports through a frontend and shared documents. First identify where those events originate, what persists them, and who approves actions.

## Candidate task states

`backlog → ready → assigned → in_progress → review → approved → done`

Allow `blocked`, `failed`, and `cancelled` outcomes with an explanation and accountable owner. Avoid treating a periodic message as evidence that productive work occurred.

## Candidate events

`TASK_STARTED`, `BLOCKER`, `INFORMATION_REQUEST`, `DELIVERABLE_READY`, `TEST_RESULT`, `APPROVAL_REQUIRED`, `TASK_COMPLETED`, `HEALTH_CHECK`.

The message format, retry policy, concurrency limit and data store are open design decisions. Do not grant the orchestration layer unrestricted access to production systems.
