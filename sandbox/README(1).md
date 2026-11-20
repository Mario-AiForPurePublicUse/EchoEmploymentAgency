# Sandbox and Experiments

> **Status:** Preliminary / under design  |  **As of:** November 20, 2026  |  **Document type:** Living document — this file will change as we learn, test, and design the project.

This folder is reserved for test fixtures and experiment documentation. **Creating this directory does not create a security sandbox.**

Before running autonomous coding agents, define process/container/VM isolation, limited filesystem access, disposable test data, non-production credentials, network egress rules, resource limits and a reset procedure.

Never run a new agent with broad NAS or production deployment access merely because its files are stored under `sandbox/`. Start with one bounded experiment and preserve test evidence.
