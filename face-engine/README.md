# Echo Face Engine 0.1.0

Gives every AI employee in Echo one recognizable animated face, made automatically, kept for good, and drawn in the browser. It runs on the computer that is looking at the face: there is no GPU, no model, no avatar service and no extra server.

| | |
| --- | --- |
| Face Engine | **0.1.0** (this folder; see [versioning](docs/versioning.md)) |
| Renderer | [Open Bot Avatar](https://github.com/DominikScholz/open-bot-avatar) **0.5.2**, MIT, revision `e10afe49d46da8ffcc6545f5d6e8ba1de4ea8c5d`, bundled unmodified |
| Definition contract | 1 |
| Generator | `echo-face-gen/1` |
| Shipped with | Echo 4.2.0 |

## What you get

- **A face per employee**, from the employee's permanent identifier: a body outline, two eyes, a body colour, an eye colour and a depth. No two employees share one. Nobody designs it. [How](docs/generation.md).
- **Permanence.** The full definition and a neutral portrait are stored once. Signing in, a new model or voice, promotion, pause, suspension, the emergency stop, a restart and a restored backup never change it. A new face is a person's decision, approved in Approvals, with the old face kept in the history. [How](docs/identity.md).
- **Expressions that keep the face recognizable.** Listening, speaking, thinking, working, waiting, awaiting approval, muted, interrupted, offline, pleased, reporting a problem; at most one small round mark in a corner. [Mapping](docs/states.md).
- **Speaking that follows real speech activity**: how loud it is and its rhythm, from audio Echo itself plays. It is not lip-sync and does not claim to be.
- **Calls, profiles and Administration.** Faces move in call tiles and profile drawers, appear as still portraits everywhere else, and are managed under *Administration, Employees, Manage, Visual Appearance*. [Contract](docs/integration.md).
- **A standalone Companion page** at `/face/companion.html`: one large face, its activity, a text box, speech and synthetic audio, interruption, full screen, an animation switch with still-portrait fallback, every expression to try, and an optional local model address labelled as demonstration intelligence.
- **Resource care.** Faces that nobody can see, faces in a hidden tab, faces beyond the computer's limit and faces whose video is off are still portraits with nothing running. [Lifecycle](docs/lifecycle.md).

## Where things are

```
face-engine/
  VERSION                     0.1.0
  CHANGELOG.md
  web/
    engine/                   the browser engine (ES modules, no build step)
      identity.js             what the browser accepts as a face
      provider.js             the provider contract; NVIDIA Audio2Face, prepared and unavailable
      obavatar.js             the Open Bot Avatar provider
      static.js               the still-portrait provider
      states.js               channels, precedence, poses
      echo-adapter.js         Echo's words for what an employee is doing -> channels
      speech.js               speech level and rhythm, session and token
      governor.js             how many faces may animate, with hysteresis
      manager.js              the lifecycle: modes, visibility, previews, cleanup
      companion-logic.js      the companion's decisions (replies, local model address, synthetic voice)
      index.js                the entry point and the browser's own environment
    vendor/open-bot-avatar/   the renderer, byte-identical to the pinned build, with LICENSE and SHA256SUMS
    companion.html|js|css     the standalone page
    face.css                  styles shared with Echo
  scripts/                    verify-vendor.mjs, measure-bundle.mjs, benchmark.py
  tests/node/                 browser-code tests (fake clock, fake providers)
  tests/browser/benchmark.js  the in-browser benchmark
  docs/                       the specifications below
backend/app/face/             geometry (the checker), generator, portrait
backend/app/services/face_service.py   storage, approval, replacement, recovery
backend/app/api/routes/face.py         the HTTP routes
frontend/js/face.js, face-settings.js  Echo's side: slots, call hooks, Visual Appearance
```

## Run it

Nothing is installed separately. Start Echo the way you always do (`Echo.command` on a Mac, `Echo.bat` on Windows), sign in, then:

- Administration, Employees, **Manage** on an employee, **Visual Appearance**, to see and approve a face, try expressions and change how it is shown.
- `http://127.0.0.1:8770/face/companion.html` (or the address you use for Echo) for the Companion.

Node is needed only to run the browser-code tests (`node --test face-engine/tests/node`) and the two scripts. Echo itself never runs Node. [Install guide, Mac and Windows](docs/install.md).

## Specifications

| Document | About |
| --- | --- |
| [Upstream and licence inventory](docs/upstream.md) | what was qualified, pinned and bundled; local modifications (none); the materials evaluation |
| [Install, Mac and Windows](docs/install.md) | steps, upgrading a database, rebuilding the renderer |
| [Character generation](docs/generation.md) | how a face is made |
| [Permanent visual identity](docs/identity.md) | storage, permanence, replacement, integrity, backup and recovery |
| [State mapping](docs/states.md) | channels, precedence, poses, badges |
| [Rendering lifecycle](docs/lifecycle.md) | modes, visibility, previews, the resource governor, cleanup |
| [Echo integration contract](docs/integration.md) | the provider interface, the adapter, calls, the API |
| [Security](docs/security.md) | untrusted input, authorization, privacy |
| [Performance results](docs/performance.md) | measured on one Mac, with the conditions |
| [Tests](docs/testing.md) | what is covered and how to run it |
| [Known limitations](docs/limitations.md) | what is not done or not verified |
| [Future GPU providers](docs/future-gpu.md) | what NVIDIA Audio2Face would need |
| [Versioning](docs/versioning.md) | Face Engine, renderer and definition versions |
| [Acceptance demonstration](../docs/audits/2026-11-30-face-engine-acceptance.md) | the fifteen mandatory checks and how each was recorded |
