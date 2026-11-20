# AI Models

> **Status:** Preliminary / under design  |  **As of:** November 20, 2026  |  **Document type:** Living document — this file will change as we learn, test, and design the project.

This area will document model options and approved model-serving configurations. The directory **must not** be used to check large model weights directly into Git.

## Proposed registry fields

Model/provider, exact version, license, deployment machine, serving engine, required RAM/VRAM, context limitations, task suitability, measured accuracy, inference latency and estimated operating cost.

Local models discussed include Gemma and other open-weight families; cloud models remain optional for work that justifies expense. The actual hardware has not yet been fully inventoried or benchmarked.

Do not equate a logical agent with an individual LLM. Several agents may share one inference service. Choose models based on task measurements rather than popularity.
