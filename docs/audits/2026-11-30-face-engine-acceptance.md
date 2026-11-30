# Face Engine 0.1.0: acceptance demonstration

**Date:** 2026-11-30. **Scope:** Echo Face Engine 0.1.0, shipped with Echo 4.2.0. **Environment:** a Mac (10 cores, 16 GB), Chromium 156 built into the desktop app, Node 26.13.1, Python 3.15.2, a scratch Echo database and a scratch server on `127.0.0.1:8794`. The owner's real database and the live Echo that uses it were not touched.

Each criterion is recorded as **Passed**, **Failed**, **Simulated**, **Partially Verified** or **Blocked**. Anything other than Passed says what is missing. The things that could not be checked are also in [known limitations](../../face-engine/docs/limitations.md).

## The fifteen mandatory demonstrations

| # | Demonstration | Status | Evidence |
| --- | --- | --- | --- |
| 1 | Build and run Open Bot Avatar locally | **Passed** | Cloned at the pinned revision `e10afe4`, installed with the project's pinned pnpm 12.16.1 and install scripts disabled, **220 upstream tests passed**, typecheck and build passed; the 37 built files are bundled in `face-engine/web/vendor` and run in the browser, served by Echo. [upstream.md](../../face-engine/docs/upstream.md) |
| 2 | Automatically generate at least three distinct characters | **Passed** | 15 employees created through the API in the scratch database each received a different face (`signature` unique); 101 in the benchmark; 24 unit tests include 500 seeds, 60 sequential faces all distinct, a meeting of 15, and a crowded workforce of 176 |
| 3 | Persist complete definitions and portraits | **Passed** | `visual_identities` holds the full definition, seed, nonce, generator revision, colours, material, depth, portrait, fingerprint and timestamps; `visual_history` the changes. `test_face_identity` |
| 4 | Restart and recover the same appearances | **Passed** | Three `init_db` runs and a restored backup leave every row identical (tests); the scratch server was restarted three times during the session and the same faces came back |
| 5 | Display the proposed Claude Krish character | **Passed** | Shown in Administration, Employees, Manage, Visual Appearance (status Proposed, with the existing picture unchanged) and on the Companion as "(proposed face)"; then approved, after which it appears in messages, the Home page, the organization chart and call tiles |
| 6 | Demonstrate blinking and gaze | **Passed** | Measured from the canvas pixels over 14 s: eye height fell from 23 px to 5 px in 7 of 70 samples; the eyes' position moved across 24 distinct places |
| 7 | Demonstrate listening, thinking, working and speaking | **Passed** | Each applied on the Companion and in the settings preview and looked at (listening, speaking and thinking and working with their badge, plus approval, muted, offline, problem and positive); every state resolves in the Node tests; the renderer's own six states (idle, thinking, working, waiting, blocked, done) ran with no error |
| 8 | Play approved test audio and show the corresponding speaking state | **Passed** | Pressing *Play the Synthetic Audio Test* (a real click) played tones made in the page; the face went to Speaking, its level came from the audio analyser (source `analyser`, 44 distinct levels), and it returned to Listening when the audio ended. The browser-speech option reported word boundaries and ended cleanly. Whether sound was audible on the speakers was not confirmed |
| 9 | Interrupt playback and stop the speaking animation | **Passed** | Interrupted mid-sentence: the face went Speaking, Interrupted, Listening within a second; the speech session closed; a late word and a late end from the interrupted utterance were rejected and counted (`stale: 2`) |
| 10 | Disable video and verify the rendering loop stops | **Passed** | The Companion's animation switch took requested animation frames from **240 per second to 0**, canvases from 1 to 0, the still portrait remained, and Echo's sampler stopped (`sampling: false`). In the benchmark with four faces the same switch gave 0 frames, 0 canvases. In a call the *Animated Faces* control did the same |
| 11 | Re-enable video and recover the same face | **Passed** | Back on, the same identity was drawn again (same stored definition and fingerprint; the manager draws from the identity record, nothing is regenerated); 240 frames per second returned. Repeated 100 times in the benchmark with no leak |
| 12 | Switch between animated and static presentation | **Passed** | By the animation switch, by the employee's settings (provider Static portrait, quality Static, video Off), by leaving the screen, by the hidden-tab rule (Node, fake clock) and by an off-screen element (observed for real when the window collapsed). Each way destroyed the renderer and showed the same portrait; the settings preview followed each choice before saving |
| 13 | Demonstrate the existing Echo visual-profile integration using isolated fixtures | **Passed** | On the scratch database: approved faces as the avatars in the Board Room, Home and organization chart; the profile drawer with the animated face; a real call from the Board Room with Claude Krish's face in his tile, his offline state ("Disconnected · no model connected") and the *Animated Faces* control; Administration's Visual Appearance and overview; the Companion. Leaving the call, closing the profile and closing the settings card each released every renderer at once |
| 14 | Verify no actual employee has been created or activated | **Passed** | A test records every person, employee row, lifecycle, activation, memory and job before and after provisioning, approval, settings, material and replacement, and finds them identical. In the scratch database the fifteen employees the demonstration created are drafts or approved test employees in a throwaway file; in the owner's real database a read-only look (names and counts only) showed schema 5, 2 employee rows and no face tables: untouched |
| 15 | Demonstrate local operation without public internet access after installation | **Partially Verified** | All 40 requests of a Companion page load were to Echo's own origin; the page's content security policy allows only that and a model on this computer; the engine has no network code (scanned by a test) and no address of another site; no CDN, editor, gallery or telemetry. **Not done:** the network was not disconnected. |

