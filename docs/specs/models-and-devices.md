# Model registry, computing resources and device onboarding

Version 4.1.0. Code: `services/model_registry_service.py`, `resource_service.py`, `device_service.py`, `api/routes/registry.py`, `api/routes/device_bridge.py`. Tests: `tests/integration/test_workforce.py` (`ModelRegistry`, `Scheduling`, `Devices`), `test_operations.py` (`Http`).

Nothing was read from the NAS, no model file was opened, loaded, moved or deleted, no software was installed on any device, and no real device was paired. Pairing was exercised with simulated devices that are plain function calls and a test client.

## Model registry

A record holds an identifier, family, version, provenance, storage mapping and path, format, quantization, size, checksum, licence, modalities, runtimes, memory needed, context length, state, qualification, measured performance and source. Size and checksum are empty until a person records what they measured (`record_integrity`); they are never guessed.

States: Discovered, Quarantined, Verified, Approved, Available, Retired. Allowed steps are in `policy.MODEL_NEXT`. Verified needs a recorded checksum and size; Approved needs a licence and a Verified model; Quarantined and Retired need a reason; only a person moves a model. Available is not set by hand: it is what an approved device reports (`report_models` with `loaded`), and a model drops back to Approved when no approved device still has it loaded. Only Approved and Available models can be scheduled or chosen for an employee. Approving mirrors a model into the older `models` list with provider "Local" so the existing pickers work; quarantining or retiring removes it from there if no employee uses it.

Storage is a mapping (`storage_mappings`: an id, a label, a location as written by a person, and the resource it belongs to). Records point at a mapping plus a path inside it, so no drive letter or `/Volumes` path is in code.

### The owner's NAS inventory

`POST /api/registry/import-reported` (Administration, Models, Record the NAS Inventory) records what the owner reported: the host `zimacube-pro.tailce68b3.ts.net`, the mappings `/Volumes/models/library/` and `/Volumes/models/_quarantine/`, nine library entries as Discovered and six quarantined entries as Quarantined, all marked `owner_reported`, with provenance "Owner-reported inventory. Contents, size, checksum and licence have not been verified." The NAS becomes a Proposed resource of kind NAS with no runtime, so it is storage only. Running it twice adds nothing. A future read-only scan implements `Discovery.scan`; the only implementation, `DiscoveryDisabled`, refuses with `Failure("discovery", "not_authorized")`.

## Computing resources

Kinds: NAS, Windows computer, Mac, Linux server, GPU workstation, Android phone, iPhone, approved remote service. A record holds OS, architecture, memory, GPU, storage, runtimes, connectivity, concurrency, reserved interactive slots, thermal and power constraints, availability policy, last heartbeat, and the models it reports. States: Proposed, Approved, Revoked. What the screen says (`status`): configured, simulated, available, busy, unavailable, blocked. A device with no runtime is storage only and is never a scheduling candidate. Phones are intermittent: a heartbeat older than 10 minutes (90 s for others) makes a resource stale, `sweep_stale` takes its running work back, and the work is requeued or held by the lease rules.

## Pairing protocol

1. A person makes an invitation (`POST /api/devices/invites`): a code like `AB12-CD34-EF56`, shown once, stored only as a hash, single use, valid 15 minutes, with an `echo-pair://pair?code=...` link a QR code can carry later.
2. The device presents the code (`POST /api/device/v1/pair`) with its identity and what it can run. Echo creates a Proposed resource and answers with a `pairing_id` and a `claim_secret` (stored only as a hash). The code is marked used in the same step; a replay, an expired code and a wrong one all get the same answer, and are recorded. Attempts are rate limited per address like sign-in.
3. The device sits at `pending_approval`. Tailscale reachability grants nothing.
4. A person approves it and chooses its scopes (`heartbeat`, `capabilities`, `work:claim`, `work:report`).
5. The device shows its pairing id and claim secret (`POST /api/device/v1/credentials`) and receives a bearer credential once, stored only as a hash. A second collection is refused.
6. The device reports in. A person can revoke it at any time: its credential stops working at once and its running work loses its lease.

The device connects out to Echo. Echo never connects in, installs anything, or runs a command on a device. A credential works only on `/api/device/v1/*`, only for the scopes it has, and a device can only touch jobs leased to its own resource.

## Device bridge protocol (version 1)

All calls carry `Authorization: Bearer <credential>`. Errors have the form `{"detail", "stage", "code"}` and keep the real cause.

| Call | Scope | Purpose |
| --- | --- | --- |
| `POST /heartbeat {load}` | heartbeat | Alive, how busy, and whether Echo is in emergency stop |
| `POST /capabilities {capabilities, models}` | capabilities | OS, memory, runtimes, and the registered models it holds (loaded or not) |
| `POST /work/claim` | work:claim | The next inference job for this device, with its lease token, or `null` |
| `POST /work/{id}/heartbeat {lease_token, checkpoint}` | work:report | Extend the lease; the answer says whether to cancel |
| `POST /work/{id}/progress {lease_token, kind, text}` | work:report | A streamed chunk, step, tool, evidence or blocker |
| `POST /work/{id}/complete {lease_token, result, tokens, model_id}` | work:report | Finish; refused if the lease or authority is gone |
| `POST /work/{id}/fail {lease_token, stage, code, detail, retryable, outcome_known}` | work:report | Report a failure with its stage, code and cause |
| `POST /work/{id}/cancelled {lease_token}` | work:report | Acknowledge a cancel |

## Mobile intelligence

Downloading a model file to a phone does not make the phone an inference server: a compatible bridge app that speaks this protocol and a runtime (for example MLX or llama.cpp) are needed, and the phone's sandbox, battery and thermal limits apply. A phone is therefore treated as intermittent, takes only background work, and when it disconnects its work is recovered. Commercial customers' devices are never recruited. No bridge app exists; the protocol was tested with a simulated device.

## Added in 4.1.0

Approving a device now says two separate things: the calls it may make (scopes) and the kinds of job it may take (`work_kinds`, `inference` unless a person says more, or `reference.<name>`). `bridge_claim` takes only those kinds, only for employees listing the device. The emergency stop suspends every device credential for work without revoking it. `reference.*` kinds exist for the reference worker; no tool work (an agent's commands) is a device kind. Quarantined models stay ineligible for scheduling; nothing downloads, loads or runs a model. No phone bridge exists: a phone needs a bridge runtime that speaks the device protocol (the reference worker is the tested example to copy), and it would be paired the same way as any device.
