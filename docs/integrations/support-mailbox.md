# Support mailbox setup

How to connect Echo to its dedicated support mailbox, `support@aiforpurepublicuse.ai`. Until this is done Echo is **not connected** to any mailbox, and says so.

Related: [AiNanban API v1](ainanban-api-v1.md) and [integration handoff](ainanban-handoff.md).

## Contents

1. [What the connector does](#1-what-the-connector-does)
2. [Where things stand](#2-where-things-stand)
3. [The one-mailbox guard](#3-the-one-mailbox-guard)
4. [Settings and where they go](#4-settings-and-where-they-go)
5. [Gmail setup, step by step](#5-gmail-setup-step-by-step)
6. [Verify the connection](#6-verify-the-connection)
7. [How failures are reported](#7-how-failures-are-reported)
8. [The background worker](#8-the-background-worker)
9. [Running Echo at startup](#9-running-echo-at-startup)
10. [Limits of the Gmail connector](#10-limits-of-the-gmail-connector)
11. [Adding another provider (Microsoft Graph)](#11-adding-another-provider-microsoft-graph)
12. [What has and has not been tested](#12-what-has-and-has-not-been-tested)

## 1. What the connector does

- **Reads incoming mail into tickets.** Each new message in the mailbox's inbox becomes a support ticket. A reply to an existing ticket joins that ticket (found by the `[SUP-0001]` tag in the subject, by the `In-Reply-To` or `References` header, or by the provider's thread id), marks it unread, and reopens it if it was `waiting_on_customer` or `resolved`.
- **Never stores a message twice.** Every message is kept under its own id (the email `Message-ID`, or `api:ainanban:<request_id>` for the AiNanban API). The id is unique in the database, so reading the same mail again changes nothing. Mail sent from the support address itself (a copy in the inbox) is ignored.
- **One ticket system for email and the AiNanban API.** Both land in the same tickets. When the app reports an issue that was already emailed, it can name the email's `Message-ID` and the two join one ticket (see [section 8 of the API document](ainanban-api-v1.md#8-linking-a-ticket-to-an-email-already-received)).
- **Drafts and sends only replies a person approved.** A reply starts as a draft written by a person. Only when the administrator presses Approve and Send is it recorded as an approval and sent, from the support address, in the same thread (`In-Reply-To`, `References`, thread id, and `Re: <subject> [SUP-0001]` as the subject). An approval is used once. The message handed to Gmail, from a run with a fake transport:

```text
From: support@aiforpurepublicuse.ai
To: customer@example.com
Subject: Re: Crash on notes [SUP-0001]
Message-ID: <179580457738.48751.3028660291705475813@aiforpurepublicuse.ai>
In-Reply-To: <CAF1@mail.example.com>
References: <CAF1@mail.example.com>
Content-Type: text/plain; charset="utf-8"
Content-Transfer-Encoding: 7bit
MIME-Version: 1.0

We are looking into it.
```

- **Never replies on its own.** Nothing in Echo writes or sends a reply without a person. Text in incoming mail is stored and shown, never obeyed.
- **Does not modify the mailbox.** It does not mark mail read, label it, archive it or delete it. It remembers how far it has read in Echo's own database.

## 2. Where things stand

The connector for Gmail (Google Workspace) is written and tested against a fake transport. **It has never been run against the real mailbox.** Until the four settings in [section 4](#4-settings-and-where-they-go) exist, Echo uses a placeholder that reads and sends nothing and states what is missing. The Support screen shows, with no wording that suggests otherwise:

- the pill **Not connected** next to the mailbox address;
- the problem, for example `No mailbox provider is set. Set ECHO_MAIL_PROVIDER=gmail and the three Gmail credentials, as described in docs/integrations/support-mailbox.md.`;
- `It needs:` followed by the missing settings.

The same information, as the Support screen's API returns it (`GET /api/support/overview`, real output):

```json
{
  "connected": false,
  "provider": "none",
  "mailbox": "support@aiforpurepublicuse.ai",
  "problem": "No mailbox provider is set. Set ECHO_MAIL_PROVIDER=gmail and the three Gmail credentials, as described in docs/integrations/support-mailbox.md.",
  "needs": [
    "ECHO_MAIL_PROVIDER=gmail",
    "ECHO_GMAIL_CLIENT_ID",
    "ECHO_GMAIL_CLIENT_SECRET",
    "ECHO_GMAIL_REFRESH_TOKEN"
  ]
}
```

While it is not connected:

- API tickets from AiNanban work as normal, and replies on them reach the app, because that path does not use the mailbox.
- A person can draft and approve a reply on an email ticket. Sending fails at once with `[not_configured] ...`, and the reply stays visible in state `failed`. After the mailbox is connected, a person presses Try Again to send it.
- Each worker cycle records `mailbox: not connected` and reads no mail.
- The AiNanban `GET /health` answers `support_mailbox.connected: false`.

## 3. The one-mailbox guard

Support uses one mailbox and no other. Before it reads or sends anything, the Gmail connector asks Google which account the credentials belong to (`GET users/me/profile`) and compares the address, lower-cased, with `ECHO_SUPPORT_ADDRESS` (default `support@aiforpurepublicuse.ai`). If they differ it stops with stage `wrong_mailbox` and reads and sends nothing. The answer is remembered only for the life of that connector object, and Echo builds a new one for every worker cycle, every send and every status check, so the check is repeated each time.

```json
{
  "connected": false,
  "provider": "gmail",
  "mailbox": "support@aiforpurepublicuse.ai",
  "problem": "[wrong_mailbox] These credentials belong to someone.personal@gmail.com, not the support mailbox support@aiforpurepublicuse.ai. Support never uses another account.",
  "needs": []
}
```

(Real output of the connector, with the transport faked to say the credentials belong to another address.)

Two consequences:

- Never create the credentials while signed in to a personal Google account. They would be refused, and they would be personal credentials sitting in a file.
- The guard compares against `ECHO_SUPPORT_ADDRESS`. If that variable were set to a personal address, the guard would accept that address. Leave `ECHO_SUPPORT_ADDRESS` unset.

## 4. Settings and where they go

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `ECHO_MAIL_PROVIDER` | yes | unset | `gmail` selects the Gmail connector. Unset, or any other value, means not connected. |
| `ECHO_GMAIL_CLIENT_ID` | yes | unset | The OAuth client ID from [step 4](#5-gmail-setup-step-by-step). |
| `ECHO_GMAIL_CLIENT_SECRET` | yes | unset | The OAuth client secret. |
| `ECHO_GMAIL_REFRESH_TOKEN` | yes | unset | The refresh token obtained while signed in as the support mailbox. |
| `ECHO_SUPPORT_ADDRESS` | no | `support@aiforpurepublicuse.ai` | The address the credentials must belong to. Lower-cased. Leave unset. |
| `ECHO_WORKER` | no | `1` | `0` turns the background worker off. Any other value leaves it on. |
| `ECHO_WORKER_SECONDS` | no | `60` | Seconds between cycles. The minimum is 5. A value that is not a number is replaced by 60. |
| `ECHO_PUBLIC_URL` | no | empty | The address the AiNanban app should use to reach Echo, for example `http://100.x.x.x:8770`. Not a mailbox setting: it is returned as `server_url` when a link code is made. |

Put them in a file named `.env` in the repository root, one `NAME=value` per line (`#` starts a comment; surrounding quotes are removed):

```
ECHO_MAIL_PROVIDER=gmail
ECHO_GMAIL_CLIENT_ID=...
ECHO_GMAIL_CLIENT_SECRET=...
ECHO_GMAIL_REFRESH_TOKEN=...
ECHO_WORKER_SECONDS=60
ECHO_PUBLIC_URL=http://100.x.x.x:8770
```

- `.env` is listed in `.gitignore` and is not committed. Do not put these values anywhere else in the repository, in chat, or in logs.
- The launcher (`Echo.command` on a Mac, `Echo.bat` on Windows, which run `scripts/echo.py`) reads `.env` when it starts, whatever editor saved it (Windows Notepad's UTF-8 marker and CRLF line endings are accepted). A real environment variable with the same name wins over the file. Run the server some other way (for example `uvicorn` directly) and `.env` is not read.
- Echo reads the settings when it starts. After a change, restart it.
- `.env.example` lists the mailbox variables, commented out.

## 5. Gmail setup, step by step

The steps in Google's console and in the OAuth Playground below follow Google's documented flow. **None of them was run on this machine**, and Google changes the console's wording and layout; follow the intent of each step if a label differs. What Echo's side needs was checked in the code and with the fake transport.

### What Echo's code asks Google for

These are the only Gmail calls the connector makes, captured from a run against the fake transport:

| Step | Request | Scope it needs |
| --- | --- | --- |
| Exchange the refresh token for an access token | `POST https://oauth2.googleapis.com/token` with `client_id`, `client_secret`, `refresh_token`, `grant_type=refresh_token` | none: the OAuth client's own credentials |
| The guard: which account is this? | `GET https://gmail.googleapis.com/gmail/v1/users/me/profile` | `gmail.readonly` |
| List inbox messages | `GET https://gmail.googleapis.com/gmail/v1/users/me/messages?q=in:inbox&maxResults=50`. Once a position is saved the query is `in:inbox after:<seconds>`. | `gmail.readonly` |
| Read one message | `GET https://gmail.googleapis.com/gmail/v1/users/me/messages/<id>?format=full` | `gmail.readonly` |
| Send a reply | `POST https://gmail.googleapis.com/gmail/v1/users/me/messages/send` with `{"raw": "<base64url message>", "threadId": "<thread>"}` | `gmail.send` |

Reading the list, the two message reads and the profile needs the scope `https://www.googleapis.com/auth/gmail.readonly`. Sending needs `https://www.googleapis.com/auth/gmail.send`. **These two scopes are all the code needs.** It never changes, labels or deletes mail, so `gmail.modify` and `https://mail.google.com/` are not needed and should not be granted. (The mapping of Gmail methods to scopes is from Google's API reference and has not been exercised against Google.)

### Steps

Do all of this signed in as the person who administers the Google Workspace that owns `support@aiforpurepublicuse.ai`, until step 5, where you sign in **as the support mailbox itself**.

> **Do not use a personal Google account for any of this.** Not for the project, and above all not in step 5. The credentials give access to the whole mailbox of the account that authorizes them.

1. **Create a project.** In the Google Cloud console, create a project (for example `echo-support`) inside the Workspace organization.
2. **Enable the Gmail API.** APIs & Services, Library, Gmail API, Enable.
3. **Configure the OAuth consent screen.** Choose the user type **Internal** (offered when the project belongs to a Workspace organization), so that only accounts in that Workspace can authorize and Google's app verification does not apply. Give it a name (for example `Echo support mailbox`) and a support contact. Add the two scopes `.../auth/gmail.readonly` and `.../auth/gmail.send`. With the user type External instead, a project left in the "Testing" publishing status gets refresh tokens that expire after 7 days (Google's documented behavior), so Echo would lose the mailbox every week.
4. **Create an OAuth client.** APIs & Services, Credentials, Create credentials, OAuth client ID, application type **Web application**. Under Authorized redirect URIs add `https://developers.google.com/oauthplayground`. Create it and copy the **Client ID** and the **Client secret**. These are `ECHO_GMAIL_CLIENT_ID` and `ECHO_GMAIL_CLIENT_SECRET`.
5. **Get a refresh token, signed in as the support mailbox.** Open a private browser window and sign in to Google as `support@aiforpurepublicuse.ai`. In that window open `https://developers.google.com/oauthplayground`. Click the gear icon, tick **Use your own OAuth credentials**, and paste the client ID and secret from step 4. In Step 1 type both scopes into the **Input your own scopes** box, separated by a space:
   `https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send`
   Click **Authorize APIs**. On Google's page check that the account shown is `support@aiforpurepublicuse.ai`, then allow. In Step 2 click **Exchange authorization code for tokens** and copy the **Refresh token**. This is `ECHO_GMAIL_REFRESH_TOKEN`. Close the window.
6. **Put the four values in `.env`** as in [section 4](#4-settings-and-where-they-go) and restart Echo.
7. **Verify** as in [section 6](#6-verify-the-connection).

To cut Echo off from the mailbox later, remove the app's access in the support account's Google security settings, or delete the OAuth client in step 4. Echo will then show `[authentication · HTTP 400] ...` (see [section 7](#7-how-failures-are-reported)).

## 6. Verify the connection

None of these steps has been run against the real mailbox.

1. Before connecting, know what is in the mailbox's inbox: with no saved position, the first cycle turns the inbox messages from the last 14 days into tickets (see [section 10](#10-limits-of-the-gmail-connector)). Start Echo, sign in as the administrator and open **Support**. The mailbox pill reads **Connected**. If it reads **Not connected**, the text below it is the connector's own message: what is missing, or the stage and provider error.
2. Press **Check Now**. It reads the mailbox and sends approved replies immediately. The message reads `Checked the mailbox: N new, N replies, N sent.` or shows the error.
3. From another address, email `support@aiforpurepublicuse.ai`. Press **Check Now**. A ticket appears under Unresolved, with the sender as requester.
4. Open the ticket, write a draft, press **Approve and Send**. The customer receives the reply in the same thread with `[SUP-0001]` in the subject.
5. Have the customer reply, press **Check Now**. The reply joins the ticket and the ticket reopens.
6. From the AiNanban app, `GET /api/ext/v1/health` answers `"support_mailbox": {"connected": true}`.

## 7. How failures are reported

Every mailbox failure is written as `[stage · HTTP status] message`. The stage says which step failed, the status is the provider's HTTP status when there was one, and the message is the provider's own words. Nothing is rewritten into a generic error.

| Stage | Step that failed | Message comes from |
| --- | --- | --- |
| `not_configured` | No connector is configured. | Echo: what is missing. |
| `authentication` | Exchanging the refresh token for an access token. | Google's `error_description`, or `error`; otherwise `Google did not accept the credentials.` |
| `profile` | Asking Google which account the credentials belong to (the guard). | Google's `error.message`, or `Gmail answered <status>.` |
| `wrong_mailbox` | The account is not the support mailbox. No HTTP status. | Echo: `These credentials belong to <address>, not the support mailbox <support address>. Support never uses another account.` |
| `list` | Listing inbox messages. | Google's `error.message`. |
| `read` | Reading one message. | Google's `error.message`. |
| `send` | Sending a reply. | Google's `error.message`. |
| `network` | Could not reach Google. No HTTP status. | Echo: `Could not reach <host>: <system error>`. |

Where a failure shows up:

- **Support screen:** next to the mailbox pill when the connection check fails; and as `Last problem: ...` under the worker line when a cycle failed.
- **Check Now:** the message in place of the counts.
- **A reply that could not be sent:** the reply stays in state `failed` with the text in its `error` field, shown as `Could not be sent: ...`, with Try Again and Discard.
- **Activity records:** a failed send is written as an `error` record on that ticket. If the ticket belongs to the AiNanban app, the app can read it in its activity feed.

Real examples (connector run against a fake transport that returns these answers):

| What the fake transport answered | Text Echo shows |
| --- | --- |
| Google refused the refresh token (HTTP 400, `invalid_grant`) | `[authentication · HTTP 400] Token has been expired or revoked.` |
| Google did not know the OAuth client (HTTP 401) | `[authentication · HTTP 401] The OAuth client was not found.` |
| The Gmail API is not enabled in the project (HTTP 403 on the profile call) | `[profile · HTTP 403] Gmail API has not been used in project 123 before or it is disabled.` |
| The credentials belong to another account | `[wrong_mailbox] These credentials belong to someone.personal@gmail.com, not the support mailbox support@aiforpurepublicuse.ai. Support never uses another account.` |
| Google could not be reached | `[network] Could not reach gmail.googleapis.com: [Errno 8] nodename nor servname provided, or not known` |
| Listing the inbox failed (HTTP 503) | `[list · HTTP 503] Backend Error` |
| Sending failed (HTTP 403) | `[send · HTTP 403] Request had insufficient authentication scopes.` |

## 8. The background worker

The worker keeps running when no browser is open. It is a thread inside the Echo server, started with it, so it runs whenever the server runs. `ECHO_WORKER=0` turns it off; `ECHO_WORKER_SECONDS` sets the pause between cycles (default 60, minimum 5).

Each cycle:

1. Builds the connector from the settings and checks the connection (token exchange and the guard).
2. If connected: reads the saved mailbox position, fetches newer inbox messages, turns each into a new ticket or a reply on an existing one (duplicates are dropped), and saves the new position. An email that cannot be read (a malformed message, say) is skipped, written to the activity log and named on the Support screen with its cause; it does not hold up the others.
3. Sends every reply that is in state `approved` and still waiting, and retries a reply that failed in a way where it surely did not go out: HTTP 429 or 503, or a mailbox that was not connected yet. A timeout or dropped connection (the reply may already have been sent), a 500, the wrong mailbox or refused credentials wait for a person to check and press Try Again. A send that was interrupted in the middle is marked failed and also waits for a person. Only one send of a reply can begin at a time, so two clicks, or a click and the worker, cannot send it twice. While the mailbox is not connected, email replies simply wait. The same failure is written to the audit once, not every cycle.
4. Removes meeting transcripts that are past their retention. This is unrelated to support, and it runs first in every cycle, so a mailbox failure never delays it.
5. Records the time of the run and the last error for the Support screen.

A real cycle, with the Gmail connector over the fake transport (two new mails, then the same mailbox again):

First cycle:

```json
{
  "at": "2026-11-27T18:36:17Z",
  "mailbox": "connected",
  "created": 2,
  "replied": 0,
  "duplicates": 0,
  "sent": 0,
  "purged": 0,
  "error": ""
}
```

Second cycle:

```json
{
  "at": "2026-11-27T18:36:17Z",
  "mailbox": "connected",
  "created": 0,
  "replied": 0,
  "duplicates": 0,
  "sent": 0,
  "purged": 0,
  "error": ""
}
```

A cycle in which the inbox listing failed:

```json
{
  "at": "2026-11-27T18:36:17Z",
  "mailbox": "connected",
  "created": 0,
  "replied": 0,
  "duplicates": 0,
  "sent": 0,
  "purged": 0,
  "error": "[list · HTTP 503] Backend Error"
}
```

Behavior to know:

- All of the worker's state is in the database (the mailbox position, the tickets, the replies). A restart resumes exactly where it stopped.
- A failure never stops the loop. A fetch error is recorded with its stage and cause and shown on the Support screen, the saved position is not moved, and the next cycle reads the same mail again; mail already ticketed is dropped as a duplicate. A fetch error also skips the sending step of that cycle.
- An unexpected error is recorded as `[worker] <ErrorName>: <message>`, and the cycle's changes are rolled back.
- **Check Now** runs the same cycle immediately.
- A computer that sleeps or is shut down runs no worker.

## 9. Running Echo at startup

Echo does not start itself when the computer boots. To keep the worker running without anyone opening a browser or a terminal, run the server as a startup task. These are outlines; **none was run on this machine**, except that the macOS property list was syntax-checked with `plutil -lint` and the launcher was run with `--help` under the `.venv` interpreter. Replace the paths with the real ones.

Common to both:

- Run the launcher with the repository's own interpreter, so the Python version is the one the environment was made with: `.venv/bin/python scripts/echo.py start --host tailscale` (macOS), `.venv\Scripts\python.exe scripts\echo.py start --host tailscale` (Windows). The launcher needs Python 3.11 or newer.
- The working directory is the repository root. The launcher reads `.env` there.
- `--host tailscale` needs Tailscale to be running. If it is not, the launcher exits with `Cannot find this computer's Tailscale address. ...`. Make the task restart on failure.
- The launcher refuses to listen on a non-local address until at least one account has a password (`./Echo.command set-password krish`, or `Echo.bat set-password krish` on Windows).

### macOS (launchd)

Save as `~/Library/LaunchAgents/local.echo-employment-agency.plist`. A LaunchAgent runs while the user is logged in.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>local.echo-employment-agency</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/YOU/Echo-Employment-Agency/.venv/bin/python</string>
    <string>/Users/YOU/Echo-Employment-Agency/scripts/echo.py</string>
    <string>start</string>
    <string>--host</string>
    <string>tailscale</string>
  </array>
  <key>WorkingDirectory</key>
  <string>/Users/YOU/Echo-Employment-Agency</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>ThrottleInterval</key>
  <integer>30</integer>
  <key>StandardOutPath</key>
  <string>/Users/YOU/Library/Logs/echo-employment-agency.log</string>
  <key>StandardErrorPath</key>
  <string>/Users/YOU/Library/Logs/echo-employment-agency.log</string>
</dict>
</plist>
```

Load and manage it with `launchctl bootstrap gui/$(id -u) <plist path>`, `launchctl kickstart -k gui/$(id -u)/local.echo-employment-agency` and `launchctl bootout gui/$(id -u)/local.echo-employment-agency`. Set the Mac not to sleep.

### Windows (Task Scheduler)

The README says automatic start at boot is not set up; this is how it would be. In Task Scheduler create a task:

- Trigger: **At startup** (or **At log on** for a signed-in PC).
- Action: **Start a program**. Program `C:\path\to\Echo-Employment-Agency\.venv\Scripts\python.exe`, arguments `scripts\echo.py start --host tailscale`, start in `C:\path\to\Echo-Employment-Agency`.
- General: **Run whether user is logged on or not**, as the Windows account that can read the repository folder.
- Settings: if the task fails, **restart every 1 minute**; clear the limit that stops a task after 3 days.
- The inbound firewall rule for the Tailscale range from the README is still needed.

## 10. Limits of the Gmail connector

From the code:

- **The first cycle has no saved position**, so it reads only the last 14 days of the inbox (`newer_than:14d`), and each message becomes a ticket. Archive recent mail first if it should not become tickets.
- **Listing follows the next-page token**, up to 10 pages of 50 (500 messages) per cycle, newest first. A burst larger than that is not lost in full, but the oldest messages of a burst beyond 500 between two cycles would be skipped.
- **The connection check is remembered for 30 seconds**, and the connector is kept between calls, so a health check or a screen refresh does not ask Google each time.
- Only the **inbox** is read (`in:inbox`). Mail that a Gmail filter routes elsewhere, archives or sends to spam is not read.
- The ticket text is the first `text/plain` part. A message with no plain-text part falls back to Gmail's short snippet. Attachments are ignored.
- Text is cut to fit: ticket subject 200 characters, message subject 300, message body 20,000.
- The saved position is Gmail's own `internalDate` in milliseconds.
- The sender address of a ticket is the lower-cased address in the `From` header.

## 11. Adding another provider (Microsoft Graph)

No Microsoft Graph code exists. Adding it is one new class in `backend/app/connectors/mail.py` with the same four members the rest of Echo uses, and one branch in `get_connector()`:

| Member | Contract |
| --- | --- |
| `status() -> dict` | Never raises. Returns `{"connected": bool, "provider": str, "mailbox": str, "problem": str, "needs": list}`. `problem` is `""` when connected, otherwise the failure text. |
| `fetch(cursor: int) -> (list[dict], int)` | Messages newer than `cursor`, oldest first, and the new cursor. The cursor is an integer in the provider's own time, in milliseconds. Each message is a dict with `message_id`, `thread_id`, `in_reply_to`, `references` (a list), `from_addr` (lower case), `to_addr`, `subject`, `body` (plain text), `at` (UTC, `YYYY-MM-DDTHH:MM:SSZ`) and `internal` (the cursor value, an integer). |
| `send(message: dict) -> dict` | Takes `to`, `subject`, `body` and optionally `in_reply_to`, `references`, `thread_id`. Returns `message_id`, `provider_id`, `thread_id`. |
| the guard | Run before every read and send: prove that the credentials belong to `config.support_address()` and raise `MailError("wrong_mailbox", ...)` if not. In the Gmail class it is a private method that `status`, `fetch` and `send` call. |

Also:

- Raise `MailError(stage, message, status)` for every failure, with the provider's own message and HTTP status, so the Support screen and the activity feed show the real cause.
- `get_connector()` chooses the class from `ECHO_MAIL_PROVIDER`. Add a branch for the new name, check its required settings, and return `NotConfigured` with a message naming what is missing, as the Gmail branch does.
- Take the HTTP function as a constructor argument, as `GmailConnector` does, so the class can be tested with a fake transport.
- Add tests next to the `Gmail` tests in `tests/integration/test_ainanban.py`: guard refusal, read and cursor, threaded send, failures with stage and status.
- The Graph specifics (app registration, permissions, endpoints) are not decided here.

## 12. What has and has not been tested

- The Gmail connector was tested against a fake transport only: the guard, parsing and cursor, threaded send, the failure messages, and the choice of connector from the settings (class `Gmail` in `tests/integration/test_ainanban.py`), and the worker cycle with a fake mailbox (class `Worker`).
- It was **never run against the real mailbox**, and nothing in this document has been executed against Google. The Google console steps, the Playground steps, the scope mapping and the 7-day refresh-token behavior come from Google's published documentation, not from a run.
- The startup outlines in section 9 were not run.
