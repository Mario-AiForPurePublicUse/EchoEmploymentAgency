# Echo integration contract

How the Face Engine is wired into Echo, and what a future runtime must do to drive a face. The engine does not know what a meeting, a call or an approval is: Echo's words are translated at one place ([states](states.md)).

## Boundaries

| Piece | Where | Knows about |
| --- | --- | --- |
| Upstream renderer | `web/vendor/open-bot-avatar` | geometry, motion, canvas. Nothing of Echo. |
| Echo-owned provider interface | `web/engine/provider.js` | `{id, label, requires, available(), create(layer, request)}` and the instance it returns |
| Providers | `obavatar.js`, `static.js`, `audio2face` (unavailable) | their own library |
| Generator, checker, portrait | `backend/app/face/` | definitions only; no database |
| Identity storage and approval | `backend/app/services/face_service.py` | the database, Echo's approvals and activity log |
| State mapping | `states.js`, `echo-adapter.js` | channels; Echo's activity words |
| Lifecycle | `manager.js`, `governor.js` | modes, visibility, limits |
| Echo glue | `frontend/js/face.js`, `face-settings.js`, hooks in `call.js`, `profile.js`, `admin.js`, `state.js` | Echo's pages |
| Standalone page | `web/companion.*` | the engine and Echo's face API only |

There is no new authentication, scheduler, employee registry or conversation platform. Authorization is Echo's (`organization` capability and sign-in); employees come from Echo's employee records; calls are Echo's calls.

## The provider contract

```js
provider = { id, label, requires: { gpu: false }, available() -> {ok, reason}, create(layer, request) -> instance }
instance = { kind: "animated" | "static", look(state, mood), quality(q), destroy(), painted?() -> Promise }
request  = { identity, doc, state, mood, reducedMotion, allowMaterial, notice(record) }
```

`create` puts the face in `layer`, an empty element the manager owns, or throws. A provider that cannot run throws `ProviderUnavailable` with the reason. `destroy` must remove everything the instance made. `painted` settles when a picture is on screen. The renderer's experimental pose structures are used only inside `states.js`; the rest of Echo's code speaks in channels.

The manager treats any provider alike, so an instance that is a `<video>` element receiving an **encoded video track** would be a different provider kind. Faces here are **client-rendered**: each viewer's browser draws the face from the stored definition. No video track exists, nothing is encoded, streamed or recorded, and a viewer who does not run the engine sees the still portrait. A participant's real camera in a call (`#selfVideo`) is an actual video track and is unchanged by any of this.

## Using it from a page

```js
import { faceSlot, mountSlots, keepSlots, releaseSlots, holdSlots, setChannels, speech } from "./face.js";

html = faceSlot(personId, 180) || avatar(personId, "xl", false);      // an empty slot, or the usual picture for someone with no approved face
await mountSlots(root, id => channelsFor(id));                        // gives each new slot its face; sets what each is doing
keepSlots(root, () => { root.innerHTML = redraw(); });                // redraw without destroying the faces that are still wanted
holdSlots(root, true);                                                // this viewer's switch for these faces
releaseSlots(root);                                                   // the page is closing
```

`state.js` keeps `S.faces`, the approved faces (loaded with the people), and `avatar()` draws the **still portrait** wherever an employee's picture appears: messages, lists, the organization chart, chips. Only the call tiles, the profile drawer, the Visual Appearance preview and the Companion animate.

## Echo calls and the Board Room

`call.js` (the call opened from a room, including the Board Room):

| Need | How |
| --- | --- |
| employee identity, permanent profile | the tile shows the employee's face (`S.faces`); an employee with none keeps the picture or initials |
| meeting membership | tiles come from `call.participants`; one that left, declined or was removed is offline |
| active speaker, speaking-floor permission | `meet.speaker` is the floor holder; that face speaks. The coordinator decides who responds; a face only follows. Human speaking priority and the floor rules are unchanged: nothing the engine does can grant, take or request the floor |
| listening, muted, working, waiting | Echo's activity for the participant ([mapping](states.md#echos-meeting-activity)) |
| speech activity | `call.js` already plays an agent's words (`voice.js speak`) when the floor event arrives; it now also tells the engine the utterance began (with the floor token), each word boundary, and the end. The engine plays nothing |
| interruption | when you talk over an agent or the coordinator cancels the floor, the speech tracker is interrupted (a late event from the old utterance is ignored) and the face flinches and returns to listening |
| disconnection | an agent with no model connected is `disconnected`: eyes closed, dimmed, with the offline mark. That is what Echo says today |
| video on and off | the call's *Animated Faces* control holds or releases these faces on this page. Off shows the still portraits and destroys the renderers |
| static fallback | a face that cannot start shows the still portrait with the reason on record |
| leaving | the call screen releases every face it made at once |

A face event never causes another employee to respond and never reaches a model: the engine has no route to the coordinator, the API or storage.

**What is simulated.** No model is connected, so no real agent produces a floor event in this installation. The speech and floor paths were verified by driving the same functions `call.js` calls, in a real call screen, with stand-in events; the call itself, the tiles, the control and the release are real. The exact remaining dependency is a connected model runtime that emits floor events; the engine needs nothing else from it. The activity and floor values the mapping reads are the ones `meeting_service` already produces.

## Visual Appearance

*Administration, Employees, Manage* shows, under *Visual Appearance*: a live preview, the face's identity (family, colour, revision, who approved it), the twelve expressions to try, the provider, video, quality, reduced motion, material and automatic resource allocation choices, *Save Appearance*, *Check Integrity* (with *Repair* if something is wrong), *Request a New Face* with a reason, *Make the New Face* once a person has approved the request in Approvals, and the history. The preview follows each choice before it is saved and stops moving two minutes after the last touch. Only the *organization* capability sees or changes any of it.

## The Companion

`/face/companion.html?person=<id>`. A large face, the employee's name and job, what it is doing (a live region for screen readers), full screen, an animation switch, a text box, interrupt, a voice choice (synthetic tones, this browser's speech, or silent captions), a button that plays the synthetic audio test, every expression, the renderer's own states, and the optional local model.

- **Replies** are fixed rules (`companion-logic.js`): greetings, thanks, approval, a problem, work, who are you, questions, anything else. They are labelled as demonstration replies. The page keeps its conversation in the page only; it reads and writes no employee memory.
- **Synthetic audio** is made in the page from tones: one burst per word, its loudness and rhythm following the text. It needs no recording, voice or download. The face follows the real loudness of it through an `AnalyserNode`.
- **A local model** (Ollama, or an OpenAI-compatible server such as llama.cpp or LM Studio, which Gemma can run under) is used only if you give an address on this computer (`127.0.0.1` or `localhost`) and a model name and press *Use the Local Model*. Echo does not install, start or download one. Its answers are labelled demonstration intelligence, never as the employee; a failure shows the real stage and cause (could not reach, answered 4xx or 5xx with the body, no answer in 30 s, an answer without text) and is not replaced by a made-up reply.
- **Authorization.** The page is a static shell; what it shows comes from `/api/face/identities` and `/api/people`, which need the sign-in. A proposed face is visible only to the administrator. Not signed in, it says so.
- **Static fallback.** If the employee's settings, the viewer's switch, the tab or the computer say still, it shows the still portrait and says why.

## Deliberately not changed

Echo's navigation, layout and Teams-inspired look; authentication; the scheduler; the employee lifecycle (a face is not an employee: no employee was created or activated); memory; and the call infrastructure.
