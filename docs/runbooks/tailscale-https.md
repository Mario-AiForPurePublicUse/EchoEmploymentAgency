# HTTPS over Tailscale, without exposing Echo

Version 4.1.0. Echo is private: reachable on the tailnet only, with a password. These steps give it an https name on the tailnet so a browser allows the microphone and installs the app. They are for you to run; Echo does not run them.

1. Start Echo on the computer's own address only: `./Echo.command start --supervise` (the default host is `127.0.0.1`). Do not use `--host 0.0.0.0`.
2. In a terminal on that computer: `tailscale serve --bg 8770`. Tailscale terminates TLS for `https://<machine>.<tailnet>.ts.net` and forwards to `127.0.0.1:8770`. (Check the command in `tailscale serve --help` for your version: its syntax has changed between releases.)
3. In `.env` (next to `Echo.command`): `ECHO_HTTPS=1` and `ECHO_ALLOWED_ORIGINS=https://<machine>.<tailnet>.ts.net`. The first makes the sign-in cookie `Secure`; Echo also believes `X-Forwarded-Proto: https` but only from this computer itself, so a client on the network cannot claim it. The second lets the page's own https address open the call WebSocket and send changes.
4. Check from another tailnet device: the https address opens, shows a padlock, you can sign in, and a call asks for the microphone.
5. **Confirm nothing is public:** `tailscale funnel status` must say Funnel is off. Never run `tailscale funnel`. `tailscale serve status` should list only this one mapping.

The sign-in cookie is `HttpOnly` and `SameSite=Strict`; state-changing requests from another origin are refused; WebSockets check the origin. None of that replaces keeping Echo off the public Internet.
