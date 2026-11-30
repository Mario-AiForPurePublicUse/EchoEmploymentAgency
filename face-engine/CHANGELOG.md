# Face Engine changelog

Versions are the Face Engine's own ([versioning](docs/versioning.md)); the renderer and the definition contract have theirs.

## 0.1.0 (2026-11-30, with Echo 4.2.0)

First release.

- Open Bot Avatar 0.5.2 (revision `e10afe49d46da8ffcc6545f5d6e8ba1de4ea8c5d`, MIT) bundled unmodified and pinned by file hash; definition contract 1.
- Automatic character generator `echo-face-gen/1`: 11 silhouette families, 16 body colours, contrast-checked eye colours, deterministic from the employee's permanent identifier, distinguishable from every other face in tiers, strict checks, a portrait drawn by Echo.
- Permanent visual identity: stored in full, one per employee, made exactly once (idempotent, safe under concurrent requests and processes), unchanged by sign-in, model, voice, promotion, pause, suspension, restart or restore; proposed for existing employees, approved for new ones; replacement and material changes through a person's approved decision with the old face kept in an append-only history; integrity fingerprint, verification and repair.
- Provider interface with Open Bot Avatar, a static portrait and Disabled; NVIDIA Audio2Face prepared and unavailable.
- Twelve face states with restrained corner badges, built on the renderer's custom-state API and isolated in one module; channel precedence keeps the face recognizable and lets conversation win.
- Speaking driven by authorized speech activity (analyser loudness, word boundaries or rhythm), with session and token identifiers so obsolete events are ignored.
- Rendering lifecycle: true video-off cleanup, visibility and tab handling, bounded previews, per-face holds, abandoned-element sweep, a frame governor with hysteresis, material and WebGL limits, still-portrait stand-in until the animated face has painted.
- Echo integration: still portraits wherever an employee appears, animated faces in call tiles and profiles, Visual Appearance in Administration, faces in the Administration overview.
- Standalone Companion page with deterministic demonstration replies, synthetic audio, interruption, full screen, expression testing and an optional loopback-only local model labelled as demonstration intelligence.
- Tests: 24 unit and 32 integration Python tests, 2 wrappers that run the 42 Node tests and the renderer's hash check; benchmarks for the server and the browser.
