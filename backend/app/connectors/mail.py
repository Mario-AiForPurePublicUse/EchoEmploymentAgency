"""The support mailbox connector.

Customer support uses one dedicated mailbox (config.support_address(), support@aiforpurepublicuse.ai by default) and
nothing else: no personal account is ever read or written. The connector talks to the mailbox provider's official,
authenticated API. Gmail (Google Workspace) is implemented. Any other provider is one more class with the same four
methods: status, fetch, send, and the guard that proves the credentials belong to the support mailbox.

PLACEHOLDER: until the credentials in docs/integrations/support-mailbox.md are set, `NotConfigured` is used. It says
exactly what is missing and reads and sends nothing. Nothing here pretends to be connected. The Gmail connector has been
tested against a fake transport only, never against the real mailbox.

A failure is reported with the stage it happened at, the provider's HTTP status and the provider's own message.
"""
import base64
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr

from app.core import config

NEEDS = ("ECHO_MAIL_PROVIDER=gmail", "ECHO_GMAIL_CLIENT_ID", "ECHO_GMAIL_CLIENT_SECRET", "ECHO_GMAIL_REFRESH_TOKEN")
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
TOKEN_URL = "https://oauth2.googleapis.com/token"
STATUS_SECONDS = 30
FIRST_RUN_DAYS = 14        # the first time, only mail from the last two weeks becomes tickets, not the whole inbox
MAX_PAGES = 10             # Gmail lists 50 at a time, newest first. A burst of more than 500 between two cycles loses its oldest messages.


class MailError(Exception):
    """A mailbox call failed. `stage` says which step, and `detail` carries the provider's own answer."""

    def __init__(self, stage: str, message: str, status: int | None = None):
        super().__init__(message)
        self.stage, self.status = stage, status

    def __str__(self) -> str:
        return f"[{self.stage}{f' · HTTP {self.status}' if self.status else ''}] {super().__str__()}"


def _urllib_http(method: str, url: str, headers: dict | None = None, data: bytes | None = None) -> tuple[int, dict]:
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            return reply.status, json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as err:
        try:
            body = json.loads(err.read() or b"{}")
        except ValueError:
            body = {}
        return err.code, body
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise MailError("network", f"Could not reach {urllib.parse.urlparse(url).netloc}: {err}") from err


class NotConfigured:
    provider = "none"

    def __init__(self, problem: str):
        self.problem = problem

    def status(self) -> dict:
        return {"connected": False, "provider": "none", "mailbox": config.support_address(), "problem": self.problem, "needs": list(NEEDS)}

    def fetch(self, cursor: int):
        raise MailError("not_configured", self.problem)

    def send(self, message: dict):
        raise MailError("not_configured", self.problem)


