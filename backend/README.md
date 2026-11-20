# Backend (Candidate Application)

> **Status:** Preliminary / under design  |  **As of:** November 20, 2026  |  **Document type:** Living document — this file will change as we learn, test, and design the project.

This folder currently contains placeholder Python files. **No API, database or authentication service is implemented by these placeholders.**

Python/FastAPI is an option discussed for an application layer, but the final technology choice must follow discovery of Krish's existing backend, its interfaces and actual requirements.

## Proposed responsibilities

Receive validated requests, enforce access rules, manage task/agent/project state, expose limited services to the frontend, connect to approved model endpoints, and record audit-relevant events.

## Design questions

What existing service should be integrated rather than replaced? What is the authoritative source of truth? How will users and service identities authenticate? What events must be durable? Which operations require a human approval gate?

No production credentials or private endpoints should be committed to this repository.