Also asked: *test actual Windows and mobile operation where available without requiring remote access.*

| Platform | Status | Evidence |
| --- | --- | --- |
| Windows | **Blocked** | No Windows computer was available and none was accessed. The Windows build runs the same tests when pushed; the instructions to check it by hand are in [install.md](../../face-engine/docs/install.md) |
| Mobile | **Simulated** | A 375 by 812 viewport with a mobile user agent, dark mode: the Companion's layout held. No real phone |

## Other criteria from the assignment

| Area | Status | Notes |
| --- | --- | --- |
| Upstream verified against the source, pinned, licence kept | **Passed** | version, licence, interfaces, states, dependencies, network and storage use checked; revision and file hashes pinned; `LICENSE` and a notice shipped; zero local modifications |
| Build time separated from run time; Node not needed at run time | **Passed** | Echo serves static files; Node runs only tests and scripts |
| Idempotent, concurrency-safe provisioning | **Passed** | eight threads and four processes asking at once each got one face |
| No regeneration on sign-in, calls, model, voice, device, promotion, restart, pause, suspension, restore, generator update | **Passed** | one test walks an employee through all of them (device changes are not an event in Echo's model; the employee's `resources` list is a setting and changing it touches nothing here) |
| Claude Krish: proposed, picture preserved until approved, nothing else changed | **Passed** | no duplicate employee; the people and employee rows (name, kind, picture, lifecycle, tools, provider), memory and jobs are identical before and after provisioning, approval, settings, material and replacement (tested). His voice, personality and model are not read or written by anything in the Face Engine |
| Echo states and upstream states | **Passed** | twelve face states; all six renderer states ran |
| Speaking driven by speech activity, session and token identifiers, no lip-sync claim | **Passed** | the tracker, stale-event rejection and the analyser were exercised; nothing claims lip-sync |
| Independent voice, text and execution channels | **Passed** | the resolver tests show one channel never rewrites another |
| Companion with all listed features | **Passed** | each control was used; the local model path is **Simulated** (logic tested, no model run) |
| Visual Appearance settings; Audio2Face prepared and refused | **Passed** | provider, video, quality, reduced motion, material, preview, automatic allocation; Audio2Face refused with its reason; settings cannot regenerate a face |
| Materials: flat default; glass and fluffy selected only; no unnecessary context | **Passed** | zero WebGL contexts for flat; one probe plus one shared context for glass; flat fallback recorded without WebGL2 |
| True video-off cleanup, no CSS hiding | **Passed** | the renderer's `destroy()`; canvases 0; 0 frame requests |
| Visibility, multi-viewer, previews, abandoned sessions, no leaks | **Passed** | 100 cycles with no leak; previews end after two minutes; per-face holds; sweep. The hidden-tab rule is **Partially Verified**: exercised with a fake clock, not with a real hidden tab |
| Smart resource allocation with hysteresis, scheduler compatibility | **Passed** | governor tested with a fake clock including the dead band; documented contract with the scheduler |
| Calls and Board Room | **Partially Verified** | real call screen, tile, control, offline state and release; speaking and floor events **Simulated** because no model is connected |
| Security tests | **Passed** | unauthorized access, malformed and oversized input, invalid colours, untrusted state identifiers (one real bug found and fixed), and no external requests |
| Local bundling and privacy | **Passed** | everything bundled; no camera or microphone; nothing recorded |
| Benchmarks | **Partially Verified** | all measured; frame rate measured in one visible scenario only |
| Documentation set, changelog, version management | **Passed** | [face-engine/README.md](../../face-engine/README.md) and `docs/`; Echo's architecture, decisions, README, backup runbook, tests index and update log updated, with nothing existing rewritten |