class GmailConnector:
    provider = "gmail"

    def __init__(self, client_id: str, client_secret: str, refresh_token: str, http=_urllib_http):
        self.client_id, self.client_secret, self.refresh_token, self.http = client_id, client_secret, refresh_token, http
        self._token, self._expires, self._checked = "", 0.0, False
        self._status: tuple[float, dict] | None = None

    def _access(self) -> str:
        if self._token and time.time() < self._expires - 30:
            return self._token
        body = urllib.parse.urlencode({"client_id": self.client_id, "client_secret": self.client_secret, "refresh_token": self.refresh_token, "grant_type": "refresh_token"}).encode()
        status, data = self.http("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body)
        if status != 200 or "access_token" not in data:
            raise MailError("authentication", data.get("error_description") or data.get("error") or "Google did not accept the credentials.", status)
        self._token, self._expires = data["access_token"], time.time() + int(data.get("expires_in", 3000))
        return self._token

    def _call(self, stage: str, method: str, path: str, body: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self._access()}"}
        data = None
        if body is not None:
            headers["Content-Type"], data = "application/json", json.dumps(body).encode()
        status, reply = self.http(method, GMAIL + path, headers, data)
        if status >= 400:
            raise MailError(stage, (reply.get("error") or {}).get("message") or f"Gmail answered {status}.", status)
        return reply

    def _guard(self) -> None:
        """The credentials must belong to the support mailbox. Anything else (a personal account, say) is refused."""
        if self._checked:
            return
        address = str(self._call("profile", "GET", "/profile").get("emailAddress", "")).lower()
        if address != config.support_address():
            raise MailError("wrong_mailbox", f"These credentials belong to {address or 'an unknown account'}, not the support mailbox {config.support_address()}. Support never uses another account.")
        self._checked = True

    def status(self) -> dict:
        """Whether the mailbox can really be used. Remembered for 30 seconds, so a health check or a screen refresh does not ask Google every time."""
        if self._status and time.time() - self._status[0] < STATUS_SECONDS:
            return self._status[1]
        try:
            self._guard()
            answer = {"connected": True, "provider": "gmail", "mailbox": config.support_address(), "problem": "", "needs": []}
        except MailError as err:
            answer = {"connected": False, "provider": "gmail", "mailbox": config.support_address(), "problem": str(err), "needs": []}
        self._status = (time.time(), answer)
        return answer

    def fetch(self, cursor: int) -> tuple[list[dict], int]:
        """New inbox messages after `cursor` (the provider's own time in milliseconds), oldest first, and the new cursor."""
        self._guard()
        query = urllib.parse.quote(f"in:inbox after:{cursor // 1000}" if cursor else f"in:inbox newer_than:{FIRST_RUN_DAYS}d")
        ids, page = [], ""
        for _ in range(MAX_PAGES):
            listing = self._call("list", "GET", f"/messages?q={query}&maxResults=50{f'&pageToken={page}' if page else ''}")
            ids += [m["id"] for m in listing.get("messages", [])]
            page = listing.get("nextPageToken", "")
            if not page:
                break
        found = []
        for mid in ids:
            raw = self._call("read", "GET", f"/messages/{mid}?format=full")
            if int(raw.get("internalDate", 0)) > cursor:
                found.append(_parse(raw))
        for m in found:
            m["mailbox"] = config.support_address()        # the mailbox these credentials were checked to belong to. The To header is the sender's claim and is not used to route
        found.sort(key=lambda m: m["internal"])
        return found, max([cursor] + [m["internal"] for m in found])

    def send(self, message: dict) -> dict:
        self._guard()
        mail = EmailMessage()
        mail["From"], mail["To"], mail["Subject"] = config.support_address(), message["to"], message["subject"]
        mail["Message-ID"] = make_msgid(domain=config.support_address().split("@")[-1])
        if message.get("in_reply_to"):
            mail["In-Reply-To"] = message["in_reply_to"]
            mail["References"] = " ".join(message.get("references") or [message["in_reply_to"]])
        mail.set_content(message["body"])
        payload = {"raw": base64.urlsafe_b64encode(mail.as_bytes()).decode()}
        if message.get("thread_id"):
            payload["threadId"] = message["thread_id"]
        sent = self._call("send", "POST", "/messages/send", payload)
        return {"message_id": mail["Message-ID"], "provider_id": sent.get("id", ""), "thread_id": sent.get("threadId", "")}


def _text(part: dict) -> str:
    if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(part["body"]["data"] + "===").decode("utf-8", "replace")
    for sub in part.get("parts", []) or []:
        found = _text(sub)
        if found:
            return found
    return ""


def _parse(raw: dict) -> dict:
    headers = {h["name"].lower(): h["value"] for h in raw.get("payload", {}).get("headers", [])}
    millis = int(raw.get("internalDate", 0))
    return {"message_id": headers.get("message-id", f"gmail:{raw['id']}").strip(), "thread_id": raw.get("threadId", ""), "in_reply_to": headers.get("in-reply-to", "").strip(),
            "references": headers.get("references", "").split(), "from_addr": parseaddr(headers.get("from", ""))[1].lower(), "to_addr": parseaddr(headers.get("to", ""))[1].lower(),
            "auto": bool(headers.get("auto-submitted", "no").lower() != "no" or headers.get("precedence", "").lower() in ("bulk", "junk", "list", "auto_reply")),
            "authenticated": bool(re.search(r"\b(dmarc|dkim|spf)=pass\b", headers.get("authentication-results", ""), re.I)),
            "subject": headers.get("subject", ""), "body": _text(raw.get("payload", {})) or raw.get("snippet", ""),
            "at": datetime.fromtimestamp(millis / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "internal": millis}


_CACHE: dict[tuple, "GmailConnector"] = {}


def get_connector(http=_urllib_http):
    """The configured connector, or NotConfigured saying exactly what is missing. The real Gmail connector is kept between calls, so it
    keeps its access token and its mailbox check instead of asking Google again each time."""
    provider = (os.environ.get("ECHO_MAIL_PROVIDER") or "").strip().lower()
    if provider != "gmail":
        return NotConfigured("No mailbox provider is set. Set ECHO_MAIL_PROVIDER=gmail and the three Gmail credentials, as described in docs/integrations/support-mailbox.md.")
    missing = [k for k in NEEDS[1:] if not (os.environ.get(k) or "").strip()]
    if missing:
        return NotConfigured(f"The Gmail connector is selected but these are not set: {', '.join(missing)}.")
    creds = (os.environ["ECHO_GMAIL_CLIENT_ID"].strip(), os.environ["ECHO_GMAIL_CLIENT_SECRET"].strip(), os.environ["ECHO_GMAIL_REFRESH_TOKEN"].strip(), config.support_address())
    if http is not _urllib_http:
        return GmailConnector(*creds[:3], http)
    if creds not in _CACHE:
        _CACHE.clear()
        _CACHE[creds] = GmailConnector(*creds[:3], http)
    return _CACHE[creds]
