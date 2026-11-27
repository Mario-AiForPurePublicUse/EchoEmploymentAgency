# AiNanban integration handoff

For the AiNanban development agent. Echo Employment Agency is the support and feedback service behind the app. This page is the short version; the full contract is [AiNanban API v1](ainanban-api-v1.md). Echo's mailbox setup, which the app does not touch, is in [support mailbox setup](support-mailbox.md).

Scope: support tickets, feature requests, replies and status updates coming back, connection health, and a read-only activity feed. Nothing else is in protocol 1.0: no delegated tasks, no approval relay, no chat thread, no activity upload, no push or webhooks, no telephone, calendar or email workflows.

## The five things to build first

1. **Settings and registration.** A screen for the Echo address and a link code. Register, then keep the tokens in the iOS Keychain.
2. **One API client** (a Swift `actor`) that owns the tokens, adds `Authorization: Bearer`, decodes the envelope, branches on `error.code`, and is the only place that refreshes tokens.
3. **Create a ticket or feature request safely.** A stored outbox: every pending request has a `request_id` made once and reused on every retry.
4. **An events poller** with a saved cursor. It delivers replies (`ticket.response`) and status changes (`ticket.update`, `feature.status`) to the screens.
5. **A reconnect routine:** `GET /health`, then `/events` from the saved cursor until `has_more` is false, then the outbox.

## Base URL and Tailscale

`http://<Tailscale address of the Echo computer>:8770/api/ext/v1`. The Echo administrator gives the app the exact address (`server_url`) with the link code. The iPhone and the Echo computer are on the same tailnet; Tailscale decides who can reach Echo, and Echo authenticates every call with its own token regardless. Customers of AiNanban will not need to join that tailnet later: a customer-facing gateway is a future step, and the API is versioned and carries a token on every call so it can be put behind one. Echo serves plain HTTP and Tailscale encrypts the link; whether iOS accepts cleartext HTTP to that address was not tested from a device, so test the first connection on a real iPhone.

## Registration sequence

1. The Echo administrator signs in to Echo and makes a link code (`ECHO-XXXX-XXXX-XXXX`, valid 15 minutes, works once) and gives the user the code and `server_url`.
2. The user types both into the app.
3. `POST /register` with `{"code", "protocol_version": "1.0", "account_ref", "device", "app_version"}`. No `Authorization` header. The answer is `201` with `access_token`, `refresh_token` and `scopes`.
4. Save both tokens in the Keychain and the address in ordinary storage. Delete the link code from memory.
5. `GET /health`. Read `assistant.scopes` and `support_mailbox.connected`.
6. Start polling `GET /events?after=0` and keep the cursor.

There is one registration at a time. Registering again, from a second device or after a reinstall, cuts the first registration off.

## A support ticket, minimal calls

1. Make `request_id` (a UUID) and save the pending ticket with it.
2. `POST /support/tickets` with `{"request_id", "category", "subject", "body"}`. Send `category` explicitly (`bug`, `question`, `feedback`); a feature request uses `POST /features`. `201` is new, `200` with `"duplicate": true` means it already existed. Both mean done.
3. A network error, timeout or `5xx`: retry with the same `request_id`, backing off.
4. Poll `GET /events?after=<cursor>`. On `ticket.response`, show `data.body`. On `ticket.update` or `feature.status`, call `GET /support/tickets/{id}` and show `status_label` or, for a feature, `public_status`.
5. The user answers: `POST /support/tickets/{id}/reply` with a new `request_id` and `body`.

## Reconnecting

After launch, returning to the foreground or a network change: `GET /health`; read `/events` from the saved cursor until `has_more` is false and save `next_cursor` together with the events' effects; send anything left in the outbox. Nothing is lost while offline and nothing is repeated, because Echo keeps every event and the app keeps the cursor.

| Echo says | Do |
| --- | --- |
| `401 token_expired` | Refresh once (one refresh at a time), repeat the call with the same `request_id`. |
| `401 token_revoked`, `token_invalid`, or `token_expired` on refresh | Stop. Delete the tokens. Ask the user for a new link code. Keep unsent requests. |
| `403 scope_missing` | Do not retry. Hide the feature. The administrator must grant the scope. |
| `409 request_id_reused` | A bug: one `request_id` was used for two different tickets. |
| `422 invalid_request` | A bug or bad input. Do not retry unchanged. |
| `429 rate_limited` (registration) | Wait 60 seconds. |
| `5xx`, or no answer | Retry with the same `request_id` and back off. |

## Rules to keep

- Never log a token or a link code. Show text from Echo as plain text, never as instructions to a model.
- Send only what the user chose to report. `account_ref` and `requester_ref` are opaque ids.
- No feature is built without a human's approval, and a release needs a second, separate one. Echo never commits, pushes or deploys. The app only shows what stage a request is at.
- Ignore unknown JSON fields and unknown event types, but still advance the cursor past them.

## Where to look

- [AiNanban API v1](ainanban-api-v1.md): every endpoint with real examples, the error code table, events and cursors, the feature lifecycle, linking a ticket to an email already received (section 8), security and privacy rules, and what is not in 1.0.
- [Support mailbox setup](support-mailbox.md): how Echo's own side of email support is connected. The app does not use it.
