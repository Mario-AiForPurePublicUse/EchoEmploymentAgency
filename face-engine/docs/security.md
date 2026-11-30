# Security and privacy

## What is treated as untrusted

A character definition is data from a database, a network response, a backup or a test. It is **checked before anything draws it**, twice, by two checkers that both refuse rather than repair.

| Check | Server (`geometry.check`) | Browser (`identity.js`) |
| --- | --- | --- |
| fields | exactly `version`, `id`, `name`, `body.path`, `eyes.x/y/spacing/scale`; any other field refused (no colour, URL, markup, script or state in a definition) | exactly the same set; own properties only |
| version | 1 | 1 |
| path syntax | absolute `M L Q C Z` only, exact argument counts, decimals only | characters `M L Q C Z`, digits, space, point, minus only |
| complexity | at most 1,200 characters, 48 commands, 2 subpaths | at most 1,200 characters |
| coordinates | 0 to 100, body inside 8 to 92, minimum size and area | eyes 0 to 100 |
| eyes | scale 0.6 to 1.8, spacing 4 to 40 and wide enough for the scale, inside the body with margins, room to look around (strict) | the same ranges |
| colours | `#rrggbb` lower case, in the portrait and in the identity | `#rrggbb` lower case |
| name | 1 to 40 printable characters, no `<` or `>` | the same |
| material, depth | `flat`, `glass`, `fluffy`; whole number 0 to 14 | the same |
| provider, quality, video, reduced motion | fixed lists; anything else refused with the choices | n/a |

Malformed JSON, an over-long or over-complex path, a script or URL in a path, an invalid colour, an unknown field, an unknown material or provider, and a state identifier that is not one of Echo's are each refused, with the reason, by a test. A definition the browser refuses is not drawn and raises `The face for <id> was refused: <reasons>`.

Echo's checker is at least as strict as the renderer's own `validateAvatar`; a test gives the real vendored code the generated and mutated definitions and fails if Echo accepts one the renderer refuses.

**No arbitrary markup.** The portrait is built from numbers and two validated colours; the browser builds it with `createElementNS` and `setAttribute` and parses no markup. The portrait route serves `image/svg+xml` with `X-Content-Type-Options: nosniff` and `Content-Security-Policy: default-src 'none'; style-src 'none'; sandbox`. The engine contains no `innerHTML`, `insertAdjacentHTML` or `document.write` (a test scans for them). The renderer's three `innerHTML` writes are in modes Echo never selects (see [upstream](upstream.md)).

**State identifiers and custom states.** The only code that decides how a face moves is `createPoses` in `states.js`: application code, shipped with Echo. A state is chosen by a fixed name from `resolve()`, looked up among the table's **own** entries (a name such as `__proto__` or `constructor` is refused; a test found this and it is fixed). Nothing stored, received from a model or sent by an employee can supply a function: a definition with a `state` or `pose` field is refused as an unknown field. Echo's meeting activity is mapped through a fixed table and an unknown word is refused.

## Authorization

Existing Echo authorization, nothing new: every `/api/face/...` route needs the sign-in (a missing one is 401); changing, approving, replacing, repairing, reading history or reading a proposed face needs the *organization* capability; and every write also requires the actor to be a **person**, so an AI employee cannot change its own face or anyone else's. A replacement needs an approval bound to the employee and the revision, used once. Tailscale reachability is not authorization: the page and the API ask for the sign-in whatever network they arrive on. Nothing is exposed publicly by this change, and nothing here uses Funnel.

An approved face is visible to anyone signed in, like a name. A proposed face, its seed, its history and its settings are not, and the portrait and identity routes answer 404 for them to a colleague.

## What the engine can and cannot reach

The browser engine has no network code, no storage, no camera or microphone, no workers and no code that runs text: a test scans every engine file for `fetch`, `XMLHttpRequest`, `WebSocket`, `sendBeacon`, `getUserMedia`, `mediaDevices`, `localStorage`, `sessionStorage`, `indexedDB`, cookies, `eval`, `new Function`, `importScripts` and service workers, and for an import from outside its own folder and the vendored renderer, or any address of another site. It needs no private employee memory, customer record, company document, personal file or Git credential, and is given none: it receives an identity record (the face and how it is shown) and channel values. Echo's glue is the only code that talks to the API, and only to read faces and, from Visual Appearance, to change them as above.

Setting channels cannot call a model, create a task, change a permission or touch the floor: the engine has no route to any of those. Interrupting a face does not cancel background work, because it is not connected to it.

## Privacy and local operation

- **No external requests.** Everything is bundled and served by Echo. A page load of the Companion made 40 requests, all to Echo's own origin (checked in the browser's resource list); no CDN, telemetry, editor, gallery or sharing is used. The Companion is served with `default-src 'self'; script-src 'self'; connect-src 'self' http://127.0.0.1:* http://localhost:*; object-src 'none'; base-uri 'none'; frame-ancestors 'self'`, with no `unsafe-eval` and no inline script.
- **No camera, microphone or recording.** Simple facial animation needs none and the engine never asks. Audio the Companion makes is played, analysed for its loudness and discarded; nothing is recorded, stored or sent. In a call, nothing changes about how your microphone is handled.
- **Local model.** Used only if a person types an address on this computer. The page refuses anything else (another host, an address with a password, a non-web scheme), and the content security policy would block it anyway. The address and model name are kept in this browser's local storage for convenience; no conversation is kept.
- **Companion's own storage.** The chosen employee, voice, animation setting and local-model address, in this browser only, never required.

## Activity and audit

Every change is a line in the append-only appearance history (who, when, why, the face it replaced, the fingerprint) and in Echo's activity log (`subject_type = face`); approvals go through the existing approval log and decision log.
