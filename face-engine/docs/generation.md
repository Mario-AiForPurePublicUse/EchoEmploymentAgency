# Character generation

`backend/app/face/generator.py`. Generator revision **`echo-face-gen/1`**.

A character is made from curated parts, not from unrestricted random geometry, with no model and no network. Python only; the same code runs on a Mac and on Windows.

## Inputs and determinism

- **Seed:** the employee's permanent identifier (`EMP-xxxxxxxx`) for a first face, and `EMP-xxxxxxxx|face-N` for the Nth replacement. The name is never used, so renaming an employee changes nothing.
- **Nonce:** attempt number, from 0. An attempt can be refused (see below); the next one is tried.
- **Random numbers:** SHA-256 of `echo-face-v1|<seed>|<nonce>` gives a 64-bit state for **SplitMix64**. Not Python's `random`. The sequence is pinned by a test against the published SplitMix64 outputs.
- **Arithmetic:** only integer operations, IEEE 754 addition, multiplication and division, and the correctly rounded square root. No `cos`, `sin` or other C-library function whose last bit differs between systems (hexagon corners are exact constants). A test pins one golden face (`golden-seed`, nonce 0) by the hash of its definition.

The same seed and nonce therefore give the same character on every computer. The stored result is what is used afterwards; the seed and nonce exist so a damaged record can be proved equal and rebuilt ([identity](identity.md#recovery)).

## What is made

| Part | How |
| --- | --- |
| Silhouette | one of 11 families: pebble, egg, bean, cushion (rounded square), capsule, bucket, nut (hexagon), house, shield, droplet, dome. Each is a parametric shape that is always one closed outline of cubic and quadratic curves; its parameters are drawn from ranges that keep it recognizable (a pebble is 54 to 72 units wide, an egg 30 to 36 units tall above its middle, and so on). |
| Eyes | position inside the family's face band (a droplet's face sits in its round part, a house's below its roof), scale 0.95 to 1.4 (0.8 to 1.0 after 40 failed placements), spacing at least the minimum the renderer allows and at least 20 to 32 percent of the body's width. Up to 60 placements are tried until the strict check passes. |
| Body colour | one of 16 curated colours (Tangerine, Cobalt, Meadow, Amber, Violet, Rose, Lagoon, Cherry, Sky, Lime, Plum, Coral, Mint, Sunflower, Indigo, Clay). |
| Eye colour | from 5 dark inks and 2 light inks, among those with a contrast of at least 3:1 against the body (the WCAG bar for large graphics). Every palette colour has at least one. |
| Depth | 4 to 8 (the renderer's natural depth is 6). |
| Material | `flat`. The generator never assigns glass or fluffy; a person chooses those. |

## The checks

Every character passes `geometry.check(definition, strict=True)` before it can be stored:

- exactly the contract's fields: `version`, `id`, `name`, `body.path`, `eyes.x/y/spacing/scale`; anything else is refused;
- the path uses only absolute `M L Q C Z` with exactly the right number of numbers, at most 1,200 characters, 48 commands and 2 subpaths, starts with `M`, ends with `Z`, every coordinate inside 0 to 100, the body inside 8 to 92, at least 40 by 14 units and 600 square units;
- both eyes sit inside the body with a margin of 1.2 units, and, in strict mode, keep a clearance of 4.5 units and can look left, right, up and down with at least 60 percent of their reach, so a face never looks cramped or has its pupils leave the body when it glances;
- Echo's checker is at least as strict as the renderer's own `validateAvatar`, shown by a test that runs both on generated and mutated definitions.

About 6 percent of first attempts fail the strict check; the generator moves to the next nonce.

## Telling employees apart

A face's **signature** is `family | eye scale | eye spacing | colour name`. `generate(seed, taken)` picks the first attempt that is valid and not identical to any face in use, as unlike them as the crowd allows, in tiers:

| Tier | Accepted when | Reached |
| --- | --- | --- |
| 1 | the silhouette differs, or the body colour is at least 25 apart (CIE76 colour difference) from every face of the same silhouette | roughly the first 100 employees |
| 2 | the colour is at least 16 apart | roughly up to 150 |
| 3 | the colour is at least 9 apart | roughly up to 176 (every silhouette in every colour) |
| 4 | the signature is unique | beyond that: the same silhouette and colour, but different eyes |

Measured with the generator alone over 220 faces: all 220 signatures distinct, 171 distinct silhouette-and-colour pairs, slowest single creation 0.8 s ([performance](performance.md)). A face that is replaced must also differ from the one it replaces. Two employees never share a signature: the database refuses a second row with one (`UNIQUE`).

## Portrait

`portrait.py` draws the neutral portrait from the stored definition: the body path filled with the body colour, two rounded rectangles in the eye colour, in a 100 by 100 viewBox, 388 bytes. Only numbers and two `#rrggbb` colours go in; a bad colour or definition raises and no image is made. The browser draws the same portrait itself from the same numbers ([static provider](integration.md)), and the server serves it as an image for places that cannot run script.
