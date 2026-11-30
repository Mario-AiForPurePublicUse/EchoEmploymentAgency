# Tests

## Run them

From the repository root, with Echo's own Python (`.venv/bin/python`, or `.venv\Scripts\python.exe` on Windows):

```bash
.venv/bin/python -m unittest discover -s tests/integration     # includes test_face_identity.py
.venv/bin/python -m unittest discover -s tests/unit            # includes test_face.py and test_face_engine_js.py
node --test face-engine/tests/node                             # the browser code, directly (also run by test_face_engine_js.py)
node face-engine/scripts/verify-vendor.mjs                     # the bundled renderer against its hashes
```

Every test uses a scratch database in a temporary folder and never writes to `data/`. Node is optional: without it the Node-based tests are skipped, and a skip is reported as one. The 581 integration and 120 unit tests that existed before are unchanged and still pass; one existing test's set-up (`test_launcher_supervisor`) now also copies `face-engine/web`, and one assertion list (`test_operations`, `test_notifications_admin`) gained the new Administration key.

## What covers what

| Area | Where | What it shows |
| --- | --- | --- |
| Unique automatically generated identities | `unit/test_face.py` | 500 seeds all valid; every silhouette family appears; 60 faces made one after another all distinct; a meeting of fifteen distinct; a crowded workforce of 176 still gets a valid face of its own |
| Determinism | `unit/test_face.py` | the published SplitMix64 sequence; the same seed gives the same face; a golden face pinned by hash |
| Valid geometry, invalid definition rejection | `unit/test_face.py`, `node/security.test.mjs` | 20 kinds of bad definition refused with the reason; strict check adds room for the eyes; the browser's own check refuses markup, URLs, other fields, bad colours and out-of-range numbers |
| Echo's checker against the real renderer | `unit/test_face.py` (needs Node) | 300 generated definitions accepted and drawn by the vendored code; mutated ones the renderer refuses, Echo refuses too |
| Consistent canonical portraits | `unit/test_face.py` | plain SVG with only `svg`, `path`, `g`, `rect`; same every time; bad colour or definition never becomes an image; names escaped |
| Idempotent provisioning, concurrency | `integration/test_face_identity.py` | provisioning twice changes nothing; eight threads and four processes at once make one face |
| Persistence: restart, reconnection, generator update, model change, renderer change, backup restore | `integration/test_face_identity.py` | the face is identical after sign-in again, model, voice, profile, rename, every lifecycle step, mute, pause, emergency stop, three restarts, a restored backup, and a generator that would now make something else |
| Missing asset recovery | `integration/test_face_identity.py` | a missing portrait is redrawn; a damaged definition is made again from its seed; an altered face is not quietly accepted; every problem is named |
| Approval, replacement, history | `integration/test_face_identity.py` | needs a person, a reason and a bound single-use approval; one employee's approval is no use for another's or for a changed face; the old face is in the history; the history cannot be edited or deleted |
| Authorization | `integration/test_face_identity.py` | a colleague sees no proposed face and cannot change anything; an AI employee cannot change its own face; unauthenticated requests are refused; the portrait route's headers |
| No employee created or activated | `integration/test_face_identity.py` | people, employees, lifecycle, memory and jobs identical before and after everything the Face Engine does |
| States and precedence | `node/states.test.mjs` | every channel value maps to the documented face and badge; unknown values refused; channels independent; no pose uses a body-replacing renderer state |
| Idle, listening, speaking, thinking, working, waiting, blocked, done, muted, interrupted, offline | `node/states.test.mjs`, `node/adapter.test.mjs`, real browser | all resolved and given a pose; the renderer's six states ran in a real browser |
| Speaking, interruption, obsolete events | `node/states.test.mjs`, real browser | only the current utterance moves a face; a late event is ignored and counted; an analyser gives real loudness |
| Video off and on, renderer destruction, repeated mounting | `node/manager.test.mjs`, real browser | every create is matched by a destroy; no layer, handle, timer or frame request left; 100 cycles leave nothing |
| Hidden tabs, off-screen faces, abandoned sessions, bounded previews | `node/manager.test.mjs` | with a fake clock: grace periods, the 15 s tab rule, the 5 s sweep, the two-minute preview |
| Multiple viewers | `node/manager.test.mjs` | a hold on one face leaves the others, and another view of the same employee, animated |
| Resource limits and hysteresis | `node/manager.test.mjs` | the limit is honoured, the speaker is always animated, no change in the dead band, recovery by one step after a long quick spell, materials capped, power-efficient faces animate only while speaking |
| Reduced motion | `node/manager.test.mjs`, real browser | not measured, so the renderer's loop can sleep; 0 frame requests in two seconds |
| Unsupported WebGL | real browser | a glass or fluffy face is drawn flat and `webgl2_unavailable` is recorded; the renderer failing to load shows the still portrait with the real reason (Node) |
| Echo adapter and Companion logic | `node/adapter.test.mjs` | every activity mapped; the floor decides who speaks; unknown words refused; replies fixed; a local model accepted only on this computer; the synthetic voice's schedule |
| Security scan | `node/security.test.mjs`, `integration/test_face_identity.py` | no network, storage, camera, code-running or markup-from-string code in the engine; imports only its own folder; no other site named; the Companion's policy |
| Untrusted state identifiers | `node/security.test.mjs`, `node/adapter.test.mjs` | `__proto__`, `constructor` and the like are refused wherever a name is looked up |
| Pinned renderer | `unit/test_face.py`, `scripts/verify-vendor.mjs` | every file's hash matches; no file added or missing; licence present |
| Echo's existing tests | the whole suites | unchanged and passing |

## What the tests do not show

They are deterministic: a fake clock, fake providers, scratch databases. They show the rules hold. They do not show how a real model, a real phone, real speakers or a Windows machine behave, and they say nothing about speed on real hardware: that is what the [benchmarks](performance.md) and the [acceptance record](../../docs/audits/2026-11-30-face-engine-acceptance.md) are for. The browser behaviour was looked at by hand in a real browser on a scratch server; no browser test runs in CI.