## Tests

Run on this Mac, all against scratch databases:

| Suite | Result |
| --- | --- |
| Integration (`unittest discover -s tests/integration`) | **613 passed, 2 skipped, 0 failed** (581 before this work; the 32 new are `test_face_identity`) |
| Unit (`unittest discover -s tests/unit`) | **146 passed, 0 failed** (120 before; 24 in `test_face`, 2 in `test_face_engine_js`) |
| Browser code (`node --test face-engine/tests/node`) | **42 passed, 0 failed** (fake clock and fake providers) |
| Upstream (Open Bot Avatar's own, at the pinned revision) | **220 passed**; typecheck and build passed |
| Bundled renderer against its hashes | 37 files match, licence present |

**Skipped (2), both from before this work and unrelated to it:** `test_repository.RealDocuments` needs `ECHO_LOCAL_AINANBAN` to point at a local AiNanBan checkout, and `test_sandbox.OffSwitch.test_this_platform_has_no_provider_and_says_so` runs only where there is no operating-system sandbox, which macOS has. **Failed: none at the end.** Two failures appeared during the work and were fixed rather than excused: an existing test of the activity log, whose query the new face lines had polluted (the face lines now have their own subject type), and the launcher test, which copies the install by folder and so had no `face-engine/web` (it now copies it). **Windows (the project's CI matrix includes it): not run here.** Windows CI will run the same suites when the changes are pushed; its result is not known.

## Findings made and fixed while doing this

Recorded because each was found by running something, not by reading:

1. A mid-tone body colour made the eye-colour search loop for ever (the requirement was stricter than any ink could meet); changed to the 3:1 bar for large graphics and tested for every palette colour.
2. The generator could run out of distinguishable faces at about 110 employees and then fail; added tiers so a larger workforce still gets a face of its own, never identical.
3. `repair` would have blessed a face whose colours had been altered by recomputing its fingerprint; it now accepts a rebuild only if it reproduces the stored fingerprint.
4. A face's old layer was removed when the animated one was *created*, not when it had *painted*, leaving an empty place for up to a second (and seconds for the fluffy material); the old face now stays until the new one has real pixels.
5. A state-name lookup accepted `__proto__` and `constructor` as states; lookups now use only their own entries.
6. The call's animation switch turned animation off for the whole page; it is now per call.
7. The Face Engine's activity lines shared a subject type with an existing test's query; given their own (`face`) rather than changing the test.
8. An install without `face-engine/web` stopped at start; the launcher test now covers it, and the install guide says so.
9. The hexagon silhouette used the C library's `cos` and `sin`, which may differ in the last bit between systems; replaced with exact constants so "the same face on any computer" holds by construction.
