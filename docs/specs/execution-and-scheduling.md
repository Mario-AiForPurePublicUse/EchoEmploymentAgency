# Durable execution, delegation, scheduling and provider adapters

Version 4.1.0. Code: `services/job_service.py`, `delegation_service.py`, `scheduler_service.py`, `channel_service.py`, `intelligence/providers.py`. Tests: `tests/integration/test_workforce.py` (`Jobs`, `Channels`, `Delegation`, `Scheduling`), `tests/unit/test_providers.py`.

Everything here was exercised with plain function calls standing in for workers and with the deterministic mock provider. No real model ran, no real device took work, and no employee is Active. Nothing below says how fast real inference is.

## Jobs

One table, `jobs`, with an append-only `job_events` trail. All state is in the database, so a restart loses nothing.

States: `queued`, `running`, `awaiting_approval`, `succeeded`, `failed`, `cancelled`, `dead`, `uncertain`. Five workload classes (`policy.WORKLOAD`): real-time voice, interactive text, urgent, normal background, low-priority scheduled.

- **Enqueue.** The employee must be Active and not stopped. A queue limit per class (`policy.QUEUE_LIMIT`) refuses new work with `Failure("queue", "queue_full")` (HTTP 429) instead of growing without bound. The employee's daily token limit is checked. An `idempotency_key` returns the existing job, so a repeated delivery makes one job.
- **Claim by a device.** A device takes only `inference` jobs, only ones placed on it (or not yet placed), only for an employee who lists that resource, never a local-only employee's job on a remote service, never real-time or interactive work on a phone, and only where it reports the job's model and the model is still approved.
- **Claim.** Atomic: one write transaction selects the next job and updates it with a version check, and returns a lease (a secret token and an expiry, 60 s). Choice order: workload class, then the employee with the fewest jobs running (fairness), then oldest. A resource keeps its reserved slots free for voice and text. Eight racing workers took 24 jobs exactly once each in the test.
- **Hold the lease.** Heartbeat, progress and checkpoint calls need the token. A heartbeat extends the lease and tells the worker whether it was asked to cancel.
- **Finish.** `complete` and `fail` need the live token. A worker whose lease expired, whose job was cancelled, or whose employee was suspended, paused-out or stopped is refused with the reason, and a job whose authority was withdrawn is cancelled and stays cancelled: the check runs inside the write transaction, and the finishing update itself refuses a job that is no longer running.
- **Fail.** The failure keeps its stage, code and cause (`error_stage`, `error_code`, `error_detail`): a permission refusal, a missing model and a lost connection stay different things. It is retried after a growing delay up to `max_attempts` (3), then it is `dead`. A non-retryable failure is `failed` at once.
- **Outcome unknown.** A job that may have changed something outside Echo (`external_effect`) is never retried blindly. If its lease expires, or it fails without the worker being able to say nothing happened, it becomes `uncertain`. A person reconciles it ("it happened" ends it; "it did not happen" requeues it) and must write how they checked. Only then can it run again.
- **Approvals.** A job created with an approval waits in `awaiting_approval`; approval queues it, a decline cancels it with the reason. Using the approval itself is separate: `approval_service.consume` checks the exact action, target, parameters, limits and expiry (`binding`), once only.
- **Cancel.** A queued job is cancelled at once. A running job is asked to stop at its next heartbeat and its result is refused if it finishes anyway.
- **Stop.** `stop_employee` ends every queued, running or approval-waiting job of one employee, on one channel or all; running jobs lose their lease on the spot. An uncertain job is left alone: only a person can say what happened to it, and cancelling it would make that impossible. The emergency stop (`channel_service.emergency_stop`) does it for one employee or everyone and refuses new work until a person clears it.
- **Recover.** `reap` handles every running job whose lease ran out (a crashed worker, a sleeping phone, a restart): requeue, or `uncertain` for external effects, or `dead` after the last attempt. The worker calls it every cycle with `resource_service.sweep_stale`.

Nothing generates work to keep employees busy. Recurring responsibilities would be owner-approved records that enqueue jobs on a schedule; the table and states support it, and no scheduler of recurring work exists yet.

## Channels

