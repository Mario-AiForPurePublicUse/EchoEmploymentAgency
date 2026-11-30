# Rendering lifecycle and resource management

`web/engine/manager.js`, `governor.js`. One manager per page (`createFaces()`), which decides for each face whether anything is drawn, and moves it between modes as things change.

## Modes

| Mode | What exists |
| --- | --- |
| `animated` | the renderer is running for this face; a canvas (and, for glass or fluffy, a share of one WebGL context) |
| `static` | the still portrait only: one SVG built from DOM calls. No canvas, no loop, no context, no listener, no timer |
| `none` | nothing: the employee's provider is Disabled |

Leaving `animated` **destroys** the renderer (the renderer's own `destroy()`), removes its layer and stops asking for frames. It does not hide a canvas.

## What decides the mode

A face is **animated** only if all of these hold, and the faces that qualify are ranked and the top ones, up to the limit, are animated:

- the employee's settings allow it (provider is Open Bot Avatar, quality is not Static, video is not Off);
- the viewer has not turned video off on this page, and has not held this face;
- it is on screen (an `IntersectionObserver`), with a grace of 1.5 s after it leaves so scrolling to and fro does not rebuild it;
- the tab is visible (a tab hidden for 15 s gives its renderers up and takes them back when shown);
- an explicit preview has been touched within the last two minutes;
- under Power Efficient quality, the employee is speaking or spoke within 4 s (the Companion is exempt).

Ranking: the speaker first, then anyone who spoke in the last 4 s, then by role (companion, preview, profile, tile), then size; a face that is already animated gets a small bonus so a tie does not swap two faces back and forth. This follows the priorities in the brief: the active speaker, then the other visible participants, then decoration.

## The limit and its hysteresis

`governor.js`, with no browser in it so a fake clock tests it. The number of faces that may be animated at once starts at what the tier and the computer allow: Standard 4, Enhanced 8, Power Efficient 2, Static 0, and Automatic by the computer (6 with 8 or more cores and 8 GB or more, 4 with 4 or more cores, otherwise 2). Echo measures how long frames take (one sampler, running only while something is being drawn, and not for faces under reduced motion) and moves the limit **one step at a time**:

| | Threshold | Must hold for |
| --- | --- | --- |
| down one | smoothed frame time above 26 ms | 2.5 s |
| up one | smoothed frame time below 19 ms | 8 s |
| after any change | wait | 4 s |

Between 19 and 26 ms nothing moves, however long. A test drives this with a fake clock and shows no change in the dead band and a recovery by one step only after the long quick spell. The limit changes how many faces are animated, never which face an employee has: a face that falls back is the same portrait.

The glass and fluffy materials are drawn for at most two faces at a time (they share one context); the rest draw flat. A face on Standard or Power Efficient quality always draws flat.

## A face changing mode

- **Still to animated.** The still portrait is put up at once (the renderer is loaded the first time, which is about 30 files) and **stays until the animated face has painted a picture**. The renderer reports when it has: a canvas in the layer holding a non-transparent pixel (an 8 by 8 copy, once per frame). The glass and fluffy finishes create their canvas first and fill it seconds later, which is why a canvas alone is not enough. If it never comes, the still stays for up to 10 s and then the old layer goes anyway. Measured: no moment with an empty place for flat, glass or fluffy.
- **Animated to still, or to nothing.** The renderer is destroyed at once, before the still is made.
- **A request made and then superseded** (a face disposed while its renderer was loading, or its mode changed again) destroys what it makes when it arrives; nothing is left behind. Each request has a number and only the latest counts.
- **The renderer cannot start.** The face shows the still portrait, `data-face-error` is set on its element with `provider.create(open-bot-avatar): <the real reason>`, and the failure stays in `manager.errors()` and the console. It is not retried in a loop.

## Previews, viewers, sessions

- **Explicit previews** (the settings screen) animate for two minutes after the last interaction and then show the still portrait, with a message; touching them starts them again.
- **A viewer's choices are local.** The viewer's animation switch, a call's "Animated Faces" control (held per face, not page-wide) and a hidden tab change only that viewer's page. Another viewer's page, the employee's stored settings and other faces are untouched. Two views of one employee on one page are two faces that look the same and are destroyed on their own.
- **Employee video preference** (stored, Visual Appearance), **meeting video state** (the call's control) and **viewer visibility** (on screen, tab visible) are three separate inputs to the decision above.
- **Abandoned sessions.** The manager looks every 5 s for faces whose element has left the page and destroys them; a call screen closing, a profile drawer closing and the settings card closing release theirs at once. A tab that closes takes everything with it.
- **Leaks.** One hundred attach-and-dispose cycles left no canvas, handle, sampler or WebGL context (measured; the Node suite counts every create against every destroy). The manager adds no listener of its own to a face's element and removes its observers on dispose.

## Pointer tracking

Off for every face (`followPointer: false`), so the renderer attaches no pointer listeners.

## Echo's resource scheduler

Client-rendered faces use only the viewer's own processor and graphics chip. They are not jobs: they take no lease, claim no device and appear nowhere in Echo's resource registry, and nothing the Face Engine does competes with the scheduler. A provider that would need Echo's resources says so in `requires` (Audio2Face: `{gpu: "nvidia"}`) and would be placed by the existing scheduler like any GPU job: see [future providers](future-gpu.md). Visual quality never depends on an employee's rank or permissions.
