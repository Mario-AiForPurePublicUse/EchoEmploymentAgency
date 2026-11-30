"""Real-time audio: what the backend decides, and what a media server does with that decision.

Two ways audio can travel, and this module serves both without the second one being deployed:
1. Browser to browser (WebRTC mesh) for small calls. Echo carries only the signalling (see app.api.routes.signalling); the audio goes straight between the browsers, encrypted.
2. A LiveKit server (a selective forwarding unit) for larger calls. Echo never touches the audio. It decides who may join and who may speak, and tells LiveKit with a signed access
   token and with administration calls. Nothing is deployed or exposed by this code: with no ECHO_LIVEKIT_* settings, issuing a token is refused with the reason.

The credential is the point of this module. A media token is:
- for one room (`echo-call-<id>`) and one person: it cannot join another call or be used as another identity;
- short lived (five minutes; a client asks again before it ends, and every ask is checked again);
- decided here and not by the client: a person's right to publish audio comes from the call (are they in it, are they muted by a moderator) and, for an agent, from holding the
  speaking floor in this generation; subscribing is allowed to everyone in the call; data messages and metadata updates are not;
- recorded (media_grants: who, which call, which generation, publish or not, when issued, expiry) so it can be revoked: leaving, removal, suspension, the end of the call and the
  emergency stop revoke every grant of the person, and, where a LiveKit server is configured, remove the participant from the room.
The token is a standard LiveKit access token (HS256 JWT), made here with the standard library, so no media library is installed. What LiveKit itself accepts has not been verified
against a real server in this release (none is deployed); the tests verify the token's contents and signature, and the administration calls against a recording stand-in.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import urllib.error
import urllib.request

from app.core.errors import Failure, Forbidden, Invalid
from app.core.util import now
from app.services import activity_service, employee_service, org_service

TTL_SECONDS = 300


def settings() -> dict:
    return {"url": (os.environ.get("ECHO_LIVEKIT_URL") or "").rstrip("/"), "key": os.environ.get("ECHO_LIVEKIT_API_KEY", ""), "secret": os.environ.get("ECHO_LIVEKIT_API_SECRET", "")}


def status() -> dict:
    s = settings()
    ok = bool(s["url"] and s["key"] and s["secret"])
    return {"livekit_configured": ok, "mode": "livekit" if ok else "browser_mesh",
            "note": "Audio goes through the LiveKit server at " + s["url"] if ok else
            "No LiveKit server is configured. Calls use direct browser-to-browser audio, carried by Echo's signalling. A media server is not deployed."}


def ice_servers(person: str, ttl: int = 3600) -> list[dict]:
    """STUN addresses and a TURN relay for a browser, from ECHO_STUN_URLS, ECHO_TURN_URLS and ECHO_TURN_SECRET (coturn's `use-auth-secret` scheme: the credential is an HMAC of
    a name that carries its own expiry, so it works for this person for an hour and is worthless afterwards, and the relay never holds a password). None configured: none returned."""
    out = []
    stun = [u.strip() for u in (os.environ.get("ECHO_STUN_URLS") or "").split(",") if u.strip()]
    turn = [u.strip() for u in (os.environ.get("ECHO_TURN_URLS") or "").split(",") if u.strip()]
    secret = os.environ.get("ECHO_TURN_SECRET", "")
    if stun:
        out.append({"urls": stun})
    if turn and secret:
        name = f"{int(time.time()) + ttl}:{person}"
        out.append({"urls": turn, "username": name, "credential": base64.b64encode(hmac.new(secret.encode(), name.encode(), hashlib.sha1).digest()).decode()})
    return out


def ice_note() -> str:
    has = {"stun": bool(os.environ.get("ECHO_STUN_URLS")), "turn": bool(os.environ.get("ECHO_TURN_URLS") and os.environ.get("ECHO_TURN_SECRET"))}
    if has["turn"]:
        return "A TURN relay is configured: calls work through firewalls that block direct connections."
    return "No TURN relay is configured: calls need a direct network path between the people in them (the same network, or the same tailnet)."


def room_name(call_id: int) -> str:
    return f"echo-call-{call_id}"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def sign(claims: dict, secret: str) -> str:
    """A compact HS256 JWT, the format LiveKit access tokens use."""
    head, body = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode()), _b64(json.dumps(claims, separators=(",", ":")).encode())
    mac = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(mac)}"


def verify(token: str, secret: str, at: float | None = None) -> dict:
    """The claims of a token this secret signed, if it is intact and in its validity window. Anything else raises Invalid with the reason."""
    try:
        head, body, sig = token.split(".")
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        header = json.loads(base64.urlsafe_b64decode(head + "=" * (-len(head) % 4)))
    except (ValueError, TypeError) as err:
        raise Invalid("That is not a media token.") from err
    if header.get("alg") != "HS256":
        raise Invalid("Only HS256 media tokens are accepted.")
    expected = _b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(expected, sig):
        raise Invalid("The media token's signature does not match.")
    t = time.time() if at is None else at
    if claims.get("nbf", 0) > t + 5 or claims.get("exp", 0) <= t:
        raise Invalid("The media token is not valid at this time.")
    return claims


def _floor(con: sqlite3.Connection, call_id: int):
    """(meeting row, its coordinator) for a live call, or (None, None)."""
    from app.services import meeting_service
    row = con.execute("SELECT * FROM meetings WHERE call_id=?", (call_id,)).fetchone()
    return (row, meeting_service._coordinator(con, row)) if row is not None and row["ended_at"] is None else (None, None)


def may_publish(con: sqlite3.Connection, call_id: int, person: str) -> tuple[bool, int]:
    """May this person put audio into the call right now, and in which generation of the floor? A person who is in the call and not muted may (the floor is for the AI voices: people
    talk over each other as in any call, and a person speaking cuts an agent off). An agent may only while it holds the floor, in the generation it holds it, and only while it is
    Active. The generation changes every time the floor changes hands, so a credential from an earlier turn stops matching."""
    _, c = _floor(con, call_id)
    gen = c.token if c else 0
    kind = org_service.get_person(con, person)["kind"]
    muted = con.execute("SELECT muted FROM call_participants WHERE call_id=? AND person_id=?", (call_id, person)).fetchone()
    if kind == "human":
        return (not (muted and muted["muted"])), gen
    return bool(c and c.floor == person and employee_service.is_working(con, person) and not (muted and muted["muted"])), gen


def issue(con: sqlite3.Connection, call_id: int, person: str, ttl: int = TTL_SECONDS) -> dict:
    """A media token for this person in this call, or a refusal. Only someone who has joined an active call gets one."""
    s = settings()
    if not (s["url"] and s["key"] and s["secret"]):
        raise Failure("media", "not_configured", "No LiveKit server is configured (ECHO_LIVEKIT_URL, ECHO_LIVEKIT_API_KEY, ECHO_LIVEKIT_API_SECRET), so no media token can be made. "
                      "Calls use direct browser audio until one is.", 503)
    call = con.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()
    part = con.execute("SELECT state FROM call_participants WHERE call_id=? AND person_id=?", (call_id, person)).fetchone()
    if call is None or call["ended_at"] or part is None or part["state"] != "joined":
        raise Forbidden("A media token is only given to someone who has joined a call that is still running.")
    publish, gen = may_publish(con, call_id, person)
    grant_id = secrets.token_hex(12)
    issued = int(time.time())
    claims = {"iss": s["key"], "sub": person, "jti": grant_id, "nbf": issued - 5, "exp": issued + ttl, "name": org_service.get_person(con, person)["name"],
              "video": {"room": room_name(call_id), "roomJoin": True, "canPublish": publish, "canSubscribe": True, "canPublishData": False, "canUpdateOwnMetadata": False,
                        "canPublishSources": ["microphone"] if publish else []}}
    con.execute("INSERT INTO media_grants(id,call_id,person_id,generation,can_publish,issued_at,expires_at) VALUES(?,?,?,?,?,?,?)", (grant_id, call_id, person, gen, 1 if publish else 0, now(), now(ttl / 60)))
    return {"token": sign(claims, s["secret"]), "url": s["url"], "room": room_name(call_id), "can_publish": publish, "generation": gen, "expires_in": ttl, "grant": grant_id}


def grant_is_current(con: sqlite3.Connection, grant_id: str) -> bool:
    """Is this credential still good? Not revoked, not expired, and for a publisher, still the generation of the floor it was made for. A media bridge asks this before it accepts audio."""
    g = con.execute("SELECT * FROM media_grants WHERE id=?", (grant_id,)).fetchone()
    if g is None or g["revoked_at"] or g["expires_at"] < now():
        return False
    if g["can_publish"] and org_service.get_person(con, g["person_id"])["kind"] == "agent":
        ok, gen = may_publish(con, g["call_id"], g["person_id"])
        return ok and gen == g["generation"]
    return True


def revoke(con: sqlite3.Connection, call_id: int, person: str, why: str) -> int:
    """End every grant this person holds in this call, and have the media server remove them if there is one. Returns how many grants were ended."""
    n = con.execute("UPDATE media_grants SET revoked_at=? WHERE call_id=? AND person_id=? AND revoked_at IS NULL", (now(), call_id, person)).rowcount
    if n and settings()["url"]:
        try:
            admin().remove_participant(room_name(call_id), person)
        except Failure as err:                                            # the grants are revoked here whatever the server said; the failure is written down, not hidden
            activity_service.record(con, "system", "media_revoke_failed", "call", call_id, f"{person} was revoked ({why}) but the media server could not be told: [{err.stage}/{err.code}] {err}")
    return n


def revoke_everywhere(con: sqlite3.Connection, person: str, why: str) -> int:
    calls = [r["call_id"] for r in con.execute("SELECT DISTINCT call_id FROM media_grants WHERE person_id=? AND revoked_at IS NULL", (person,))]
    return sum(revoke(con, c, person, why) for c in calls)


def revoke_call(con: sqlite3.Connection, call_id: int, why: str) -> int:
    people = [r["person_id"] for r in con.execute("SELECT DISTINCT person_id FROM media_grants WHERE call_id=? AND revoked_at IS NULL", (call_id,))]
    return sum(revoke(con, call_id, p, why) for p in people)


def sync_publishers(con: sqlite3.Connection, call_id: int) -> list[str]:
    """The floor changed: tell the media server who may publish now, so an agent that lost the floor is silenced at the server, not just asked to stop. Returns who was changed."""
    if not settings()["url"]:
        return []
    changed = []
    for r in con.execute("SELECT DISTINCT person_id FROM media_grants WHERE call_id=? AND revoked_at IS NULL AND expires_at>?", (call_id, now())):
        publish, _ = may_publish(con, call_id, r["person_id"])
        try:
            admin().set_can_publish(room_name(call_id), r["person_id"], publish)
            changed.append(r["person_id"])
        except Failure as err:
            activity_service.record(con, "system", "media_sync_failed", "call", call_id, f"The media server could not be told whether {r['person_id']} may publish: [{err.stage}/{err.code}] {err}")
    return changed


class Admin:
    """The few LiveKit administration calls Echo makes (the RoomService, over Twirp/HTTP): remove a participant, and change whether one may publish. `transport` is injectable, so
    the requests can be checked against a stand-in. Each call carries a token for the room that only allows room administration."""

    def __init__(self, transport=None):
        self.transport = transport or self._http

    def _http(self, url: str, headers: dict, body: dict) -> dict:
        request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=5) as reply:
                return json.loads(reply.read() or b"{}")
        except urllib.error.HTTPError as err:
            raise Failure("media", f"http_{err.code}", f"The media server answered {err.code}: {err.read()[:200].decode('utf-8', 'replace')}", 502) from err
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            raise Failure("media", "unreachable", f"The media server could not be reached: {type(err).__name__}: {err}", 503) from err

    def _call(self, method: str, room: str, body: dict) -> dict:
        s = settings()
        token = sign({"iss": s["key"], "nbf": int(time.time()) - 5, "exp": int(time.time()) + 60, "video": {"roomAdmin": True, "room": room}}, s["secret"])
        return self.transport(f"{s['url']}/twirp/livekit.RoomService/{method}", {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, body)

    def remove_participant(self, room: str, identity: str) -> dict:
        return self._call("RemoveParticipant", room, {"room": room, "identity": identity})

    def set_can_publish(self, room: str, identity: str, can_publish: bool) -> dict:
        return self._call("UpdateParticipant", room, {"room": room, "identity": identity, "permission": {"can_subscribe": True, "can_publish": can_publish, "can_publish_data": False}})


_admin: Admin | None = None


def admin() -> Admin:
    global _admin
    if _admin is None:
        _admin = Admin()
    return _admin


def use_admin(a: Admin | None) -> None:
    global _admin
    _admin = a