Voice, text and execution each have a queue (`jobs.channel`), flags (`employee_channels`: muted, paused, stopped) and controls. See [routing-and-calls.md](routing-and-calls.md#three-channels-per-employee).

## Delegation

`delegation_service.delegate` creates a delegation record and its job. The record holds the authenticated requester, the assignee, the objective, the parent task and parent delegation, the product, a correlation id shared by the whole chain, the tools and knowledge scope handed down, priority, deadline, expected deliverable, verification requirement, token budget, and approval status.

A delegated job carries the tools and knowledge scope handed down with it: `harness_service.authorize(..., job_id=...)` refuses a tool that is on the employee's own list but was not handed down, and `memory_service.readable_by_employee(..., job_id=...)` reads only the knowledge handed down. A job with tools that reach outside Echo (`run_commands`, `write_files`) is created with `external_effect`, so an uncertain outcome waits for a person. An employee passing work on is always part of the request it received (it cannot start a fresh chain), work under a budgeted request needs a budget, and the same idempotency key makes one delegation and one approval.

Rules, each tested: the requester is a person or an Active employee who has the `delegate` tool and was given authority; the assignee is an Active AI employee; nobody delegates to themselves; the work cannot go back to anyone already above it; depth is at most 3; one parent has at most 5 open children and one request at most 15 open pieces; tools and knowledge can only be narrowed (inside both the assignee's and the requester's); the `delegate` tool is not handed to work at the deepest level; a child's budget fits what its parent has left; both people must be able to open the product; work that needs the owner is created `awaiting_approval`, and only a person can decide an approval, so an AI manager cannot approve its own request.

## Scheduler

`scheduler_service.place(employee, workload, min_context)` chooses a resource or raises `Failure("scheduler", ...)` naming each resource it rejected and why. A resource qualifies only if it is approved, online (a recent heartbeat), able to run something, in the employee's own list, has a free slot (background work leaves reserved slots free), and, for a registry model, the model is Approved or Available and the resource reports it with enough memory and a common runtime and context. Phones take only background work. A local-only employee never runs on a remote service. A model that is not in the registry (a cloud model) runs only on an approved remote service. It prefers a resource where the model is already loaded, so weights are not loaded twice, then the least busy. It never changes the employee's model and never moves local work to a paid service; with no capacity it fails and says so. Many employees share a runtime through separate sessions (below); the scheduler does not present logical concurrency as parallel inference, because slots come from each resource's declared concurrency.

## Provider adapters

`intelligence/providers.py`. Every adapter declares `Capabilities` and keeps three sets apart: declared (documented), verified (proven by a contract run) and emulated (supplied by Echo). `MockAdapter` is deterministic, keeps one session per employee so contexts never mix, supports streaming and cancellation, reports usage and health, and passes the shared `ProviderContract` tests. Anthropic API, Claude Agent SDK, OpenAI-compatible endpoints, llama.cpp, Ollama and the mobile bridge are `DeclaredAdapter`s: they list what the provider is documented to offer, claim nothing verified, report themselves not connected, and refuse every call with `Failure("provider", "not_connected", ...)`. Tool calling is declared only for the two Anthropic kinds and never assumed for local runtimes. No account was connected and no credential is stored.

`inference_service.invoke(employee, prompt)` is the one entry point a worker uses to call a model. It refuses an employee who is not Active, one with no provider or model, and one over its daily token limit; it gives each employee its own session on the adapter, records the tokens used, and lets a provider's refusal (stage and code) through unchanged.

## Added in 4.1.0

**Activation is enforced everywhere an employee acts.** `employee_service.work_blocker` is the single rule: an AI employee may work only if its lifecycle is Active **and** `ECHO_ALLOW_ACTIVATION=1` **and** the emergency stop is off. It is applied when queueing a job, claiming (including by a device), delegating, placing and assigning work, authorizing a tool, calling a model, speaking in a call, reaching the model backend, finishing or reporting a leased job, and when a server starts or a worker cycle recovers a job whose lease ran out (it is settled as cancelled, or Uncertain if it had an external effect, never put back in the queue). People and assistants that run outside Echo are not affected. A fixture identity (a person id starting `fixture-`) runs only `reference.*` jobs and `reference.*` jobs run only for fixtures; neither works with activation off.

**Emergency stop, exactly.** For everyone: no new work starts; running jobs lose their lease and are cancelled (a running job with an external effect becomes Uncertain, is listed in the answer as not stopped, and waits for a person); speech is cut off and the model backend is not reached; every device credential stops taking or reporting work (the device may still report in and is told to stop; it is not revoked); queued, scheduled and approval-waiting jobs are **held**, not destroyed; holds on money are reconciled; sign-in and Administration keep working. It does not undo anything that already happened. It stays on across a restart. **Resume** is a person's explicit action and says what to do with the held work (release or cancel); devices are restored without pairing again. For one employee: the same for that employee's jobs and voice only.

**Work kinds.** A device is approved for `inference` or `reference.<name>` kinds and nothing else, and only for employees that list it as a resource; a narrow scope set is refused. A repeated result from the worker that holds the claim is answered once. See [models-and-devices.md](models-and-devices.md).

**Approvals** are bound to the requester, the action, the exact parameters, the requester's permission version (any recorded change to their tools, scopes, resources or lifecycle makes it stale), an expiry, and a single use; a person can revoke one that has not been used; one approval gates one job and a gated job is checked again when it is about to start.

**The reference worker** (`python -m app.workers.reference_worker`) is a real process that proves the device bridge and queue together: it does synthetic work only and authenticates with a device credential from its environment. Spending and the sandbox: [spending.md](spending.md), [sandbox.md](sandbox.md).
