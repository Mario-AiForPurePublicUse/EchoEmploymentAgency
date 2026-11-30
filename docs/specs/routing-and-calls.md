# Conversation routing, the speaking floor and calls

Version 4.1.0. Code: `backend/app/routing/router.py` (pure rules), `services/routing_service.py` (database state and permissions), `voice/coordinator.py` (speaking floor), `services/channel_service.py` (voice, text and execution controls). Tests: `tests/unit/test_routing.py`, `tests/unit/test_coordinator_floor.py`, `tests/unit/test_coordinator.py`, `tests/integration/test_workforce.py` (`Channels`).

No audio, no model and no real participant was used. Every behaviour below was checked with simulated people and a fake clock.

## Routing rules

`router.route(text, speaker, people, current=..., source=...)` returns a decision and calls nothing. Applied in order:

1. Audio that is not an authenticated person speaking (background sound, synthesized speech, an agent's own output) never routes.
2. A line is addressed to someone only if it speaks to them: an `@mention`; a name followed by a comma or colon at the start of a sentence or in a list of names ("Ana and Bo, ..."); a name closing the line after a comma; or the first word of a line that is a request or opens with hey, hi or hello. Mentioning someone does not address them: "I asked Bo yesterday", "tell Ana the plan", "Ola shipped it yesterday", "Thanks Claude for that", and in "Claude, Ola is blocked on your review" only Claude is addressed. Names include full name, first name, aliases and an agent's job title; people in the room are known too, so naming a colleague is not a question to the room.
3. A line addressed to one employee goes to that employee only.
4. A line addressed to several people, or to everyone ("Everyone, ...", "each of you, ...", or a group word opening a request or question), is answered in turn: the coordinator first, then the rest in a fixed order. The coordinator's floor keeps them one at a time. "Team lunch is at noon" and "Thanks team" are statements and wake no one.
5. A name that fits more than one person is not guessed: the decision is `clarify` with the candidates, and nobody is woken.
6. A follow-up (a question or request with no name) goes to whoever was being spoken to, until the speaker addresses someone else. The addressee is stored in `routing_state`, so a restart does not forget it.
7. A question or request to the room with nobody addressed goes to the meeting coordinator (the project manager). If the person addressed cannot hear, the coordinator takes it so it does not go unanswered.
8. A statement that is not a request wakes no one.

Each target carries separate rights: `hear`, `context` (receive the conversation's context), `speak`, and `act` (an instruction rather than a question may be acted on). Permissions live in `conversation_permissions`; an employee defaults to hear, context and speak without act. `routing_service.revoke` takes all four away; an employee with nothing is not routed to, and a Suspended or Retired one is not either.

Typed messages in a Board Room or a direct chat are for the other person by definition. Group chats use the rules above through `routing_service`; typed messages in a live call are routed by the meeting's own coordinator, the same one that hears speech, so a typed and a spoken line get the same answer and one follow-up state. A `clarify` result (two people could be meant) is returned to the screen and emitted as a meeting event; nobody is woken. The answer to `POST /api/channels/{id}/messages` includes `routing` (kind, recipients, reason, candidates). Only the recipients are told (`intelligence.NotConnected.on_message`).

### Conflicts with the earlier coordinator

The version 3 coordinator woke an agent whenever its name appeared anywhere, and woke only the coordinator for "everyone". Both contradict this brief, so the router decides now and three old expectations were changed on purpose (`test_coordinator.py`: "everyone" wakes all in turn; a mention is not an address). Agent-to-agent text is still guarded by the chain limit (two agent turns without a person), but delegation between employees is a structured, authenticated record (`delegation_service`), not free text.

## Speaking floor

`Coordinator` is in memory and driven by events (`hear`, `propose`, `finished`, `tick`, `disconnect`, `revoke`, `grant_speak`); it holds no audio.

- One agent speaks at a time. Priority: addressed, coordinator, invited or group, volunteer. A group request is ordered by the request.
- A person starting to speak cancels the speaker and clears the queue. Every prepared answer carries the turn it was prepared for; an older one is dropped. Every speech has a token, and `is_current(agent, token)` is false for cancelled or late audio, so it must not be played.
- A speaking lease (45 s) ends a turn that runs too long. A queued answer older than 20 s expires. The meeting calls `tick` each time its state is polled.
- `disconnect` cuts off the speaker and drops their queue; `reconnect` restores them; the meeting does both when someone leaves or rejoins the call. `revoke` does the same and refuses any later proposal; suspending or retiring an employee, or revoking their conversation permission (`POST /api/conversations/{id}/permissions/{person}/revoke`), calls it in every live meeting.
- An agent without `speak` (`PUT /api/conversations/{id}/permissions/{person}`) prepares an answer and asks (`request_permission`); `grant_speak` queues it only if it is still for the current turn. `grant_speak` has no screen or endpoint yet.
- Loop guard, cooldown, repeat suppression and the relevance threshold for volunteers are unchanged.

## Three channels per employee

Voice, text, and thinking and execution have separate queues (`jobs.channel`), flags (`employee_channels`) and controls: mute (voice), interrupt voice, cancel one task, pause or resume work, emergency stop (one employee or everyone). Each touches only its own channel; tests prove that interrupting voice leaves a running background job alive and finishing, that pausing work leaves text claimable, and that cancelling a task leaves a call connected. The Thinking channel shows job events (steps, tools in use, evidence, blockers), never private reasoning. See [execution-and-scheduling.md](execution-and-scheduling.md).

## Voice and speech providers

`backend/app/voice/providers.py` defines the interfaces (audio transport, speech recognizer, synthesizer, voice activity detector, turn detector, incremental recognizer, cancellable playback sink, avatar renderer) and `layers.py` the direct and background layers. The only implementations are deterministic stand-ins (`EnergyVad`, `SilenceTurnDetector`, `ScriptedRecognizer`, `RecordingSink`) that use no audio library and no model, so the rules can be tested: interim text grows word by word, a turn ends after a short silence if the sentence is finished, and once a speech token is cancelled the sink refuses every later chunk of it. Every real implementation is `NotConnected`. Tests: `tests/unit/test_voice_providers.py`. Voice settings per employee (provider, voice, language, speed, tone, style) are on the person and independent of the model. No paid service was connected and no model was downloaded. The existing Faster Whisper files are a candidate for local recognition, but offline transcription is not streaming: it would need chunked decoding and a measured first-text latency before it can drive a conversation. Not measured.

## Calls and group audio: evaluation

What exists: call and meeting state, consent, a live transcript from the browser's own speech recognition, speaking indicators, meeting chat, history and retention (`call_service`, `meeting_service`, `frontend/js/call.js`). There is no media server: people hear each other through nothing yet, because humans so far talk to agents, not to each other, and agents speak through the browser's speech synthesis.

Self-hosted LiveKit is the candidate for real group audio (up to 15 AI participants plus people, one track per participant). It would run on the owner's computer behind Tailscale. Requirements that HTTPS alone does not prove: UDP reachability for media (LiveKit's default single UDP port or a range), a TURN fallback on TCP 443 for networks that block UDP, a TLS certificate for the media host (Tailscale's `tailscale cert`), and firewall rules for the Mac or Windows PC on the tailnet. The checks to run, in order: signalling over WSS from a second tailnet device; an ICE connection that selects UDP; the same with UDP blocked, to see TURN take over; one synthetic publisher with a test tone and 15 synthetic subscribers, measuring CPU and packet loss. None of this was run, and nothing was installed: it needs the owner's approval and a second device.

Design rules for when it is built: authenticated human audio is transcribed once per authorized stream; synthesized agent audio is tagged and never fed back as human input (rule 1); agent-to-agent requests are structured delegations.

## Targets, not measurements

First-audio latency, interruption latency, transcription accuracy and multi-participant capacity have no measurements, because no recognizer, model or media server is connected. The unit test for the coordinator measures only the decision itself (about 0.02 ms for a full hear, propose and interrupt turn).

## Added in 4.1.0

Audio between people, media credentials, the speaking floor, per-person follow-up context, partial and synthesized transcripts, and an employee's words never waking another employee: see [media-and-floor.md](media-and-floor.md). The coordinator rule list above is unchanged except that rule 10 (an employee cannot invoke another by speaking its name) is now enforced for a spoken or typed name from an employee, not only through a loop guard.
