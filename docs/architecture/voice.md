# Voice meetings: architecture, dependencies, performance and limits

Version 3.0.0. This describes what exists, what does not, and why. Nothing here was measured on a live voice conversation, because no model is connected to Echo (see [Limits](#limits)).

## What a call is now

Every call has a **meeting**. The call screen is a Teams-style window: a tile per person (picture, name, title, speaking ring, microphone state, connection and current activity), a control bar, and a side panel with the call's own **Chat**, a collapsible live **Transcript**, and **People**.

| Need | Where it lives |
| --- | --- |
| Start a call from a Board Room, direct message or group chat; from an agent's profile (Voice Call) | `frontend/js/room.js`, `profile.js`, `call.js`; `backend/app/services/call_service.py` |
| Join, leave, invite agents (10 people at most), remove someone, end for everyone | `call_service.py` (`start`, `join`, `leave`, `invite`, `remove`, `end_for_all`) |
| Continuous speech recognition, live transcript | `frontend/js/voice.js` (browser SpeechRecognition) → `meeting_service.add_segment` |
| Speak an agent's reply, cut it off when a person talks | `voice.js` (browser speechSynthesis) ← `meeting_service.events`; `meeting_service.human_speaking` |
| Who may speak, when | `backend/app/voice/coordinator.py` |
| Meeting records, consent, notes, history, retention | `backend/app/services/meeting_service.py` |
| Provider interfaces | `backend/app/voice/providers.py`, `layers.py` |

## Two layers per agent

`backend/app/voice/layers.py` keeps an agent's intelligence in two independent parts.

- **Direct communication layer**: everything said aloud. It understands the discussion, writes short conversational sentences (streamed, so synthesis can start before the answer ends) and is told to stop at once when someone interrupts (`respond`, `cancel`).
- **Background intelligence layer**: work that supports the conversation without interrupting it: organizational knowledge, task status, research with authorized tools, recommendations, risks, proposed actions (`start`, `updates`, `cancel`). It runs while the agent speaks and is cancelled when obsolete.

Only four kinds of update may reach the voice: **progress**, **finding**, **action_summary**, **explanation** (`layers.speakable`). Reasoning, tool output and logs are never spoken. `meeting_service.agent_update` drops anything else before it reaches the coordinator, and every spoken line is cut to 400 characters.

Both layers are `NotConnected` today. A real runtime implements the two interfaces on the agent runtimes that already exist, and speaks through `meeting_service.agent_speak(meeting, agent, text, turn)`.

The intelligence model, the speech recognizer and the voice are three separate settings: the model on the agent's profile (`people.model_id`), the recognizer and synthesizer in `ECHO_ASR` / `ECHO_TTS`, the voice on the agent's voice profile. A test changes a voice and a model independently and checks that neither touches the other or the agent's responsibilities and abilities.

## The conversation coordinator

One coordinator per live meeting (`coordinator.py`) decides when agents listen, prepare and speak. It holds no audio and calls no model; the real-time layer feeds it events and carries out the actions it returns (`speak`, `cancel`, `wake`, `drop`).

| Rule | How |
| --- | --- |
| Only one agent speaks at a time | One `floor`. A response that is ready while someone speaks waits in a queue ordered by priority: named 100, coordinator 50, invited 30, volunteer 10. |
| A person interrupts: the agent stops at once | `start_speaking` returns a `cancel` with the speech's token, drops the queue and raises the turn number. |
| Nothing outdated is spoken | Every response carries the turn it was prepared for. A different turn is dropped as `stale`. |
| Agents are not woken for every statement | Woken only when named (full name or first name), or, for Claude Krish as coordinator, when a question or a "we/team/everyone" is put to the room. |
| Silence is allowed | An empty answer is dropped (`nothing to add`); a volunteer below relevance 0.7 is dropped. |
| No agent loops | After 2 agent turns in a row with no person between, further agent replies are dropped (`loop guard`). An agent never wakes itself. A person speaking resets the chain. |
| No repeats, no hogging | A near-copy of what was just said is dropped (a person asking again still gets it). A 6 second cooldown applies unless the agent is named. |

Claude Krish is the meeting coordinator when present (`config.MANAGER`).

`tests/unit/test_coordinator.py` simulates these cases event by event: naming, room questions, queues and priority, interruption, stale answers, loop prevention, repeats, cooldown, activity states, simultaneous speech.

## Activity states

`listening`, `preparing a response`, `speaking`, `working on a request`, `waiting`, `muted`, `disconnected`. An agent that has not joined is shown **Disconnected**, with "no model connected" when that is the reason. Background work is shown only as the state; its reasoning is never shown.

## Consent, transcripts, history

- **Audio is never recorded or stored.** There is no table or code for it. The screen says so.
- A **written transcript** is kept only while every person in the call has agreed (`meeting_consent`). Someone who joins later pauses it until they agree. The header shows On, Off, or who it is waiting for, and a red "Microphone on" indicator shows while a microphone is live.
- A transcript is read only by people who were in the meeting and were not removed from it. Anyone who may open the room can read its notes, but the topics drawn from the transcript only to people who were there. Removing someone sticks: they cannot rejoin, and lose the live transcript.
- Transcripts are removed `ECHO_TRANSCRIPT_DAYS` (default 30) after the meeting ends (`purge_expired`: at start-up and first in every worker cycle, independent of the mailbox). An expired transcript is not served even before it is swept. SQLite runs with `secure_delete` and the write-ahead log is truncated after a purge, so the removed words are overwritten, and a test searches the database file for them. Notes, decisions and tasks stay.
- Someone invited to a call gets the call's own chat and the meeting. They do not get the room's earlier conversation (tested).
- Agents hear only while a call is active, only from people in it, and only if they joined.
- **History**: each room has a Meetings tab: date, duration, participants, notes state, and "last time" decisions and open questions for resuming by text or another call. Only the notes carry over, never an earlier transcript.

## Notes and what may become an action

Notes list participants, topics (from the transcript if one exists), decisions, action items, proposed tasks, open questions and approvals waiting. Anyone in the meeting, agents included, can **propose** an item. It is only a proposal until a person confirms it. A confirmed action or task becomes a task only when a person presses Create Task. Notes cannot be finalized while anything is still proposed. Sensitive actions still need Krish's approval; being discussed in a meeting approves nothing. Notes are assembled from what was recorded, not written by a model; a connected model could add a narrative later.

## Dependencies

None were added. The browser provides speech recognition (Chrome and Safari) and speech synthesis (all major browsers). Chrome's recognition sends audio to Google's service; the Transcript panel says so. No paid service is used.

Microphone, camera and screen sharing need a secure page: `https`, or `http://127.0.0.1` on the computer that runs Echo. A plain `http://100.x.x.x` Tailscale address does not qualify, and the buttons say so. `tailscale serve` can provide https on the tailnet; not set up.

## Evaluated, not built

| Part | Choice for later | Why not now |
| --- | --- | --- |
| Group audio between several people | A self-hosted LiveKit server (open source WebRTC SFU) | Echo has one person today. LiveKit needs a server process, UDP ports and probably a TURN relay on the Windows host. Deciding that deserves its own approval. |
| Local speech recognition | whisper.cpp or faster-whisper | Needs a model download and a CPU or GPU budget on the host. |
| Local synthesis | Piper | Needs voice models; each voice has its own licence, to be checked before use. |
| Hosted voices | any licensed provider | Paid. Not used without approval. |

`providers.py` defines `AudioTransport`, `SpeechRecognizer`, `SpeechSynthesizer` and `AvatarRenderer`, and `providers.status()` reports which choice is active and whether it exists. `ECHO_ASR=local` today reports "local is not implemented".

## Future visual intelligence

`providers.ExpressionEvent` and `AvatarRenderer` are interfaces only: speaking start/end, viseme, expression, gaze. Nothing sends or renders them. Profile pictures and speaking indicators are used. No face generation, emotion model, video generation or animated avatar exists.

## Performance

| Measured | Result |
| --- | --- |
| Coordinator, one full turn (hear, propose, interrupt) | about 0.008 ms (2000 turns, `tests/unit/test_coordinator.py`) |
| Test suite | 248 integration, 25 coordinator, 9 launcher tests |

Not measured, because nothing answers: speech-to-first-word latency, recognition delay, synthesis start, model usage and voice cost. The instrumentation exists: `meeting_metrics` records `response_latency_ms`, `recognition_ms`, `synthesis_ms`, `model_tokens`, `voice_seconds`, and `GET /api/meetings/{id}/metrics` returns count, average, p95 and max, or says "Nothing has been measured". The target of a spoken answer within two seconds for a simple request is a target, not a result.

Efficiency choices already in place: interim recognition results, the agent's voice streams sentence by sentence, a person speaking cancels playback at once (also by detecting loud sound while an agent speaks), recognition is paused while an agent speaks so it does not hear itself, only named agents or the coordinator are woken, and an obsolete response is dropped before it is spoken.

## Limits

- **No model is connected**, so no agent joins, understands or answers. The call, its coordination and its records work; the agent side is placeholder.
- **Voices are not heard by other people**: one person per call. Several people at once needs the transport above.
- Browser recognition quality, accents and the voices offered depend on the browser and the computer.
- Barge-in by loudness can misfire without headphones; echo cancellation is requested from the browser but not guaranteed.
- A meeting's live state (coordinator queue, speech events) is in memory and is rebuilt from the call's participants after a restart; the records are in the database.
- Real audio, interruptions, connection failures and background completion could not be exercised with a live conversation in the build environment. Those paths are covered by simulation and by the records they produce.
