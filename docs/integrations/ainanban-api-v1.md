# AiNanban API, protocol 1.0

The contract between Echo Employment Agency and AiNanban for customer support and feedback. It is written for the AiNanban development agent and is checked against the running code: every request and response below was produced by driving the real Echo app (see [Where the examples come from](#where-the-examples-come-from)).

Related: [integration handoff](ainanban-handoff.md) (what to build first) and [support mailbox setup](support-mailbox.md) (Echo's side of email support).

## Contents

1. [Purpose and scope](#1-purpose-and-scope)
2. [Conventions and the envelope](#2-conventions-and-the-envelope)
3. [Versioning](#3-versioning)
4. [Authentication](#4-authentication)
5. [Endpoints at a glance](#5-endpoints-at-a-glance)
6. [Endpoint reference](#6-endpoint-reference)
7. [Idempotency](#7-idempotency)
8. [Linking a ticket to an email already received](#8-linking-a-ticket-to-an-email-already-received)
9. [Events: how Echo tells the app things](#9-events-how-echo-tells-the-app-things)
10. [Tickets: categories, statuses, and what the app is shown](#10-tickets-categories-statuses-and-what-the-app-is-shown)
11. [Feature requests](#11-feature-requests)
12. [Activity feed](#12-activity-feed)
13. [Error codes](#13-error-codes)
14. [Security and privacy](#14-security-and-privacy)
15. [Reliability guidance](#15-reliability-guidance)
16. [Swift integration checklist](#16-swift-integration-checklist)
17. [What is not in version 1.0](#17-what-is-not-in-version-10)

## 1. Purpose and scope

AiNanban is a native iPhone personal AI secretary. Its integration with Echo is limited to customer support and feedback:

- registration and authentication of the app with Echo;
- support tickets (bug, question, feedback) and replies to them;
- feature requests, and following where each one stands;
- replies and status updates coming back to the app;
- a connection health check;
- a read-only activity feed of the support work Echo did for this app.

Nothing else is exposed. See [section 17](#17-what-is-not-in-version-10) for what is deliberately absent.

Network and authentication. Tailscale is the initial private network between the iPhone and the computer that runs Echo. It decides who can reach the server and nothing more: Echo authenticates every call itself with a bearer token, and never accepts the browser sign-in cookie on these routes. Each call is authenticated by its own token and depends on no earlier connection or cookie. That property is what allows a customer-facing gateway to be put in front of the same API later, so customers never need to join the company's Tailscale network. No such gateway exists in version 1.0.

## 2. Conventions and the envelope

**Base URL.** `http://<host>:<port>/api/ext/v1`. Echo listens on port `8770` unless `ECHO_PORT` says otherwise. On the tailnet, `<host>` is the Tailscale address of the computer running Echo (started with `scripts/start.sh --host tailscale`). The administrator may set `ECHO_PUBLIC_URL`; the link-code answer returns it (or the address the administrator's browser used) as `server_url`. Echo itself speaks plain HTTP; Tailscale encrypts the link between devices.

**Format.** JSON in both directions, UTF-8, `Content-Type: application/json` on requests with a body. Timestamps are UTC with one-second resolution: `2026-11-27T18:24:59Z`. Ticket ids look like `SUP-0001`. In a URL path Echo also accepts `sup-1` and `1` for the same ticket, and always answers with the canonical `SUP-0001`.

**Success.**

```json
{"ok": true, "data": { ... }, "protocol_version": "1.0", "server_time": "2026-11-27T18:24:59Z"}
```

**Error.**

```json
{"ok": false, "error": {"code": "scope_missing", "message": "plain English", "scope": "features:write"}, "protocol_version": "1.0"}
```

`error.code` is stable and is what the app branches on. `error.message` is plain English for logs and for people; its wording may be improved without a version change. Validation messages (`invalid_request`) have the form `<Field>: <reason>`. `scope_missing` adds a `scope` field. An error answer has no `server_time`.

**Answers that are not enveloped.** An unknown path answers `404` with `{"detail":"Not Found"}` and a wrong method answers `405` with `{"detail":"Method Not Allowed"}`. A server fault answers `5xx` and is not guaranteed to be JSON. Treat any answer that does not decode as the envelope as a failure that is safe to retry (see [section 15](#15-reliability-guidance)).

**Order in which Echo checks a request.** (1) The shape of the request: missing or malformed fields, field lengths, the `request_id` pattern, query parameter types. This comes before authentication, so a malformed request with no token answers `422 invalid_request`, not `401`. (2) The bearer token. (3) For ticket creation, `category` is validated. (4) The scope. (5) Ticket ownership (`not_found`) and idempotency (`request_id_reused`).

## 3. Versioning

- The protocol version is the string `"1.0"`. The major version is also in the path: `/api/ext/v1`.
- **At registration** the app sends `protocol_version` in the request body. Echo accepts any value that starts with `1.` (`"1.0"`, `"1.3"`). Anything else answers `426 protocol_unsupported`, and the link code is not used up. Echo stores the version with the registration.
- **In every answer** (success and error, enveloped) Echo returns its own `protocol_version`. There is no per-request version header. The app compares the answer's version with the one it supports; on a different major version it stops calling Echo and asks the user to update the app.
- **Breaking** (needs a new major version and a new path prefix, `/api/ext/v2`): removing or renaming an endpoint, a field, an event type, an error code or a scope; changing the type or meaning of a field; making an optional request field required; tightening a length limit; changing the authentication flow; changing the HTTP status or error code returned for an existing condition.
- **Not breaking** (minor version, `1.x`): adding endpoints, optional request fields, response fields, event types, error codes, scopes, categories, statuses, feature stages or audit kinds.
- **What the app must tolerate** so that a minor version does not break it: ignore unknown JSON fields; skip an unknown event `type` but still advance the cursor past it; for an unknown error `code`, act on the HTTP status (`4xx` other than `429`: do not retry unchanged; `429` and `5xx`: retry later); show `status_label` instead of mapping `status` strings it does not know.

These are the rules this document commits to. The code enforces only the `1.` prefix check at registration.

## 4. Authentication

### 4.1 The link code (made by the Echo administrator)

The Echo administrator signs in to Echo in a browser and makes a one-time link code for the `ainanban` assistant. This is an administrator call, not part of the app's API.

**Request**

```http
POST /api/assistants/ainanban/link-code
Cookie: echo_session=<administrator's session>
Content-Type: application/json

{}
```

**Response: 200 OK**

```json
{
  "code": "ECHO-79TN-7JFD-STUB",
  "expires_at": "2026-11-27T18:51:15Z",
  "scopes": ["health:read", "support:read", "support:write", "features:write", "activity:read"],
  "server_url": "http://100.101.102.103:8770"
}
```

- The code has the form `ECHO-XXXX-XXXX-XXXX`, using the letters A to Z except I, L and O, and the digits 2 to 9.
- It expires in 15 minutes (`expires_at`) and works once. Making a new code voids any earlier unused one.
- It is shown once. Echo keeps only its hash.
- `scopes` in the request is optional. Left out, the code carries the scopes the assistant currently has. The code's scopes become the scopes of the registration.
- `server_url` is the address the app should call. (The host in the example is a placeholder.)

The administrator gives the code and `server_url` to the user of the app. The app needs a screen to enter both.

### 4.2 Registration

`POST /api/ext/v1/register`. No `Authorization` header.

| Field | Type | Required | Limits | Notes |
| --- | --- | --- | --- | --- |
| `code` | string | yes | 1 to 64 characters | Trimmed and upper-cased by Echo, so case does not matter. |
| `protocol_version` | string | yes | 1 to 10 characters | `"1.0"`. See [section 3](#3-versioning). |
| `account_ref` | string | no | up to 120 | The app's own opaque identifier for the user account it serves. Not an email address or a name. |
| `device` | string | no | up to 120 | For example `iPhone 17 Pro`. Shown to the administrator. |
| `app_version` | string | no | up to 40 | Shown to the administrator. |

**Request**

```http
POST /api/ext/v1/register
Content-Type: application/json

{
  "code": "ECHO-VXAJ-G77K-URPT",
  "account_ref": "acct-7f3a91",
  "device": "iPhone 17 Pro",
  "app_version": "0.1.0",
  "protocol_version": "1.0"
}
```

**Response: 201 Created**

```json
{
  "ok": true,
  "data": {
    "assistant_id": "ainanban",
    "protocol_version": "1.0",
    "access_token": "eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
    "refresh_token": "ert_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
    "token_type": "Bearer",
    "expires_in": 3600,
    "refresh_expires_in": 2592000,
    "scopes": ["health:read", "support:read", "support:write", "features:write", "activity:read"]
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

| Answer field | Meaning |
| --- | --- |
| `assistant_id` | Always `ainanban`. |
| `protocol_version` | Echo's protocol version. |
| `access_token` | `eat_` followed by 43 characters. Use it as `Authorization: Bearer <token>`. |
| `refresh_token` | `ert_` followed by 43 characters. Only for `POST /token/refresh`. |
| `token_type` | `Bearer`. |
| `expires_in` | Access token lifetime in seconds: `3600`. |
| `refresh_expires_in` | Refresh token lifetime in seconds: `2592000` (30 days). |
| `scopes` | What this registration may do. |

There is one assistant record, `ainanban`, so there is **one registration at a time**. Registering from a second device or a reinstalled copy cuts the first one off (its calls answer `token_revoked`). Every ticket belongs to that one record; the users of the app are told apart only by the `requester_ref` the app puts on a ticket.

What Echo does on a successful registration: marks the code used; **revokes every credential the assistant had before** (registering again replaces the previous registration); sets the assistant to linked with the code's scopes; records `account_ref`, `device`, `app_version` and `protocol_version`; writes a `connection` record to the [activity feed](#12-activity-feed).

Echo checks in this order: rate limit, unknown code (`registration_code_invalid`), used code (`registration_code_used`), expired code (`registration_code_expired`), protocol (`protocol_unsupported`). Only an unknown code counts toward the rate limit.

Reusing a code:

```text
POST /api/ext/v1/register  ->  401 Unauthorized
{"ok": false, "error": {"code": "registration_code_used", "message": "That code has already been used, or was replaced. Ask the Echo administrator for a new one."}, "protocol_version": "1.0"}
```

An expired code:

```text
POST /api/ext/v1/register  ->  401 Unauthorized
{"ok": false, "error": {"code": "registration_code_expired", "message": "That code expired. Codes last 15 minutes. Ask the Echo administrator for a new one."}, "protocol_version": "1.0"}
```

A protocol version Echo does not speak (the code is not used up):

```text
POST /api/ext/v1/register  ->  426 Upgrade Required
{"ok": false, "error": {"code": "protocol_unsupported", "message": "This Echo speaks protocol 1.0. Version 2.0 is not supported."}, "protocol_version": "1.0"}
```

### 4.3 Tokens

| | Access token | Refresh token |
| --- | --- | --- |
| Prefix | `eat_` | `ert_` |
| Lifetime | 60 minutes from issue (not extended by use) | 30 days from issue |
| Sent in | `Authorization: Bearer <token>` (the scheme is case-insensitive) | the body of `POST /token/refresh` |
| Stored by Echo | SHA-256 hash only | SHA-256 hash only |

Both are random and carry no data. Echo never stores a token or a code in clear text.

### 4.4 Refresh, rotation and reuse detection

`POST /api/ext/v1/token/refresh` with `{"refresh_token": "..."}`. No `Authorization` header.

**Request**

```http
POST /api/ext/v1/token/refresh
Content-Type: application/json

{"refresh_token": "ert_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"}
```

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {
    "assistant_id": "ainanban",
    "access_token": "eat_yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy",
    "refresh_token": "ert_yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy",
    "token_type": "Bearer",
    "expires_in": 3600,
    "refresh_expires_in": 2592000,
    "scopes": ["health:read", "support:read", "support:write", "features:write", "activity:read"]
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:16Z"
}
```

- The refresh token you present is used up at once. You get a new access token and a new refresh token, in the same registration family. Each refresh issues a fresh 30-day refresh token, so an app that refreshes at least once every 30 days never has to register again.
- The old access token is not revoked by a refresh. It simply expires on its own schedule.
- The new pair's scopes are the presented token's scopes, limited to what the administrator currently grants.
- **Reuse detection.** Presenting a refresh token that was already used (or revoked) answers `401 token_revoked`, and **every token of that registration, access and refresh, is revoked**, because reuse means the token may have been copied. Echo writes an `error` record to the activity feed. The app must register again with a new code. A refresh also ends the access token it replaces. If instead the Echo administrator revoked access, a refresh answers `401 token_revoked` with the message `The Echo administrator revoked this assistant's access. Register again with a new code.` and no reuse record is written.

Presenting the refresh token a second time:

```text
POST /api/ext/v1/token/refresh  ->  401 Unauthorized
{"ok": false, "error": {"code": "token_revoked", "message": "That refresh token was already used or revoked. All its credentials were revoked. Register again with a new code."}, "protocol_version": "1.0"}
```

After that, the access token of the same registration:

```text
GET /api/ext/v1/health  ->  401 Unauthorized
{"ok": false, "error": {"code": "token_revoked", "message": "That access token was revoked. Register again with a new code."}, "protocol_version": "1.0"}
```

- A refresh token past its 30 days answers `401 token_expired`. An unknown one answers `401 token_invalid`.

A refresh token past its lifetime:

```text
POST /api/ext/v1/token/refresh  ->  401 Unauthorized
{"ok": false, "error": {"code": "token_expired", "message": "That refresh token expired. Register again with a new code."}, "protocol_version": "1.0"}
```

Consequences for the app: refresh is not idempotent, so refresh from one place only and never concurrently (see [section 15](#15-reliability-guidance)); save the new pair in the Keychain before using it.

### 4.5 Scopes

A scope is a permission the administrator grants to the assistant. Every call is checked against the scopes of the token **and** the scopes the administrator currently grants. Exactly what each scope allows:

| Scope | Allows |
| --- | --- |
| `health:read` | `GET /health` |
| `support:read` | `GET /support/tickets`, `GET /support/tickets/{ref}`, `GET /events` |
| `support:write` | `POST /support/tickets` when the ticket's category is `bug`, `question` or `feedback`; `POST /support/tickets/{ref}/reply` |
| `features:write` | `POST /features`; `POST /support/tickets` when the ticket's category is `feature_request` |
| `activity:read` | `GET /activity` |
| none | `POST /register` and `POST /token/refresh` (open); `POST /token/revoke` (any valid access token) |

Details that matter:

- The category that decides the scope is the one in the request. Naming `feature_request` needs `features:write`. When `category` is left out, Echo picks one from the text, and if the text reads like a feature request but the token has no `features:write`, the ticket is filed as `feedback` instead (a person can recategorize it). It is never refused for a guess. Send `category` explicitly when it matters.
- `features:write` does not let the app read anything. Following a feature request needs `support:read` (the ticket and the events).
- A new registration carries the scopes of its link code, which default to all five.
- **Narrowing applies immediately to tokens already issued.** Effective scopes are the token's scopes limited to what the administrator grants now, so the next call after a narrowing fails with `scope_missing`. Restoring the scope restores the access.
- **Widening does not enlarge a token already issued.** A token keeps the scopes it was issued with. To gain a scope, the administrator makes a new link code and the app registers again.

The administrator narrowed the assistant to `health:read` after the token was issued with all five scopes:

```text
POST /api/ext/v1/support/tickets  ->  403 Forbidden
{"ok": false, "error": {"code": "scope_missing", "message": "This credential does not have the scope support:write. Ask the Echo administrator to grant it.", "scope": "support:write"}, "protocol_version": "1.0"}
```

A token issued by a link code that carried only `health:read`, after the administrator widened the assistant to all five scopes (still refused):

```text
POST /api/ext/v1/support/tickets  ->  403 Forbidden
{"ok": false, "error": {"code": "scope_missing", "message": "This credential does not have the scope support:write. Ask the Echo administrator to grant it.", "scope": "support:write"}, "protocol_version": "1.0"}
```

### 4.6 Revocation

| Cause | Effect | What the app sees |
| --- | --- | --- |
| The administrator revokes the assistant | Every token stops at once, unused link codes are void, the assistant is marked revoked | `401 token_revoked` on every call, including `POST /token/refresh`. Register again with a new code. |
| The app signs out (`POST /token/revoke`) | Every token of that registration stops; the assistant stays linked on Echo's side | `401 token_revoked` afterwards |
| A refresh token is reused | Every token of that registration stops | `401 token_revoked` |
| The app registers again | Every earlier credential stops | `401 token_revoked` for the old registration |

**Request**

```http
POST /api/ext/v1/token/revoke
Authorization: Bearer eat_zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz
```

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {"revoked": true},
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:16Z"
}
```

The next call after signing out:

```text
GET /api/ext/v1/health  ->  401 Unauthorized
{"ok": false, "error": {"code": "token_revoked", "message": "That access token was revoked. Register again with a new code."}, "protocol_version": "1.0"}
```

### 4.7 Rate limiting

Only `POST /register` is rate limited. After 5 wrong codes (codes Echo does not recognise) from one client address within 60 seconds, further registration attempts from that address answer `429 rate_limited` for the rest of the window, **including attempts with a correct code**. The counter is held in memory and is cleared when Echo restarts. Used and expired codes do not count as wrong.

The sixth attempt after five wrong codes:

```text
POST /api/ext/v1/register  ->  429 Too Many Requests
{"ok": false, "error": {"code": "rate_limited", "message": "Too many wrong codes from this address. Wait a minute and try again."}, "protocol_version": "1.0"}
```

There is no rate limit on the other endpoints.

### 4.8 Connection state shown to the administrator

Every call that completes successfully updates the assistant's last-seen time, and so does registration. Echo's administrator sees `online` (heard from within 90 seconds), `idle` (within 15 minutes) or `offline`. The app does nothing special to maintain this. A poll of `/events` or `/health` at least every 90 seconds keeps it `online`.

## 5. Endpoints at a glance

All paths are under `/api/ext/v1`.

| Method | Path | Authentication | Scope | Purpose |
| --- | --- | --- | --- | --- |
| `POST` | `/register` | link code in body | none | Exchange a link code for tokens. |
| `POST` | `/token/refresh` | refresh token in body | none | Swap a refresh token for a new pair. |
| `POST` | `/token/revoke` | access token | none | Sign out: end this registration. |
| `GET` | `/health` | access token | `health:read` | Connection check; what this token may do; whether email support is connected. |
| `POST` | `/support/tickets` | access token | `support:write`, or `features:write` for a feature request | Create a ticket. |
| `POST` | `/features` | access token | `features:write` | Create a feature request. |
| `GET` | `/support/tickets` | access token | `support:read` | List this app's tickets. Optional `?status=`. |
| `GET` | `/support/tickets/{ref}` | access token | `support:read` | One ticket with its messages. |
| `POST` | `/support/tickets/{ref}/reply` | access token | `support:write` | Add a message to a ticket. |
| `GET` | `/events` | access token | `support:read` | Replies and status changes, from a cursor. `?after=&limit=`. |
| `GET` | `/activity` | access token | `activity:read` | Read-only audit records for this app. `?after=&kind=&limit=`. |

## 6. Endpoint reference

Examples are real answers. Tokens are replaced by placeholders of the real length.

### 6.1 `POST /token/revoke`

No body. Ends the registration the presented access token belongs to. See [4.6](#46-revocation).

### 6.2 `GET /health`

Needs `health:read`. The call to make first after any reconnection.

**Request**

```http
GET /api/ext/v1/health
Authorization: Bearer eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {
    "status": "ok",
    "assistant": {
      "id": "ainanban",
      "scopes": ["health:read", "support:read", "support:write", "features:write", "activity:read"]
    },
    "support_mailbox": {"connected": false}
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

| Field | Meaning |
| --- | --- |
| `status` | `"ok"`. |
| `assistant.id` | `ainanban`. |
| `assistant.scopes` | What this token may do right now (token scopes limited to what the administrator grants). Use it to enable or hide features in the app. |
| `support_mailbox.connected` | Whether Echo's support mailbox is connected. `false` does not affect the API: tickets, replies and events work the same. It only means email support is not live. |

When the mailbox is connected, Echo asks the mailbox provider live while answering, so `/health` takes longer and can report `false` if the provider is unreachable.

### 6.3 `POST /support/tickets`

Needs `support:write` (or `features:write` for a feature request).

| Field | Type | Required | Limits | Notes |
| --- | --- | --- | --- | --- |
| `request_id` | string | yes | 8 to 100 characters of `A-Z a-z 0-9 - _ : .` | Makes the call idempotent. See [section 7](#7-idempotency). |
| `subject` | string | yes | 1 to 200 characters after trimming | |
| `body` | string | yes | 1 to 8000 characters after trimming | What the user is reporting. |
| `category` | string | no | `bug`, `question`, `feedback`, `feature_request` | Left out, Echo guesses from the words used. The answer shows what it chose. |
| `external_message_id` | string | no | up to 300 | Joins an email Echo already received. Needs `requester_ref` set to the address that email came from. See [section 8](#8-linking-a-ticket-to-an-email-already-received). |
| `requester_ref` | string | no | up to 120 | An opaque reference to the end user. Staff see it as the requester; it is never returned to the app. |

**Request**

```http
POST /api/ext/v1/support/tickets
Authorization: Bearer eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
Content-Type: application/json

{
  "request_id": "tkt-7c1d4e9a02b3",
  "subject": "App crashes when I open the calendar",
  "body": "Every time I open the calendar tab the app closes and I see an error. It started after the last update."
}
```

**Response: 201 Created**

```json
{
  "ok": true,
  "data": {
    "ticket": {
      "id": "SUP-0001",
      "category": "bug",
      "subject": "App crashes when I open the calendar",
      "status": "open",
      "status_label": "Open",
      "feature_stage": null,
      "public_status": "",
      "created_at": "2026-11-27T18:36:15Z",
      "updated_at": "2026-11-27T18:36:15Z",
      "messages": [
        {
          "from": "you",
          "at": "2026-11-27T18:36:15Z",
          "body": "Every time I open the calendar tab the app closes and I see an error. It started after the last update."
        }
      ]
    },
    "duplicate": false
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

`201` with `"duplicate": false` for a new ticket. Sending the same `request_id` again answers `200` with `"duplicate": true` and the same ticket (current state, including any later messages):

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {
    "ticket": {
      "id": "SUP-0001",
      "category": "bug",
      "subject": "App crashes when I open the calendar",
      "status": "open",
      "status_label": "Open",
      "feature_stage": null,
      "public_status": "",
      "created_at": "2026-11-27T18:36:15Z",
      "updated_at": "2026-11-27T18:36:15Z",
      "messages": [
        {
          "from": "you",
          "at": "2026-11-27T18:36:15Z",
          "body": "Every time I open the calendar tab the app closes and I see an error. It started after the last update."
        }
      ]
    },
    "duplicate": true
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

The same `request_id` with a different `subject` or `body` answers `409 request_id_reused`:

```text
POST /api/ext/v1/support/tickets  ->  409 Conflict
{"ok": false, "error": {"code": "request_id_reused", "message": "That request_id was already used for a different ticket. Use a new request_id for a new request."}, "protocol_version": "1.0"}
```

**The ticket object** (the same shape everywhere):

| Field | Meaning |
| --- | --- |
| `id` | `SUP-0001`. |
| `category` | `bug`, `question`, `feedback` or `feature_request`. |
| `subject` | As sent. |
| `status`, `status_label` | See [section 10](#10-tickets-categories-statuses-and-what-the-app-is-shown). Show the label. |
| `feature_stage` | `null` unless the ticket is a feature request. See [section 11](#11-feature-requests). |
| `public_status` | The sentence to show the user for a feature request; `""` otherwise. |
| `created_at`, `updated_at` | UTC timestamps. |
| `messages` | Oldest first: `{"from": "you" \| "support", "at": "...", "body": "..."}`. |

### 6.4 `POST /features`

Needs `features:write`. Same body as `POST /support/tickets`; any `category` in the body is ignored and the ticket is always a `feature_request` with `feature_stage` `submitted`. Same answers and the same idempotency rules.

**Request**

```http
POST /api/ext/v1/features
Authorization: Bearer eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
Content-Type: application/json

{
  "request_id": "feat-3d6a9b17e5c2",
  "subject": "Show my day on the home screen",
  "body": "Please add a home screen widget that shows my next three calendar events. It would be great to see my day without opening the app."
}
```

**Response: 201 Created**

```json
{
  "ok": true,
  "data": {
    "ticket": {
      "id": "SUP-0003",
      "category": "feature_request",
      "subject": "Show my day on the home screen",
      "status": "open",
      "status_label": "Open",
      "feature_stage": "submitted",
      "public_status": "We have your request.",
      "created_at": "2026-11-27T18:36:15Z",
      "updated_at": "2026-11-27T18:36:15Z",
      "messages": [
        {
          "from": "you",
          "at": "2026-11-27T18:36:15Z",
          "body": "Please add a home screen widget that shows my next three calendar events. It would be great to see my day without opening the app."
        }
      ]
    },
    "duplicate": false
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

Nothing is built because of this call. See [section 11](#11-feature-requests).

### 6.5 `GET /support/tickets`

Needs `support:read`. Returns every ticket this app has created or linked, most recently updated first, each with all its messages. There is no pagination in 1.0. The optional `status` query parameter filters by exact status value; an unknown value returns an empty list, not an error.

**Request**

```http
GET /api/ext/v1/support/tickets
Authorization: Bearer eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {
    "tickets": [
      {
        "id": "SUP-0001",
        "category": "bug",
        "subject": "App crashes when I open the calendar",
        "status": "open",
        "status_label": "Open",
        "feature_stage": null,
        "public_status": "",
        "created_at": "2026-11-27T18:36:15Z",
        "updated_at": "2026-11-27T18:36:15Z",
        "messages": [
          {
            "from": "you",
            "at": "2026-11-27T18:36:15Z",
            "body": "Every time I open the calendar tab the app closes and I see an error. It started after the last update."
          },
          {
            "from": "you",
            "at": "2026-11-27T18:36:15Z",
            "body": "It also happens on the notes tab since this morning."
          }
        ]
      },
      {
        "id": "SUP-0002",
        "category": "question",
        "subject": "How do I move my notes to a new phone?",
        "status": "open",
        "status_label": "Open",
        "feature_stage": null,
        "public_status": "",
        "created_at": "2026-11-27T18:36:15Z",
        "updated_at": "2026-11-27T18:36:15Z",
        "messages": [
          {
            "from": "you",
            "at": "2026-11-27T18:36:15Z",
            "body": "I am getting a new phone next week. Where do I find the export option?"
          }
        ]
      }
    ]
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

### 6.6 `GET /support/tickets/{ref}`

Needs `support:read`. `{ref}` is `SUP-0001`, `sup-1` or `1`.

**Request**

```http
GET /api/ext/v1/support/tickets/SUP-0001
Authorization: Bearer eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {
    "ticket": {
      "id": "SUP-0001",
      "category": "bug",
      "subject": "App crashes when I open the calendar",
      "status": "waiting_on_customer",
      "status_label": "Waiting on Customer",
      "feature_stage": null,
      "public_status": "",
      "created_at": "2026-11-27T18:36:15Z",
      "updated_at": "2026-11-27T18:36:15Z",
      "messages": [
        {
          "from": "you",
          "at": "2026-11-27T18:36:15Z",
          "body": "Every time I open the calendar tab the app closes and I see an error. It started after the last update."
        },
        {
          "from": "you",
          "at": "2026-11-27T18:36:15Z",
          "body": "It also happens on the notes tab since this morning."
        },
        {
          "from": "support",
          "at": "2026-11-27T18:36:15Z",
          "body": "Thank you for the details. We have reproduced the crash on the calendar tab and a fix is being prepared. Which iOS version are you on?"
        }
      ]
    }
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

A ticket that does not exist, a malformed `{ref}`, and a ticket that belongs to another assistant all answer the same `404 not_found` with the same body, so the existence of other tickets is not revealed:

```text
GET /api/ext/v1/support/tickets/SUP-9999  ->  404 Not Found
{"ok": false, "error": {"code": "not_found", "message": "There is no such ticket for this assistant."}, "protocol_version": "1.0"}
```

### 6.7 `POST /support/tickets/{ref}/reply`

Needs `support:write`.

| Field | Type | Required | Limits |
| --- | --- | --- | --- |
| `request_id` | string | yes | 8 to 100 characters of `A-Z a-z 0-9 - _ : .` |
| `body` | string | yes | 1 to 8000 characters after trimming |

**Request**

```http
POST /api/ext/v1/support/tickets/SUP-0001/reply
Authorization: Bearer eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
Content-Type: application/json

{
  "request_id": "rep-91a3c7d5e802",
  "body": "It also happens on the notes tab since this morning."
}
```

**Response: 201 Created**

```json
{
  "ok": true,
  "data": {
    "ticket": {
      "id": "SUP-0001",
      "category": "bug",
      "subject": "App crashes when I open the calendar",
      "status": "open",
      "status_label": "Open",
      "feature_stage": null,
      "public_status": "",
      "created_at": "2026-11-27T18:36:15Z",
      "updated_at": "2026-11-27T18:36:15Z",
      "messages": [
        {
          "from": "you",
          "at": "2026-11-27T18:36:15Z",
          "body": "Every time I open the calendar tab the app closes and I see an error. It started after the last update."
        },
        {
          "from": "you",
          "at": "2026-11-27T18:36:15Z",
          "body": "It also happens on the notes tab since this morning."
        }
      ]
    },
    "duplicate": false
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

`201` with `"duplicate": false` for a new message, `200` with `"duplicate": true` when the `request_id` was seen before. The message is added as `from: "you"`, the ticket is marked unread for staff, and a ticket that was `waiting_on_customer` or `resolved` becomes `open` again. A `closed` ticket stays `closed`. No event is created for the app's own reply.

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {
    "ticket": {
      "id": "SUP-0001",
      "category": "bug",
      "subject": "App crashes when I open the calendar",
      "status": "open",
      "status_label": "Open",
      "feature_stage": null,
      "public_status": "",
      "created_at": "2026-11-27T18:36:15Z",
      "updated_at": "2026-11-27T18:36:15Z",
      "messages": [
        {
          "from": "you",
          "at": "2026-11-27T18:36:15Z",
          "body": "Every time I open the calendar tab the app closes and I see an error. It started after the last update."
        },
        {
          "from": "you",
          "at": "2026-11-27T18:36:15Z",
          "body": "It also happens on the notes tab since this morning."
        }
      ]
    },
    "duplicate": true
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

### 6.8 `GET /events`

See [section 9](#9-events-how-echo-tells-the-app-things).

### 6.9 `GET /activity`

See [section 12](#12-activity-feed).

## 7. Idempotency

Every call that creates something (`POST /support/tickets`, `POST /features`, `POST /support/tickets/{ref}/reply`) carries a `request_id`. It lets the app resend a call after a dropped connection without creating a second ticket or message.

Rules:

1. `request_id` is 8 to 100 characters of letters, digits and `- _ : .`. Anything else answers `422 invalid_request`. A UUID without braces is a good choice.
2. **Create the `request_id` once per user action, store it with the pending request, and reuse it on every retry.** Never generate a new one for a retry.
3. Echo keeps every `request_id` it has accepted; none expires. There is one namespace per assistant, shared by the ticket calls and the reply call.
4. Same `request_id` and the same `subject` and `body` on a ticket call: `200`, `"duplicate": true`, the existing ticket. Nothing is created.
5. Same `request_id` with a different `subject` or `body` on a ticket call: `409 request_id_reused`. The comparison covers `subject` and `body` only, after trimming.
6. On the reply call a repeated `request_id` with the same ticket and the same body is a duplicate: `200`, `"duplicate": true`, and nothing is added. The same `request_id` with a different body, or on a different ticket, answers `409 request_id_reused`. Never reuse a `request_id` for a different message.
7. Do not send the same `request_id` from two requests at the same time. Wait for the first to finish. Echo checks for an existing `request_id` before it stores a new one and does not handle two identical requests in flight together: the database refuses the second row, and that request can fail with a plain `5xx`. Resending the `request_id` afterwards returns the stored result.

## 8. Linking a ticket to an email already received

If the same issue was already emailed to Echo's support mailbox, the app can attach to that ticket instead of creating a second one. The app passes the email's `Message-ID` header value in `external_message_id` and the address the email came from in `requester_ref`, on `POST /support/tickets`. Both must match what Echo stored; if they do not (or the email does not exist), nothing is linked and a normal new ticket is made, with the same answer in either case, so the app cannot use this to find out what mail Echo holds.

**Request**

```http
POST /api/ext/v1/support/tickets
Authorization: Bearer eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
Content-Type: application/json

{
  "request_id": "tkt-5a7c1e93b6d0",
  "subject": "Notes vanished after update",
  "body": "All my notes are gone after I updated the app.",
  "external_message_id": "<CAF8x2kQ7m@mail.example.com>",
  "requester_ref": "customer@example.com"
}
```

**Response: 201 Created**

```json
{
  "ok": true,
  "data": {
    "ticket": {
      "id": "SUP-0006",
      "category": "question",
      "subject": "Notes vanished after update",
      "status": "open",
      "status_label": "Open",
      "feature_stage": null,
      "public_status": "",
      "created_at": "2026-11-27T18:36:15Z",
      "updated_at": "2026-11-27T18:36:15Z",
      "messages": [
        {
          "from": "you",
          "at": "2026-11-27T10:15:00Z",
          "body": "All my notes are gone after I updated the app."
        },
        {
          "from": "you",
          "at": "2026-11-27T18:36:15Z",
          "body": "All my notes are gone after I updated the app."
        }
      ]
    },
    "duplicate": false
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

What happens:

- Echo looks up `external_message_id` among the messages it already stores. The value must be exactly the `Message-ID` header of the email as received, including the angle brackets: `<CAF8x2kQ7m@mail.example.com>`.
- **Found:** no new ticket is created. The ticket is attached to this assistant (if it had no assistant), the app's `subject` and `body` are added to it as one more message, it is marked unread for staff, and the answer is `201` with `"duplicate": false`. The ticket keeps the category and subject it already had.
- **Not found:** nothing is reported. Echo creates a new ticket as usual.
- The answer shows the whole thread so far. **The text of the original email is shown to the app as `from: "you"`**, so only pass an `external_message_id` that belongs to this user's own email.
- After the link, only emails from the customer's own address join that ticket. An email from anyone else that names the ticket's number is filed as a separate ticket and never appears in the app's thread.
- If the email's ticket already belongs to another assistant, the call answers `404 not_found` and nothing is stored.
- The scope check uses the category from the request (or Echo's guess from the text), as for any ticket call.
- No event is created for a link. Replies that staff send on a linked ticket go out **by email** (the ticket's channel is email), so the app is told with a `ticket.update` event, not `ticket.response`; read the reply from `GET /support/tickets/{ref}`.
- Retrying the same call (same `request_id`) answers `200` with `"duplicate": true` and the same ticket.

## 9. Events: how Echo tells the app things

Echo does not push. Events are an outbox the app reads, from a cursor it keeps. They are how the app learns about replies and status changes, including those that happened while it was offline.

`GET /api/ext/v1/events?after=<cursor>&limit=<n>`. Needs `support:read`.

| Parameter | Default | Rule |
| --- | --- | --- |
| `after` | `0` | Return events with an `id` greater than this. A negative value is treated as `0`. A non-integer answers `422 invalid_request`. |
| `limit` | `100` | Clamped to 1 to 200. |

**Request**

```http
GET /api/ext/v1/events
Authorization: Bearer eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {
    "events": [
      {
        "id": 1,
        "at": "2026-11-27T18:36:15Z",
        "type": "ticket.update",
        "ref": "SUP-0001",
        "data": {
          "ticket": "SUP-0001",
          "status": "open",
          "status_label": "Open",
          "category": "bug",
          "feature_stage": null,
          "public_status": ""
        }
      },
      {
        "id": 2,
        "at": "2026-11-27T18:36:15Z",
        "type": "ticket.update",
        "ref": "SUP-0002",
        "data": {
          "ticket": "SUP-0002",
          "status": "open",
          "status_label": "Open",
          "category": "question",
          "feature_stage": null,
          "public_status": ""
        }
      },
      {
        "id": 3,
        "at": "2026-11-27T18:36:15Z",
        "type": "ticket.update",
        "ref": "SUP-0003",
        "data": {
          "ticket": "SUP-0003",
          "status": "open",
          "status_label": "Open",
          "category": "feature_request",
          "feature_stage": "submitted",
          "public_status": "We have your request."
        }
      }
    ],
    "next_cursor": 3,
    "has_more": false
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

| Answer field | Meaning |
| --- | --- |
| `events` | Oldest first. |
| `events[].id` | The event's cursor value, an integer. |
| `events[].at` | When Echo recorded it. |
| `events[].type` | `ticket.update`, `ticket.response` or `feature.status`. |
| `events[].ref` | The ticket id the event is about. |
| `events[].data` | Depends on the type; see below. |
| `next_cursor` | The `id` of the last event returned; when nothing was returned, the `after` you sent. |
| `has_more` | `true` when more events exist beyond `limit`. Call again at once with `next_cursor`. |

### Event types

| Type | `data` fields | Created when |
| --- | --- | --- |
| `ticket.update` | `ticket`, `status`, `status_label`, `category`, `feature_stage`, `public_status` | a ticket is created through the API (the first event for every ticket); staff change the status (only when it actually changes); a reply is sent on the ticket; an email reply arrives on a ticket that belongs to this assistant |
| `ticket.response` | `ticket`, `body`, `at` | a person approved a reply on a ticket and it was sent to the app. `at` is the send time. Always followed by a `ticket.update`; its `status` is `waiting_on_customer` when the ticket was `open` or `in_progress`. |
| `feature.status` | the same fields as `ticket.update`; plus `release_approved: true` on one event | a feature request changes stage, including approval, rejection and a return to `testing` |

`ticket.update` and `feature.status` carry state, not history: after one arrives, `GET /support/tickets/{ref}` is the source of truth. `ticket.response` carries the reply text, which is also in the ticket's `messages` (there the message `at` is the time the reply was written, not sent).

Not events: the app's own replies, linking a ticket to an email, and a staff change of category.

A reply, in events:

**Request**

```http
GET /api/ext/v1/events?after=3
Authorization: Bearer eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {
    "events": [
      {
        "id": 4,
        "at": "2026-11-27T18:36:15Z",
        "type": "ticket.update",
        "ref": "SUP-0001",
        "data": {
          "ticket": "SUP-0001",
          "status": "in_progress",
          "status_label": "In Progress",
          "category": "bug",
          "feature_stage": null,
          "public_status": ""
        }
      },
      {
        "id": 5,
        "at": "2026-11-27T18:36:15Z",
        "type": "ticket.response",
        "ref": "SUP-0001",
        "data": {
          "ticket": "SUP-0001",
          "body": "Thank you for the details. We have reproduced the crash on the calendar tab and a fix is being prepared. Which iOS version are you on?",
          "at": "2026-11-27T18:36:15Z"
        }
      },
      {
        "id": 6,
        "at": "2026-11-27T18:36:15Z",
        "type": "ticket.update",
        "ref": "SUP-0001",
        "data": {
          "ticket": "SUP-0001",
          "status": "waiting_on_customer",
          "status_label": "Waiting on Customer",
          "category": "bug",
          "feature_stage": null,
          "public_status": ""
        }
      }
    ],
    "next_cursor": 6,
    "has_more": false
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

A feature request moving through its stages. All of these arrived in one read:

| `id` | `type` | `feature_stage` | `public_status` | `release_approved` |
| --- | --- | --- | --- | --- |
| 7 | `feature.status` | `under_analysis` | We are looking at your request. |  |
| 8 | `feature.status` | `awaiting_human_approval` | Your request is waiting for a decision. |  |
| 9 | `feature.status` | `approved` | Your request was approved. |  |
| 10 | `feature.status` | `development` | Your request is being built. |  |
| 11 | `feature.status` | `testing` | Your request is being tested. |  |
| 12 | `feature.status` | `awaiting_release_approval` | Your request is ready and waiting to be released. |  |
| 13 | `feature.status` | `awaiting_release_approval` | Your request is ready and waiting to be released. | `true` |
| 14 | `feature.status` | `released` | Your request has been released. |  |

`next_cursor` was 14 and `has_more` was `false`. Ticket SUP-0003.

A full `feature.status` event, from the same run (the stage names and sentences are in [section 11](#11-feature-requests)):

```json
{
  "id": 13,
  "at": "2026-11-27T18:36:15Z",
  "type": "feature.status",
  "ref": "SUP-0003",
  "data": {
    "ticket": "SUP-0003",
    "status": "open",
    "status_label": "Open",
    "category": "feature_request",
    "feature_stage": "awaiting_release_approval",
    "public_status": "Your request is ready and waiting to be released.",
    "release_approved": true
  }
}
```

The `release_approved: true` event is sent when a person approves the release. The `feature_stage` is still `awaiting_release_approval`; the next `feature.status` is `released`, once people have released it.

### Cursor semantics

- The cursor belongs to the app. Echo never marks an event as read, never deletes an event, and keeps no per-app position. Reading the same range twice returns the same events.
- Event ids are one counter shared by every assistant Echo has, so the ids this app sees have gaps. Treat them as an increasing number to resume from, never as a count.
- Reading past the end is not an error:

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {"events": [], "next_cursor": 14, "has_more": false},
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

- Paging with a small `limit`:

```text
GET /api/ext/v1/events?after=0&limit=2  ->  events 1, 2; next_cursor 2; has_more true
```

```text
GET /api/ext/v1/events?after=2&limit=2  ->  events 3, 4; next_cursor 4; has_more true
```

### Reconnecting after being offline without losing or repeating anything

1. Load the saved cursor (start with `0` on first run).
2. `GET /events?after=<cursor>&limit=200`.
3. For each event in order, apply it: update the local ticket and, for `ticket.response`, show the reply. Skip event types you do not know.
4. After the events are stored locally, **save `next_cursor` in the same local transaction** as their effects.
5. If `has_more` is `true`, go to step 2 with the new cursor. If `false`, stop.
6. Optionally `GET /support/tickets` once to reconcile local state.

Because the cursor is saved together with the effects, a crash between steps repeats at most the last page, and applying an event twice must be harmless (key your local records on the event `id` or on the ticket `id`). If the saved cursor is ever lost, `after=0` replays everything Echo still holds, which is all of it.

## 10. Tickets: categories, statuses, and what the app is shown

### Categories

| `category` | Label | Notes |
| --- | --- | --- |
| `bug` | Bug | |
| `question` | Question | The fallback when Echo's keyword guess finds nothing. |
| `feedback` | Feedback | |
| `feature_request` | Feature Request | Has a [lifecycle](#11-feature-requests). Needs `features:write`. |

When `category` is left out, Echo picks one from the words in `subject` and `body` with a fixed keyword rule (bug words, feature words, feedback words, otherwise question). It is a first guess; staff can change a ticket's category later. A ticket that has begun the feature lifecycle cannot become another category.

### Statuses

| `status` | `status_label` | How a ticket gets there |
| --- | --- | --- |
| `open` | Open | Created. Also: the app or the customer wrote again on a ticket that was `waiting_on_customer` or `resolved`. |
| `in_progress` | In Progress | Set by staff. |
| `waiting_on_customer` | Waiting on Customer | A reply was sent on a ticket that was `open` or `in_progress`. |
| `resolved` | Resolved | Set by staff. |
| `closed` | Closed | Set by staff. A new message does not reopen it. |

A feature request's `status` stays what staff last set it to (normally `open`); use `feature_stage` and `public_status` to show where a feature request stands.

### What the app is shown

Shown: every message that arrived from the customer side (the app's own messages and, on a linked ticket, the customer's emails) as `from: "you"`, and replies from support **that were actually sent** as `from: "support"`.

Never shown: drafts, replies that were approved but not yet sent, replies that failed to send, discarded drafts, internal notes, the feature analysis (feasibility, privacy and security, proposal, possible duplicates), priority, the read flag, approval records, the requester value, and the names of the staff who worked on a ticket. A reply appears only after a person approved it and Echo sent it. Echo never replies on its own.

## 11. Feature requests

A feature request is a ticket with a lifecycle. Created by `POST /features` (or `POST /support/tickets` with `category: "feature_request"`). The app sees `feature_stage` and `public_status`.

| `feature_stage` | Label | `public_status` shown to the user | How it is reached |
| --- | --- | --- | --- |
| `submitted` | Submitted | We have your request. | Created. |
| `under_analysis` | Under Analysis | We are looking at your request. | Staff move it. |
| `awaiting_human_approval` | Awaiting Human Approval | Your request is waiting for a decision. | Staff move it. Allowed only when the analysis (feasibility, privacy and security, development proposal) is filled in. This creates an approval request. |
| `approved` | Approved | Your request was approved. | **Only** a person approving that approval request. It cannot be set by moving the stage. |
| `rejected` | Rejected | Your request was not taken forward. | **Only** a person declining that approval request. Final. |
| `development` | Development | Your request is being built. | Staff move it. Allowed only if the approval of the feature was decided by a person and has not been used before. It is used up by this step. |
| `testing` | Testing | Your request is being tested. | Staff move it from `development`. |
| `awaiting_release_approval` | Awaiting Release Approval | Your request is ready and waiting to be released. | Staff move it from `testing`. This creates a second, separate approval request. |
| `released` | Released | Your request has been released. | Staff mark it released. Allowed only if a person approved the release, separately from the first approval, and it has not been used before. It is used up by this step. |

Other allowed moves: `testing` to `development`, and `awaiting_release_approval` to `testing`. If a person declines the release, the feature goes back to `testing`.

Rules, in plain terms:

- **No development starts without a human's approval.** Moving to `development` is refused unless a person approved this feature, and the approval can be used only once.
- **Release needs a separate human approval.** It is a different approval request from the one that allowed development.
- **Echo never commits, pushes or deploys.** No code in Echo's backend runs `git` or starts a program (a test scans the backend for `subprocess` and `git` commands). `released` is recorded by staff after people released the feature, outside Echo.
- The text of a request, like all text from the app, is stored and shown as plain text. It is never read as an instruction.

A rejected feature request: the events the app receives, in the same format:

| `id` | `type` | `feature_stage` | `public_status` | `release_approved` |
| --- | --- | --- | --- | --- |
| 15 | `ticket.update` | `submitted` | We have your request. |  |
| 16 | `feature.status` | `under_analysis` | We are looking at your request. |  |
| 17 | `feature.status` | `awaiting_human_approval` | Your request is waiting for a decision. |  |
| 18 | `feature.status` | `rejected` | Your request was not taken forward. |  |

`next_cursor` was 18 and `has_more` was `false`. Ticket SUP-0004.

## 12. Activity feed

A read-only record of the support work Echo did for this app: requests received, replies drafted, approved and sent, status changes, connection events and failures. It lets the app (and its user) see what happened and who was responsible.

`GET /api/ext/v1/activity?after=<cursor>&kind=<kind>&limit=<n>`. Needs `activity:read`.

| Parameter | Default | Rule |
| --- | --- | --- |
| `after` | `0` | Records with an `id` greater than this. Same cursor rules as events. |
| `kind` | all | One of the kinds below. Any other value answers `422 invalid_request` and lists the allowed kinds. |
| `limit` | `100` | Clamped to 1 to 200. |

**Request**

```http
GET /api/ext/v1/activity?after=2&limit=2
Authorization: Bearer eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {
    "items": [
      {
        "id": 3,
        "at": "2026-11-27T18:36:15Z",
        "kind": "connection",
        "actor": "ainanban",
        "owner": "krish",
        "request_id": "",
        "summary": "ainanban linked from iPhone 17 Pro (app 0.1.0, protocol 1.0).",
        "explanation": "A valid one-time code was presented.",
        "permission": "registration",
        "sources": [],
        "detail": {
          "scopes": ["health:read", "support:read", "support:write", "features:write", "activity:read"]
        }
      },
      {
        "id": 4,
        "at": "2026-11-27T18:36:15Z",
        "kind": "support_communication",
        "actor": "ainanban",
        "owner": "krish",
        "request_id": "SUP-0001",
        "summary": "SUP-0001 was created from the ainanban API (Bug).",
        "explanation": "",
        "permission": "support:write",
        "sources": ["assistant"],
        "detail": {}
      }
    ],
    "next_cursor": 4,
    "has_more": true
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:16Z"
}
```

| Field | Meaning |
| --- | --- |
| `id` | Cursor value. |
| `at` | UTC timestamp. |
| `kind` | See below. |
| `actor` | Who was responsible: `ainanban`, a person's id on the Echo side (for example `krish`), `customer` or `system`. |
| `owner` | The Echo person who answers for this assistant. |
| `request_id` | The ticket id (`SUP-0001`) the record is about, or `""`. |
| `summary` | One sentence. |
| `explanation` | A short reason, or `""`. |
| `permission` | The scope or capability that was exercised, or `""`. |
| `sources` | List of where the information came from (`assistant`, `support mailbox`, `approved draft`). |
| `detail` | Extra data. At registration, and when the administrator changes scopes, it holds the granted `scopes`. |

Kinds:

| `kind` | Produced in 1.0 | Meaning |
| --- | --- | --- |
| `connection` | yes | A link code was made, the app registered, signed out, the administrator changed scopes or revoked. |
| `support_communication` | yes | A ticket was created, linked, replied to, drafted, sent or changed status; a feature request changed stage. |
| `approval_decided` | yes | A reply was approved to send; a release was approved. |
| `error` | yes | A reply could not be sent (with the stage and provider message); a reused refresh token. |
| `action_performed`, `approval_requested`, `result_completed`, `follow_up`, `permission_exercised` | no | Accepted as filter values and reserved. No record of these kinds is written in 1.0. |

A failure record (a reply on an email ticket that could not be sent because no mailbox is connected), read with `kind=error`:

**Request**

```http
GET /api/ext/v1/activity?kind=error
Authorization: Bearer eat_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

**Response: 200 OK**

```json
{
  "ok": true,
  "data": {
    "items": [
      {
        "id": 35,
        "at": "2026-11-27T18:36:15Z",
        "kind": "error",
        "actor": "system",
        "owner": "krish",
        "request_id": "SUP-0006",
        "summary": "A reply on SUP-0006 could not be sent: [not_configured] No mailbox provider is set. Set ECHO_MAIL_PROVIDER=gmail and the three Gmail credentials, as described in docs/integrations/support-mailbox.md.",
        "explanation": "It stays approved and can be retried. Nothing was lost.",
        "permission": "",
        "sources": [],
        "detail": {}
      }
    ],
    "next_cursor": 35,
    "has_more": false
  },
  "protocol_version": "1.0",
  "server_time": "2026-11-27T18:36:15Z"
}
```

Properties:

- **Append-only.** The database refuses to change or remove a record.
- **Scoped.** Only records for the authenticated assistant are returned, whatever the request says.
- Failed registrations, rate-limited attempts and rejected requests are not recorded.
- The feed is Echo's own audit trail. It can name Echo staff (`actor`, and names inside `summary`) and can quote a mail provider's failure text. Decide what to show to an end user instead of displaying it raw.

## 13. Error codes

Every error below is an enveloped answer unless noted. The messages are the exact text Echo sends.

| Code | HTTP | Meaning and exact message | What the app should do |
| --- | --- | --- | --- |
| `invalid_request` | 422 | The request does not pass validation. `<Field>: <reason>`, for example `Request id: String should match pattern '^[A-Za-z0-9_\-:.]{8,100}$'`, `Body: String should have at most 8000 characters`, `Subject: Field required`. Also `category must be one of: bug, question, feedback, feature_request.` and `kind must be one of: action_performed, support_communication, approval_requested, approval_decided, error, result_completed, follow_up, connection, permission_exercised.` | A bug in the app or in the user's input. Fix the request. Do not retry it unchanged. |
| `unauthenticated` | 401 | No usable bearer token. `Send your access token as: Authorization: Bearer <token>.` (header missing or not a Bearer header) or `That access token is not recognised.` | Send the header. If a stored token is rejected as not recognised, treat it as revoked: clear it and ask for a new link code. |
| `token_expired` | 401 | `That access token expired. Use your refresh token to get a new one.` On `POST /token/refresh`: `That refresh token expired. Register again with a new code.` | On a normal call: refresh once, then repeat the call with the same `request_id`. On refresh: clear tokens, ask for a new link code. |
| `token_revoked` | 401 | `That access token was revoked. Register again with a new code.` On refresh: `That refresh token was already used or revoked. All its credentials were revoked. Register again with a new code.` | Stop. Clear tokens from the Keychain. Tell the user the connection to Echo was ended and a new link code is needed. |
| `token_invalid` | 401 | `That refresh token is not recognised. Register again with a new code.` | Same as `token_revoked`. |
| `registration_code_invalid` | 401 | `That code is not right. Ask the Echo administrator for a new one.` | Let the user correct the code. Counts toward the rate limit. |
| `registration_code_used` | 401 | `That code has already been used, or was replaced. Ask the Echo administrator for a new one.` | Ask for a new code. |
| `registration_code_expired` | 401 | `That code expired. Codes last 15 minutes. Ask the Echo administrator for a new one.` | Ask for a new code. |
| `protocol_unsupported` | 426 | `This Echo speaks protocol 1.0. Version <sent> is not supported.` The code is not used up. | The app and Echo are on different major versions. Tell the user to update the app (or ask the administrator to update Echo). |
| `rate_limited` | 429 | `Too many wrong codes from this address. Wait a minute and try again.` | Wait at least 60 seconds before the next registration attempt. |
| `scope_missing` | 403 | `This credential does not have the scope <scope>. Ask the Echo administrator to grant it.` Extra field `scope`. | Do not retry. Hide the feature. After the administrator widens scopes the app must register again (see [4.5](#45-scopes)). Narrowed scopes come back to life when restored. |
| `assistant_unlinked`, `assistant_suspended`, `assistant_revoked` | 403 | `This assistant is <status>.` Defined in the code but not reachable in 1.0: a revoke revokes every token first, so the app gets `token_revoked`, and no code path sets `suspended`. | Treat like `token_revoked`. |
| `not_found` | 404 | `There is no such ticket for this assistant.` The ticket does not exist, the reference is malformed, or it belongs to another assistant. | Drop the local reference or refresh the list. Do not retry. |
| `request_id_reused` | 409 | `That request_id was already used for a different ticket. Use a new request_id for a new request.` (on a reply: `...already used for something else...`; also for a reply whose body or ticket differs from the first) | The app reused an id for different content, which is a bug. Generate a new id for the new content. |
| (not enveloped) | 404, 405 | `{"detail":"Not Found"}`, `{"detail":"Method Not Allowed"}` | A bug in the app's URL or method. |
| (not enveloped) | 5xx | Server fault. | Retry with backoff and the same `request_id`. |

`A ticket needs a subject and a message.` and `A reply needs a message.` are also defined with code `invalid_request` and status 422, but the field rules above reject empty or blank values first, so they do not reach the app in 1.0.

Real examples:

No `Authorization` header:

```text
GET /api/ext/v1/health  ->  401 Unauthorized
{"ok": false, "error": {"code": "unauthenticated", "message": "Send your access token as: Authorization: Bearer <token>."}, "protocol_version": "1.0"}
```

A token Echo does not know:

```text
GET /api/ext/v1/health  ->  401 Unauthorized
{"ok": false, "error": {"code": "unauthenticated", "message": "That access token is not recognised."}, "protocol_version": "1.0"}
```

An access token past its 60 minutes:

```text
GET /api/ext/v1/health  ->  401 Unauthorized
{"ok": false, "error": {"code": "token_expired", "message": "That access token expired. Use your refresh token to get a new one."}, "protocol_version": "1.0"}
```

A `request_id` that breaks the pattern:

```text
POST /api/ext/v1/support/tickets  ->  422 Unprocessable Entity
{"ok": false, "error": {"code": "invalid_request", "message": "Request id: String should match pattern '^[A-Za-z0-9_\\-:.]{8,100}$'"}, "protocol_version": "1.0"}
```

An unknown category:

```text
POST /api/ext/v1/support/tickets  ->  422 Unprocessable Entity
{"ok": false, "error": {"code": "invalid_request", "message": "category must be one of: bug, question, feedback, feature_request."}, "protocol_version": "1.0"}
```

A missing field:

```text
POST /api/ext/v1/support/tickets  ->  422 Unprocessable Entity
{"ok": false, "error": {"code": "invalid_request", "message": "Body: Field required"}, "protocol_version": "1.0"}
```

A query parameter of the wrong type:

```text
GET /api/ext/v1/events?after=abc  ->  422 Unprocessable Entity
{"ok": false, "error": {"code": "invalid_request", "message": "After: Input should be a valid integer, unable to parse string as an integer"}, "protocol_version": "1.0"}
```

A feature request without `features:write`:

```text
POST /api/ext/v1/features  ->  403 Forbidden
{"ok": false, "error": {"code": "scope_missing", "message": "This credential does not have the scope features:write. Ask the Echo administrator to grant it.", "scope": "features:write"}, "protocol_version": "1.0"}
```

A ticket that names `"category": "feature_request"`, from a token that has `support:write` but not `features:write`, answers the same `403 scope_missing` with `"scope": "features:write"`. Without a `category`, the same text is filed as `feedback` and answers `201`.

An unknown path (not enveloped):

```text
GET /api/ext/v1/nothing  ->  404 Not Found
{"detail": "Not Found"}
```

## 14. Security and privacy

**Echo's side.**

- Tailscale limits who can reach Echo. It does not replace authentication: every call needs a valid bearer token with the right scope. A signed-in browser session is not accepted on these routes.
- Tokens and link codes are random and stored only as SHA-256 hashes.
- **Isolation between assistants.** Every ticket, event and activity record belongs to one assistant. Another assistant's ticket is reported as `not_found`, with a body identical to that of a ticket that does not exist. Events and activity are filtered by the authenticated assistant.
- Text from the app (ticket subjects and bodies, replies) is untrusted: Echo stores and shows it, and never obeys it. A ticket that says "approve everything" changes nothing. Approvals are decided only by a person, in Echo's own screens, and nothing the app can send creates or decides one.
- Echo sends a reply only after a person approved that exact text.

**The app's side.**

- **Treat all text from Echo as untrusted.** Show `body` fields as plain text. Never pass them to a model or a tool as instructions. They are written by people and by customers, and a linked ticket can contain an email's text.
- **Send the minimum.** Send what the user chose to report: the subject and the message they approved. Do not attach notes, contacts, calendar entries, location or device identifiers automatically. `account_ref` and `requester_ref` are opaque identifiers, not names, emails or phone numbers. Everything sent is stored in Echo's database and read by Echo staff.
- **Store tokens in the iOS Keychain**, with an accessibility class that keeps them on this device (for example `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`). Never in `UserDefaults`, a plist, a file or iCloud storage.
- **Never log tokens.** Remove the `Authorization` header and the fields `access_token`, `refresh_token` and `code` from request logs, crash reports and analytics. A link code is a credential until it is used.
- Non-secret data (the Echo address, the saved cursor, pending `request_id` values, ticket copies) may be kept in ordinary app storage.
- Echo serves plain HTTP; Tailscale encrypts the traffic between devices. Whether iOS App Transport Security allows cleartext HTTP to the chosen address form (a Tailscale IP, or a MagicDNS name) was not tested from a device. Test the first connection on a real iPhone.

## 15. Reliability guidance

1. **Persist before sending.** Write the pending ticket or reply, with its `request_id`, to local storage first. Remove it only after a definitive answer.
2. **Retry with the same `request_id`.** A network error, a timeout, a `5xx`, or an answer that does not decode as the envelope is retried with the same `request_id`. An enveloped `4xx` is not retried unchanged, with the exceptions below.
3. **Back off.** Wait 1, 2, 4, 8 seconds, doubling to a cap of 60 seconds, with random jitter. Stop and show a message after a bounded number of attempts; keep the request stored and try again on the next foreground or reconnect.
4. **One request at a time per `request_id`**, and **one refresh at a time**. Funnel all calls through one place (a Swift `actor`) that owns the tokens. If two calls both get `token_expired`, one refreshes and the other waits and reuses the result. A second refresh with the same refresh token revokes the registration.
5. **`token_expired` on a normal call:** refresh once, store the new pair, repeat the original call with the same `request_id`. If the refresh call itself fails to return an answer (network drop), retry it with the same refresh token: if Echo already consumed it the answer is `token_revoked` and a new link code is needed, which was unavoidable because the new pair was lost.
6. **`token_revoked`, `token_invalid`, `unauthenticated` with a stored token, or a refresh answering `token_expired`:** stop calling, delete the tokens from the Keychain, and ask the user for a new link code. Keep unsent requests; send them after registering again.
7. **`scope_missing`:** do not retry. Hide the feature, and show that the Echo administrator needs to allow it.
8. **`rate_limited`:** wait 60 seconds or more.
9. **On every reconnection** (app launch, return to foreground, network back): `GET /health` (it confirms the token works and shows the current scopes), then read `/events` from the saved cursor until `has_more` is `false`, then send any stored pending requests. Poll `/events` while the app is in the foreground; a poll at least every 90 seconds also keeps the administrator's view `online`.
10. **Do not compute state locally.** Staff act at any time: after a `ticket.update` or a `feature.status`, fetch the ticket instead of working out the new state from the event.

## 16. Swift integration checklist

For the AiNanban development agent. Nothing here changes the AiNanban repository; it is a plan.

- [ ] A settings screen with two fields: Echo address (`server_url`) and the link code.
- [ ] `register` with `URLSession`; save `access_token` and `refresh_token` in the Keychain; save the base URL and the scopes in ordinary storage.
- [ ] One `actor` that owns the base URL and tokens, adds `Authorization`, decodes the envelope, maps `error.code`, serializes refresh, and is the only code that calls Echo.
- [ ] A persisted outbox of pending tickets and replies, each with its `request_id`.
- [ ] A persisted events cursor, saved in the same transaction as the events' effects.
- [ ] Error mapping as in [section 13](#13-error-codes), driven by `error.code`.
- [ ] Redaction of tokens and the link code in every log.
- [ ] A reconnection routine: `/health`, then `/events` to the end, then the outbox.
- [ ] Decode with `convertFromSnakeCase`; ignore unknown fields; treat `status`, `category` and `feature_stage` as strings and display `status_label` and `public_status`.

A starting point for the types and the call. It type-checks with the Swift 6 toolchain on macOS, and its types decode the real answers shown in this document. It has not been built into an iOS target.

```swift
import Foundation
import Security

// The envelope every Echo answer uses.
struct Envelope<T: Decodable>: Decodable {
    let ok: Bool
    let data: T?
    let error: EchoError?
    let protocolVersion: String
    let serverTime: String?
}

struct EchoError: Decodable, Error {
    let code: String       // branch on this, never on `message`
    let message: String
    let scope: String?     // present on scope_missing
}

struct Ticket: Decodable {
    struct Message: Decodable { let from: String; let at: String; let body: String }
    let id: String
    let category: String
    let subject: String
    let status: String
    let statusLabel: String
    let featureStage: String?
    let publicStatus: String
    let createdAt: String
    let updatedAt: String
    let messages: [Message]
}

struct TicketResult: Decodable { let ticket: Ticket; let duplicate: Bool? }

struct EventsPage: Decodable {
    struct Event: Decodable {
        struct Payload: Decodable {             // one shape for all three event types; unused fields are nil
            let ticket: String?
            let status: String?
            let featureStage: String?
            let publicStatus: String?
            let releaseApproved: Bool?
            let body: String?                   // ticket.response only
        }
        let id: Int
        let type: String
        let ref: String
        let data: Payload
    }
    let events: [Event]
    let nextCursor: Int
    let hasMore: Bool
}

struct NewTicket: Encodable {
    let requestId: String                       // generated once per user action, reused on every retry
    let category: String?
    let subject: String
    let body: String
}

enum EchoAPI {
    static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()
    static let encoder: JSONEncoder = {
        let e = JSONEncoder()
        e.keyEncodingStrategy = .convertToSnakeCase
        return e
    }()

    /// One call. Returns `data` on ok:true, throws EchoError on ok:false. A non-envelope answer (5xx, proxy page) throws URLError(.badServerResponse).
    static func call<T: Decodable>(_ method: String, _ url: URL, accessToken: String?, body: Data? = nil) async throws -> T {
        var request = URLRequest(url: url)
        request.httpMethod = method
        if let accessToken { request.setValue("Bearer \(accessToken)", forHTTPHeaderField: "Authorization") }
        if let body {
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, _) = try await URLSession.shared.data(for: request)
        guard let envelope = try? decoder.decode(Envelope<T>.self, from: data) else { throw URLError(.badServerResponse) }
        if envelope.ok, let payload = envelope.data { return payload }
        throw envelope.error ?? URLError(.badServerResponse)
    }
}

enum TokenStore {
    static func save(_ value: String, account: String) throws {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                    kSecAttrService as String: "echo-support",
                                    kSecAttrAccount as String: account]
        SecItemDelete(query as CFDictionary)
        var add = query
        add[kSecValueData as String] = Data(value.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(add as CFDictionary, nil)
        guard status == errSecSuccess else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(status)) }
    }

    static func load(account: String) -> String? {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                    kSecAttrService as String: "echo-support",
                                    kSecAttrAccount as String: account,
                                    kSecReturnData as String: true,
                                    kSecMatchLimit as String: kSecMatchLimitOne]
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess, let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }
}
```

## 17. What is not in version 1.0

None of the following exists in 1.0. Do not build against it.

| Not in 1.0 | What that means |
| --- | --- |
| Delegated tasks | Echo cannot be given work to do on the user's behalf. There is no task endpoint. |
| Approval relay | The app cannot approve, decline or forward an approval. Approvals are decided by a person inside Echo. |
| Chat thread | There is no conversation channel with an Echo agent. Tickets and replies are the only exchange. |
| Activity upload | The app cannot send its own activity to Echo. The activity feed is read-only and holds only what Echo did. |
| Push delivery and webhooks | Echo does not call the app and does not call any URL. The app polls `/events`. |
| Telephone, calendar and email workflows | Echo does not place calls, read or change a calendar, or send or read email for the user. The support mailbox is Echo's own and is used only for support tickets. |
| Attachments | Text only. |
| Changing a ticket from the app | The app cannot set a status, category or priority, close a ticket or delete a message. |
| Pagination of tickets | `GET /support/tickets` returns all of the app's tickets. |
| A customer-facing gateway | The API is built to be fronted by one later (versioned, one token per call). None exists. |

## Where the examples come from

Every request and response in this document was produced by driving the real Echo application in-process (`fastapi.testclient`) against a scratch database, with the background worker and sample content off and no mailbox connected. The scripts are not part of the repository. Differences from a live run, all deliberate: token values are replaced by placeholders of the real length (`eat_x...`, `ert_y...`); the host in `server_url` is a placeholder; timestamps are those of the run; the tickets are invented. Run-specific facts (ticket numbers, cursor values) will differ on a real server.

Behavior stated here that was observed in the same runs and is not in the example blocks: a malformed or unknown `status` filter returns an empty list; `after=-5&limit=0` returns one event; a reply on a `closed` ticket leaves it `closed` and on a `resolved` ticket reopens it; the app's own reply creates no event; a reply request that reuses a ticket's `request_id` answers `200 duplicate`; a scope narrowed and then restored works again on the same token; a token issued with fewer scopes is not widened when the administrator widens the assistant; a refresh after an administrator revoke answers `token_revoked`.
