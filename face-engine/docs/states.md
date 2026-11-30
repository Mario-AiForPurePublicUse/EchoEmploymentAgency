# State mapping

`web/engine/states.js` (channels, precedence, poses) and `web/engine/echo-adapter.js` (Echo's vocabulary).

## Four channels

An employee's situation is four independent channels, plus one short acknowledgment. Each can change alone; none overwrites another.

| Channel | Values |
| --- | --- |
| `presence` | `online`, `offline` |
| `voice` | `idle`, `listening`, `speaking`, `muted`, `interrupted` |
| `text` | `idle`, `composing` |
| `exec` | `idle`, `working`, `waiting`, `approval`, `blocked`, `problem`, `done` |
| `positive` | true or false |

Voice, text and execution are Echo's own three channels. The face is mostly about the conversation; background work, a waiting approval or a problem shows as one small round mark in a corner of the face. Changing a face never starts or stops anything: setting channels only changes how a face is drawn. It calls no model, creates no task and changes no permission, and the engine has no code that could ([security](security.md)).

## Precedence (first match wins)

| Face state | When |
| --- | --- |
| `offline` | presence is offline (eyes closed, dimmed) |
| `speaking` | voice is speaking |
| `interrupted` | voice is interrupted (a short flinch; the manager returns it to listening after 900 ms) |
| `problem` | exec is `problem` or `blocked` |
| `approval` | exec is `approval` |
| `muted` | voice is muted |
| `listening` | voice is listening |
| `working` | exec is working |
| `waiting` | exec is waiting |
| `thinking` | text is composing |
| `positive` | `positive`, or exec is `done` (happy eyes and one small hop) |
| `idle` | otherwise |

Conversation wins the face because that is what people look at: an employee that is speaking while a problem waits is drawn speaking with the problem as a badge, and an employee that is listening while it works is drawn listening with a working badge.

## Badge (at most one)

The most important of these that is true: `problem`, `approval`, `muted`, `working`, `waiting`, `offline`, `thinking`. Speaking, listening, interrupted and positive have no badge: the face says it. A badge is a round mark 17 percent of the face wide (20 to 40 px) in the lower right corner, with a text alternative; it never covers the eyes.

## Echo's meeting activity

| Echo (`policy.ACTIVITY_STATES`) | Channel |
| --- | --- |
| `listening` | voice: listening |
| `preparing` | text: composing |
| `speaking` | voice: speaking |
| `working` | exec: working |
| `waiting` | exec: waiting |
| `muted` | voice: muted |
| `disconnected` | presence: offline |

A participant who left, declined or was removed is offline. **Whoever holds the speaking floor is speaking**, whatever their activity says, unless they are not in the call: the floor is the coordinator's decision, and the face only follows it. A word Echo may add later is refused by name rather than drawn as idle.

## What the renderer is given

| Face state | Renderer state |
| --- | --- |
| `idle`, `waiting` | the renderer's own `idle` and `waiting` |
| every other | an Echo pose (`echo-listening`, `echo-speaking`, `echo-thinking`, `echo-working`, `echo-approval`, `echo-muted`, `echo-interrupted`, `echo-offline`, `echo-positive`, `echo-problem`) |

The renderer's `thinking` and `blocked` replace the body with a mark, so Echo does not use them: a face keeps being the face while it thinks or has a problem. They and `working` and `done` can be tried on the Companion page under *Renderer's own states*; `done` celebrates with ribbons and is not used in calls. All six ran without error in a real browser.

An Echo pose is a function of the renderer's context that returns what differs from its resting pose (`ctx.rest()`: breathing, swaying, blinking, glancing). It uses only `lift`, `sx`, `sy`, `roll`, `pitch`, `gazeX`, `gazeY`, `blink`, `squintL`, `squintR`, which are the experimental `Pose` fields; they appear nowhere outside `states.js`, and `states.test.mjs` exercises each pose.

| Pose | Movement |
| --- | --- |
| listening | slow sway, a small steady glance |
| speaking | lifts, stretches and sways in proportion to the speech level; the eyes stay fully open |
| thinking | gaze up and to the left |
| working | gaze down, a small lean |
| approval | head tilted, gaze to the viewer |
| muted | eyes half narrowed, gaze lowered |
| interrupted | a quick pull back and look aside, over in half a second |
| offline | eyes closed, still |
| positive | happy eyes and one hop |
| problem | gaze down and aside, eyes unevenly narrowed |

Blinking, gaze wandering, eye-shape changes between states and the body's breathing come from the renderer; they were measured in a real browser (eye height fell from 23 px to 5 px in 7 of 70 samples; the eyes' position moved across 24 distinct places in 14 s).

**Reduced motion.** The renderer is given `reducedMotion`: the motion stops and the state shows in the eyes and the badge. Echo's own frame measuring stops too, so nothing of Echo asks for frames. Measured: 0 frame requests in 2 s.

These expressions are cues for what an employee is doing, not feelings. Nothing here suggests an employee experiences emotion.

## Speaking

The speaking pose reads a speech level, 0 to 1, from `speech.js`. The level comes from, in order of preference: an `AnalyserNode` on audio Echo is playing (the real loudness), the word boundaries of the browser's speech synthesis (a pulse per word), or a steady rhythm for as long as speech is known to be playing. Speech is identified by a **session** (a call, the Companion) and a **token** (one utterance); only the current token can move a face, and a late word, level or end from an interrupted or replaced utterance is ignored and counted. This is a level and a rhythm, not phoneme lip-sync. A mouth extension was considered and not built: the renderer has no mouth, adding one means changing it, and the speaking face is already readable without.

In a call the face follows the speech Echo's own pipeline plays (`call.js` calls the speech tracker where it already plays an agent's words); the engine never plays or generates a response. On the Companion page the page itself plays the audio, because there is no call.
