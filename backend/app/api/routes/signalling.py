"""Signalling for browser-to-browser audio: one WebSocket per person per call, relaying only what two browsers need to set up an encrypted audio path (offers, answers and
network candidates). The audio itself never passes through Echo.

What this endpoint checks, and when. A WebSocket is not covered by the sign-in gate the HTTP API has, so everything is checked here:
- Origin: a browser always sends it, and it must be this server's own address or one the owner listed (ECHO_ALLOWED_ORIGINS). A page on another site cannot open this socket with
  the visitor's cookie (cross-site WebSocket hijacking). A connection with no Origin is refused: only browsers use the cookie.
- Who: the sign-in cookie, as for any request. Not signed in, expired, signed out elsewhere, or suspended: refused.
- Authorization: the person must have joined this call, which is still running. `to` must be another person who has joined it. `from` is never read from the message: the server sets it.
- Every second, and on every message, all of that is checked again. A person who leaves, is removed, is suspended or signs out has their socket closed within a second, and the
  others are told; the call ending closes everyone's. Nothing a client sends can keep it open.
- Size and rate: a message over 16 KB, or more than 40 a second, closes the connection.
Nothing is stored: a message that cannot be delivered now is dropped (a browser that reconnects makes a new offer).
"""
import asyncio
import json
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.api.deps import current_user
from app.core import auth, config
from app.db.session import connect
from app.services import call_service, media_service

router = APIRouter()
MAX_MESSAGE = 16_384
MAX_PER_SECOND = 40
KINDS = ("offer", "answer", "candidate", "bye")
HUB: dict[int, dict[str, list["Peer"]]] = {}


class Peer:
    def __init__(self, ws: WebSocket, person: str, session: str):
        self.ws, self.person, self.session = ws, person, session
        self.out: asyncio.Queue = asyncio.Queue(maxsize=200)
        self.stamps: list[float] = []

    def too_fast(self) -> bool:
        t = time.monotonic()
        self.stamps = [s for s in self.stamps if t - s < 1.0] + [t]
        return len(self.stamps) > MAX_PER_SECOND


def origin_allowed(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    if not origin:
        return False
    host = urlsplit(origin).netloc
    return host == ws.headers.get("host") or origin.rstrip("/") in config.allowed_origins()


def standing(token: str | None, call_id: int, person: str) -> tuple[bool, str]:
    """Is this socket still allowed? The session, the account, the call and the person's place in it, read from the database now."""
    with connect() as con:
        user = auth.user_for_token(con, token)
        if user is None or user["person_id"] != person:
            return False, "your session ended"
        call = con.execute("SELECT ended_at FROM calls WHERE id=?", (call_id,)).fetchone()
        if call is None or call["ended_at"]:
            return False, "the call ended"
        part = con.execute("SELECT state FROM call_participants WHERE call_id=? AND person_id=?", (call_id, person)).fetchone()
        if part is None or part["state"] != "joined":
            return False, "you are not in the call"
    return True, ""


def joined_humans(call_id: int) -> list[str]:
    with connect() as con:
        return [r["person_id"] for r in con.execute("""SELECT cp.person_id FROM call_participants cp JOIN people p ON p.id=cp.person_id
                                                         WHERE cp.call_id=? AND cp.state='joined' AND p.kind='human'""", (call_id,))]


async def tell(call_id: int, message: dict, skip: str = "") -> None:
    for person, peers in list(HUB.get(call_id, {}).items()):
        if person != skip:
            for p in peers:
                try:
                    p.out.put_nowait(message)
                except asyncio.QueueFull:
                    pass


@router.websocket("/calls/{call_id}/signal")
async def signal(ws: WebSocket, call_id: int):
    if not origin_allowed(ws):
        await ws.close(code=1008, reason="origin not allowed")
        return
    token = ws.cookies.get(auth.COOKIE)
    with connect() as con:
        user = auth.user_for_token(con, token)
    if user is None:
        await ws.close(code=1008, reason="sign in first")
        return
    me = user["person_id"]
    ok, why = standing(token, call_id, me)
    if not ok:
        await ws.close(code=1008, reason=why)
        return
    await ws.accept()
    peer = Peer(ws, me, user["session_id"])
    HUB.setdefault(call_id, {}).setdefault(me, []).append(peer)
    await ws.send_json({"type": "welcome", "you": me, "peers": [p for p in joined_humans(call_id) if p != me]})
    await tell(call_id, {"type": "peer-joined", "person": me}, skip=me)
    closing = {"reason": "closed"}

    async def reader():
        while True:
            try:
                raw = await asyncio.wait_for(ws.receive_text(), timeout=1.0)
            except asyncio.TimeoutError:
                ok, why = standing(token, call_id, me)                       # every second, whether or not anything was said
                if not ok:
                    closing["reason"] = why
                    return
                continue
            except WebSocketDisconnect:
                closing["reason"] = "disconnected"
                return
            ok, why = standing(token, call_id, me)
            if not ok:
                closing["reason"] = why
                return
            if len(raw) > MAX_MESSAGE or peer.too_fast():
                closing["reason"] = "too large or too many messages"
                return
            try:
                msg = json.loads(raw)
                kind, to, payload = msg["type"], msg["to"], msg["payload"]
            except (ValueError, KeyError, TypeError):
                await ws.send_json({"type": "error", "detail": "A message is {type, to, payload}."})
                continue
            if kind not in KINDS or not isinstance(payload, dict) or not isinstance(to, str):
                await ws.send_json({"type": "error", "detail": f"type must be one of {', '.join(KINDS)} and payload an object."})
                continue
            if to == me or to not in joined_humans(call_id):
                await ws.send_json({"type": "error", "detail": "That person is not in this call."})
                continue
            for p in HUB.get(call_id, {}).get(to, []):
                try:
                    p.out.put_nowait({"type": kind, "from": me, "payload": payload})      # `from` is who this socket is, not what the message said
                except asyncio.QueueFull:
                    pass

    async def writer():
        while True:
            await ws.send_json(await peer.out.get())

    tasks = [asyncio.create_task(reader()), asyncio.create_task(writer())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        mine = HUB.get(call_id, {}).get(me, [])
        if peer in mine:
            mine.remove(peer)
        if not mine:
            HUB.get(call_id, {}).pop(me, None)
        if not HUB.get(call_id):
            HUB.pop(call_id, None)
        await tell(call_id, {"type": "peer-left", "person": me})
        try:
            await ws.close(code=1008 if closing["reason"] != "disconnected" else 1000, reason=closing["reason"][:120])
        except (RuntimeError, WebSocketDisconnect):                       # the other end is already gone: there is nobody to tell
            pass


@router.get("/calls/{call_id}/ice")
def ice(call_id: int, user: dict = Depends(current_user)):
    """The network servers a browser may use to connect to the others, with credentials made for this person only and valid for an hour. With none configured, browsers connect
    directly, which works inside one network or one tailnet."""
    with connect() as con:
        call_service.get(con, call_id, user["person_id"])
        return {"iceServers": media_service.ice_servers(user["person_id"]), "note": media_service.ice_note()}
