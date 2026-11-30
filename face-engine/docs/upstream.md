# Upstream: Open Bot Avatar

## What is bundled

| | |
| --- | --- |
| Project | Open Bot Avatar, package `open-bot-avatar` |
| Source | https://github.com/DominikScholz/open-bot-avatar |
| Version | 0.5.2 |
| Revision | `e10afe49d46da8ffcc6545f5d6e8ba1de4ea8c5d` ("chore: version packages (#45)", 2026-11-26) |
| Licence | MIT, Copyright (c) 2026 Dominik Scholz. The notice is in `web/vendor/open-bot-avatar/LICENSE` and is shipped with the files, as the licence requires. |
| What is in Echo | the 37 built `.js` files of `packages/core/dist` (364,684 bytes), nothing else: no TypeScript source, no type files, no source maps, no editor, no gallery, no site, no example characters |
| Local modifications | **none.** Every file is byte-identical to the build. `scripts/verify-vendor.mjs` proves it against `SHA256SUMS`, and `tests/unit/test_face.py` does the same. |

`.gitattributes` marks `face-engine/web/vendor/**` as `-text`, so no checkout on any system rewrites a line ending in it.

## What was verified against the source

The research summary named version 0.5.2, an MIT licence, JSON definitions, SVG geometry, Canvas rendering, optional CSS 3D rendering and no runtime dependencies. Each was checked in the pinned source:

- `packages/core/package.json`: version 0.5.2, `"license": "MIT"`, `"description": "... No dependencies."`, no `dependencies` key. `devDependencies` of the monorepo (TypeScript, Vitest, jsdom, Changesets, `@types/node`) are build and test tools and are not shipped.
- Definition contract v1 (`docs/avatar-contract.md`, `src/validate.ts`): `version: 1`, a lowercase slug `id`, a `name`, **one filled path** in a 0 to 100 box, and `eyes` as `x`, `y`, `spacing`, `scale`. Geometry only; colour, volume, view, gaze, blinking and motion belong to the renderer.
- Interfaces, as built: `validateAvatar(definition)` returns `{ok, errors|value}`; `mountAvatar(host, options)` returns `{update(partial), destroy()}`; `renderAvatarSvg`, `avatarFrame`, `computePose`, `createAnimator`, `getExample` exist. Options include `state`, `mood`, `color`, `eyeColor`, `depth`, `material`, `followPointer`, `lookAt`, `reducedMotion`, `still`, `renderer`, `label`.
- States: `idle`, `thinking`, `working`, `waiting`, `blocked`, `done`; moods `neutral`, `happy`. `thinking` and `blocked` replace the body with a mark. A host's own state is `{id, pose(ctx)}`, **experimental**: its `Pose` fields may be renamed in a minor release.
- One shared animation loop for every live avatar; it sleeps when nothing needs frames, pauses while the document is hidden, and stops drawing an avatar that scrolls out of view.
- Materials `fluffy` and `glass` use WebGL2 and fall back to flat. Importing them does not create a context.
- The built files contain no `fetch`, `XMLHttpRequest`, `WebSocket`, `sendBeacon`, `localStorage`, `sessionStorage`, `indexedDB`, `eval`, `new Function`, cookie use, camera or microphone access. The only `innerHTML` writes (`dom/mount.js`, three sites) belong to the CSS 3D scene renderer and the `still` option, from the renderer's own serializer. Echo uses neither: it never passes `still` and never selects the `scene` renderer, and it checks every definition and colour before the renderer sees one.
- Pointer tracking is off: Echo passes `followPointer: false`.

## Build and test results

Run on this Mac (Node 26.13.1; the project requires 22.18 or later), in a folder outside the repository, with install scripts disabled (the lockfile has none):

| Step | Result |
| --- | --- |
| clone at the pinned revision | `e10afe4` |
| `npx pnpm@12.16.1 install --frozen-lockfile --ignore-scripts` | succeeded (the pinned pnpm; pnpm 9 cannot read the project's lockfile) |
| upstream tests (`vitest run`) | **220 passed** |
| `typecheck` | passed |
| `build` (plain `tsc`) | passed; 37 `.js` files in `packages/core/dist` |

**Build time versus run time.** Building needs Node 22.18 or later, pnpm 12.16.1 and TypeScript. Running does not: the browser loads the built files as static ES modules from Echo. Echo never runs Node.

## Rebuilding

See [install](install.md#rebuilding-the-vendored-renderer). A rebuild is an upgrade: it needs a new pinned revision, new hashes, a new compatibility check of the custom states, and an entry in the [changelog](../CHANGELOG.md).

## Materials

Evaluated on the renderer as bundled, in a real browser on one Mac. WebGL2 was present. The renderer opens one shared WebGL context for all glass faces (the benchmark with four glass faces opened two contexts: one capability probe by Echo and one shared).

| Material | What it looks like | Cost and behaviour seen | Decision |
| --- | --- | --- | --- |
| flat | the body colour, with implied volume | 0.2 to 0.6 ms of main-thread time per frame; first picture 12 ms after mounting in the best run, about half a second when the window was throttled | **default**; the only material the generator assigns |
| glass | a pale translucent body; the employee's colour mostly disappears into a grey-lavender tint | needs WebGL2; first picture about 1 s on this Mac; frame cost similar to flat | allowed per employee, for large views; weakens recognition by colour in small tiles |
| fluffy | a furry body in the employee's colour; the eyes become oval cut-outs | needs WebGL2; first picture took seconds (shaders and mesh); frame cost similar | allowed per employee; keeps the colour but slower to appear |

Echo imports a material only for a face that asks for one and only where WebGL2 exists (one capability probe, released at once). At most two material faces are drawn at a time; the rest are drawn flat. Without WebGL2 the flat material is used and the reason is recorded (`webgl2_unavailable`). A material change is recorded in the face's history and does not change the face. Glass is used for characters only; nothing in Echo's own interface uses it.

## Not adopted

The upstream editor, the public gallery, the model-assisted JSON generator and the example characters were not imported. The model-assisted generator may be evaluated later as an optional capability; employee onboarding never needs it.
