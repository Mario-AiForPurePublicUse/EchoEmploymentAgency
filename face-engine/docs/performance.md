# Performance results

Measured on one computer, on 2026-11-30, with the scripts in this folder. Nothing here was measured on Windows, on a phone, on another browser or on a GPU, and nothing is claimed for them.

**Conditions.** A MacBook-class Mac (10 cores, 16 GB, `navigator.hardwareConcurrency` 10, `deviceMemory` 16), the browser built into the desktop app (Chromium 156), a scratch Echo database, Echo on `127.0.0.1`. The browser window was **not reliably in view**: the operating system throttled its frame delivery (24 Hz in the first run below; 121 Hz at the start of the second and 2.7 to 4 fps from the second scenario on). So **main-thread time per frame is measured and trustworthy; frames per second is measured only where stated.** Per-frame time does not depend on how often the browser asks for a frame, and it is what a computer pays for drawing.

## Bundle size (`node face-engine/scripts/measure-bundle.mjs`)

| What | Files | Bytes | Gzipped |
| --- | --- | --- | --- |
| Echo engine (`web/engine`) | 11 | 52,590 | 21,128 |
| Renderer, flat | 29 | 267,555 | 91,119 |
| Renderer, glass and fluffy | 8 | 97,129 | 32,979 |
| Companion page (html, js, css, theme, face.css) | 5 | 24,682 | 9,321 |
| **Engine plus flat renderer** | 40 | **320,145** | **112,247** |
| Everything | 48 | 417,274 | 145,226 |

Echo's own pages download none of this until a face is animated: a still portrait is a 388-byte image from the server (or built in the page). The materials are fetched only for a face that chooses one.

## Server side (`face-engine/scripts/benchmark.py`, a scratch database)

| What | Mean | p50 | p95 | p99 |
| --- | --- | --- | --- | --- |
| make one face, no others to avoid | 10.8 ms | 10.1 | 16.8 | 22.2 |
| make one face among 100 others | 36.0 ms | 18.7 | 175.8 | 298.9 |
| draw the static portrait (388 bytes) | 0.155 ms | 0.151 | 0.179 | 0.205 |
| strict check of a definition | 6.0 ms | 5.9 | 6.4 | 6.9 |
| create an employee including its face (100, in sequence) | 32.8 ms | 17.6 | 121.5 | 191.3 |
| verify one stored face | 0.36 ms | 0.34 | 0.47 | 0.54 |
| list all 101 faces | 1.2 ms | | | |

Storage: 693 bytes per identity (definition, portrait and fingerprint), 262 bytes of definition. All 101 signatures distinct. A separate run of the generator alone over 220 faces: all 220 signatures distinct, 171 distinct silhouette-and-colour pairs, slowest single creation 0.8 s (once per employee, past about 100 employees, when the crowd leaves fewer clear choices).

## In the browser (`face-engine/tests/browser/benchmark.js`)

Second run (final code). *frame* is the main-thread time spent in animation-frame callbacks per frame; *core at 60* is frame time times 60 as a share of one core, a ceiling on what the drawing would use at 60 frames per second.

| Scenario | Ready | First picture | Frame mean (p95) | Core at 60 | Frames delivered | Heap change | After cleanup |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **one large face** (640 px, speaking) | 88 ms | 89 ms | **0.13 ms** (0.6) | 0.8 % | **60.6 per second** (visible window, 121 Hz display) | +2.4 MB | 0 canvases, 0 handles, no sampler |
| **four animated** (180 px, one speaking) | 76 ms | | 0.62 ms (2.8) | 3.7 % | 3.3 per second (window throttled) | +1.7 MB | zero |
| **fifteen in a meeting** (150 px) | | | 0.88 ms (3.2) | 5.3 % | 2.7 per second (throttled) | -1.1 MB (collection) | zero |
| **repeated entry and exit** (100 cycles) | 1.2 s in all | | | | | +3.2 MB, not growing | peak 1 canvas; zero after |
| four glass faces | | | 0.71 ms (1.8) | 4.3 % | 4 per second (throttled) | | zero; **2** WebGL contexts opened |

- **Fifteen identities.** All fifteen are on screen; the limit on this computer was 5 animated of a ceiling of 6 (the governor had stepped it down one under the throttled frames); the other ten were still portraits; the speaking face was among the animated; 5 canvases lived and 15 handles; every one was destroyed afterwards.
- **Video off.** With four faces animated, switching video off took frame requests from the measured rate to **0 per second**, canvases from 4 to 0, and stopped the sampler; the page then asked for nothing. In the companion page the same switch took frame requests from 240 per second to 0. Turning it on again drew the same faces.
- **WebGL.** Four glass faces opened two contexts: Echo's one-off capability probe and one shared by the glass faces. A flat face opens none.
- **Reduced motion.** 0 frame requests in two seconds once the face had settled.
- **Smoothness.** In the one scenario the window was visible, the large speaking face was delivered at 60.6 frames per second with 0.13 ms per frame (p95 0.6), well inside the brief's aim of about 30. The other scenarios' frame rates were not measurable here; their per-frame cost is 0.6 to 0.9 ms, which would be 4 to 5 percent of one core at 60 frames per second, and the renderer itself draws a calm idle face at 30.

First run (the window throttled to 24 Hz throughout): one large 0.23 ms per frame, four 0.60, fifteen 0.28, glass 0.29; first picture of the first face 1.07 s (it is waiting for the browser's own frame and observer callbacks, which a throttled window delivers late); the same cleanup results. The still portrait is on screen about 20 ms after a face is mounted in either run, and stays until the animated one has painted.

## Not measured

Windows; Safari and Firefox; a phone; sustained frame rate for four and for fifteen faces in a visible window; CPU use as the operating system reports it (the figures above are the drawing's own time, not a system monitor); GPU use; battery; and any real call with real agents.
