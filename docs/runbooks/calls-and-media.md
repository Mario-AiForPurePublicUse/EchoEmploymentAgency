# Calls and media: what to validate, and how, before relying on them

Version 4.1.0. Nothing here was run by Echo or by the people who built it: it needs a second device, your network and, for a media server, a computer to run it. Echo does not deploy or expose anything.

## Today: direct audio

Two people on the same tailnet (or the same network) connect directly. Open Echo on two devices over `https://<your-machine>.<tailnet>.ts.net` (see [tailscale-https.md](tailscale-https.md); a browser allows the microphone only on https or on the computer's own address), sign in as two different people, start a call in a group both belong to, join, switch the microphone on. Each side should hear the other. If it does not, Administration, Access says whether the `websockets` package is installed; the call screen shows "Reconnecting call audio" or "Call audio is off" with the reason.

What works without a relay: both on one network, or both on one tailnet (Tailscale gives direct paths in most cases and relays through its own DERP servers when it cannot). What needs a relay: two networks with strict NATs and no tailnet.

## Validating each layer

| Layer | Check | What passing looks like |
| --- | --- | --- |
| Signalling | Browser developer tools, Network, WS: `/api/calls/<id>/signal` | Status 101; a `welcome` message; `offer` and `answer` messages when someone joins |
| Certificates | Open Echo over https from a phone | No warning; the padlock; `wss://` in the WS URL |
| ICE | In the page console: `await (await fetch('/api/calls/<id>/ice')).json()` | Lists STUN or TURN servers if configured; `note` says whether a relay exists |
| UDP | Both devices on the tailnet: `tailscale ping <other>` | `pong ... via <ip>:<port>` (direct) rather than `via DERP` |
| TURN (if you run one) | `turnutils_uclient -u user -w pass <host>` (from coturn's tools) with a credential from `/api/calls/<id>/ice` | Allocation succeeds. Open UDP 3478 and the relay range (default 49152-65535) on the firewall for that host only |
| Firewall | `nc -vzu <host> 3478` from the other network | Connection reported open (UDP checks are indicative only) |
| Media server | LiveKit's own `lk` CLI (`lk room join`) against your server with a token from `/api/calls/<id>/media` | Joins the room `echo-call-<id>`; publishing is refused for a person Echo says may not publish |

Do not expose a media server or a TURN relay to the public Internet unless you have decided to, set a firewall rule for it, and rotate `ECHO_TURN_SECRET`. Never use Tailscale Funnel for Echo.

## Evaluating a media server (not done)

LiveKit (open source, self-hosted) fits because Echo already issues its access tokens and can revoke by administration calls; it needs a server process, a TURN/TLS setup and ports. A hosted LiveKit would be a paid service and needs your approval. For up to about ten people the browser mesh is simpler and needs nothing deployed; its cost is upload bandwidth that grows with the number of people. Decide on measured need, after the direct path has been tried with real people.

## Settings

`ECHO_ALLOWED_ORIGINS` (extra https addresses allowed to open the socket), `ECHO_HTTPS=1`, `ECHO_STUN_URLS`, `ECHO_TURN_URLS` with `ECHO_TURN_SECRET` (coturn's `use-auth-secret` scheme; credentials are made per person and last an hour), `ECHO_LIVEKIT_URL`, `ECHO_LIVEKIT_API_KEY`, `ECHO_LIVEKIT_API_SECRET`.
