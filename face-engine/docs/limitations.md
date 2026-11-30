# Known limitations

What is not done, not verified, or limited, each with its reason. Nothing here is hidden elsewhere; the acceptance record names the same items.

## Not verified

- **Windows.** Not run on a Windows computer. The code uses nothing specific to one system and the Windows build runs the same unit and integration tests, but until the owner pushes and reads that result, the Windows claim is "expected to work", not "works". The line-ending rule that keeps the bundled renderer byte-identical (`.gitattributes`) has not been exercised on Windows either.
- **Safari and Firefox.** Everything was run in one Chromium-based browser (version 156, built into the desktop app). The code uses ES modules, canvas, `IntersectionObserver`, `AnalyserNode` and, for the glass and fluffy materials, WebGL2; the renderer's own documentation lists broader support, which was not checked here.
- **A phone.** Only a 375 by 812 viewport with a mobile user agent was tried, in dark mode; the layout held. No touch device, no mobile browser, no mobile audio policy, and no mobile GPU was used.
- **Real offline.** The network was not switched off. What was shown instead: every request the Companion made went to Echo's own origin (40 of 40), the page is served with a policy that allows nothing else, the engine has no network code (a test scans for it), and nothing is loaded from a CDN. That is strong evidence, not a disconnected-network run.
- **Frame rate with four and with fifteen faces in a visible window.** The window was throttled by the operating system for most of the measuring. Per-frame cost (0.1 to 0.9 ms) was measured throughout and one visible scenario ran at 60 frames per second; the rest were not. See [performance](performance.md).
- **A real call with real agents.** No model is connected, so no agent produces speech or a floor event. The speaking, interruption and stale-event paths were run against a live call screen by calling the same functions `call.js` calls, with stand-in events. The tile, the control, the activity mapping, the release on leaving and the offline state of a disconnected agent are real.
- **Audibility.** The synthetic audio's loudness was read back from the audio graph (44 distinct levels in a test) and the browser's speech reported word boundaries, but whether sound came out of this Mac's speakers was not confirmed.
- **A local model.** The code that talks to Ollama or an OpenAI-compatible server (the request, the answer, the refusal of any address off this computer, the error cases) is covered by tests, but it was not run against a real Gemma or other server: none was authorized for this assignment, and nothing was downloaded or started.
- **The owner's real database.** Everything was run on scratch databases. The real database, and the live Echo that uses it, were not touched; the real Claude Krish's proposed face will be made the first time Echo starts on 4.2.0.
- **Glass and fluffy on other graphics hardware.** Seen on this Mac only.

## Not built, on purpose

- **Lip-sync or a mouth.** The renderer has no mouth and does no phoneme work. The speaking face follows the speech's loudness and rhythm. A mouth extension was considered and left out: it would modify the bundled renderer for a gain the speaking expression already provides.
- **Faces generated or edited by a model, uploaded by a client, or drawn by hand.** Not needed and not safe to accept.
- **A GPU, Audio2Face or any 3D character.** Prepared as a provider that refuses with its reason; see [future providers](future-gpu.md).
- **Employees changing their own appearance settings.** Only a person with the organization capability does. A viewer's own switch (animation on or off in a call or on the Companion) is local to that viewer.
- **Precaching the face files for offline opening.** Echo's installed-app cache keeps Echo's own pages; the face files are kept as they are used, because there is nothing to show offline without the sign-in and the API anyway.

## Limits of the design

- **Faces that look alike.** The first ~100 employees get faces that differ in silhouette or by a clear colour step. A workforce larger than that is given faces that are never identical but may share a silhouette in nearby colours, and past about 176 the same silhouette and colour with different eyes. Making a face then takes up to about 0.8 s, once per employee. Distinguishability is a rule on silhouette and colour; no person was asked whether the faces can be told apart at 28 pixels.
- **One shape of character.** Eleven silhouette families and sixteen colours, by design: curated, recognizable, readable small.
- **Material and quality are suggestions.** Glass and fluffy need WebGL2 and draw flat without it (recorded); at most two material faces draw at once.
- **Custom states use an experimental upstream API.** The renderer says the `Pose` fields may be renamed in a minor release. Echo pins 0.5.2, keeps every pose in one file, and tests each; an upgrade must re-check them.
- **The first face on a page takes a moment.** The renderer is about 30 files the first time. The still portrait is shown at once and stays until the animated face has painted.
- **Echo's own pages have no content security policy.** That is existing behaviour; only the Companion, a new page, has one.
- **Face files in the proposed state.** An employee's proposed face is made at first start and stays proposed until a person approves it; nothing reminds the owner except the Administration overview ("proposed and waiting for you") and the employee's card.
