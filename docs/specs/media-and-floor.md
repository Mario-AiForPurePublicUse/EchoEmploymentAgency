# Calls: audio between people, media credentials and the speaking floor

Version 4.1.0. Code: `backend/app/api/routes/signalling.py`, `services/media_service.py`, `services/meeting_service.py` (floor), `voice/coordinator.py`, `frontend/js/rtc.js`, `frontend/js/call.js`. Tests: `tests/integration/test_calls_media.py`, `tests/unit/test_routing_speakers.py`. Evaluation of a media server, TURN and the firewall: [../runbooks/calls-and-media.md](../runbooks/calls-and-media.md).

## Two ways audio can travel

1. **Browser to browser (WebRTC mesh), the default.** People in a call connect directly and encrypted. Echo carries only the signalling over a WebSocket (`/api/calls/{id}/signal`): offers, answers and network candidates. The audio never passes through Echo. Fine for a handful of people; each person sends one copy to each other person.
2. **A LiveKit server** for larger calls, when `ECHO_LIVEKIT_URL`, `ECHO_LIVEKIT_API_KEY` and `ECHO_LIVEKIT_API_SECRET` are set. Echo never touches the audio; it decides who may join and speak with a signed access token and administration calls. **No LiveKit server is deployed and none was contacted.** Tokens were verified for content and signature only; a real server accepting them is unverified.

An AI employee is not connected by WebRTC: its voice is played from its profile on each person's own device, and nothing is spoken unless the coordinator allows it.

## The signalling socket

Checked at connection and every second after: the `Origin` header must be this server's own address or one in `ECHO_ALLOWED_ORIGINS` (a page on another site cannot open it with the visitor's cookie; a connection with no origin is refused); the sign-in cookie must be valid; the person must have joined a call that is still running; `to` must be another joined person; `from` is set by the server, never read from the message. A message over 16 KB or more than 40 a second closes the connection. A person who leaves, is removed, signs out or is suspended has the socket closed within about a second, and the others are told. Nothing is stored.

## Media credentials

A token is for one room (`echo-call-<id>`) and one person, valid for five minutes, and decided by the backend: subscribing is for everyone in the call; publishing audio is for a person in the call who is not muted by a moderator, and for an agent only while it holds the floor in the generation the token was made for and is Active; data messages and metadata updates are never allowed. Each is recorded in `media_grants`. Leaving, removal, suspension, the end of the call, losing the floor and the emergency stop revoke it (and, with a LiveKit server, remove the participant or switch off publishing there). A media server that cannot be reached when a revocation is sent is recorded with its real error; the grants are revoked in Echo regardless.

## The speaking floor

One AI voice at a time; a person who starts to speak cuts it off at once; an expiring lease (45 s) takes the floor back; a generation number changes every time the floor changes hands, so audio buffered for an earlier turn is refused (`is_current`). A moderator (the person who started the call, or an administrator) can: see who has the floor, who is queued and who asked; grant or revoke an agent's right to speak (a prepared answer waits for permission and goes in when it is granted); invite an agent to contribute; interrupt the speaker and everything queued; clear requests; mute, unmute or remove a participant (a moderator's mute cannot be undone by the person). Anyone in the call can ask for the floor. Hear, context, speak and act stay separate rights per conversation.

## Who is spoken to (routing)

Rules in `routing/router.py`, tested in `tests/unit/test_routing.py` and `test_routing_speakers.py`. In 4.1.0: each person keeps their own follow-up context (one person talking to an employee does not redirect another person's follow-up); a partial transcript or a line marked `synthesized` is never stored or routed; an employee's words never wake another employee (only a person's words or a structured invitation do); a name that fits two people asks who is meant; background sound and synthesized speech never trigger anyone.

## Verified, simulated, blocked

| Claim | State |
| --- | --- |
| Floor rules, routing, credentials, revocation | Integration-tested |
| Real WebRTC audio between two authenticated browser clients through a real server, with reconnect and live revocation | Verified once, manually, on one Mac, with synthetic tones (recorded in the audit); not an automated test |
| Audio on separate physical devices, over a NAT or a relay, with a microphone | **Not verified** |
| LiveKit accepting these tokens; TURN; certificates; firewall | **Blocked**: needs a server and the owner's approval |
| Speech recognition and synthesis through real providers; an AI voice answering | **Blocked**: no model is connected |
| Stopping obsolete audio within 300 ms of an interruption | Server side 0.2 ms; the browser fetches events every 800 ms, so a person can wait up to that long. Not met end to end |
