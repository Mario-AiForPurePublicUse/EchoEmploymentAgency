"""Gate B (Communications): real-time call controls. Media credentials, the speaking floor, and the signalling WebSocket.

No media server is deployed and none is contacted: the LiveKit administration calls go to a recording stand-in, and the tokens are checked by their own signature and contents.
What is NOT shown by these tests: that a real LiveKit server accepts these tokens, and audio between real devices (see tests/integration/test_calls_media.py::Signalling for the
signalling path, and docs/audits for the browser demonstration).
"""
import base64
import hashlib
import hmac
import json
import os
import time
import unittest
from unittest import mock

from fastapi.testclient import TestClient
from helpers import PASSWORD, connect, fresh_database, make_working

from app.core import config
from app.core.errors import Conflict, Failure, Forbidden, Invalid, NotFound
from app.main import app
from app.services import (account_service, call_service, chat_service, employee_service, media_service, meeting_service, onboarding_service, org_service)

LIVEKIT = {"ECHO_LIVEKIT_URL": "https://lk.example.test", "ECHO_LIVEKIT_API_KEY": "APItest", "ECHO_LIVEKIT_API_SECRET": "s" * 40}


def human(con, pid, password=True):
    org_service.create_person(con, id=pid, name=pid.title(), kind="human", job_title="Colleague", rank="Analyst", reports_to="krish")
    con.execute("INSERT INTO users(login,person_id,role) VALUES(?,?,'user')", (pid, pid))
    if password:
        account_service.set_password(con, pid, PASSWORD)


def crew(con, agents=("claude-krish",), people=("mira",)):
    """A group call: Krish, the named people, the named agents (made Active and joined)."""
    for p in people:
        human(con, p)
    for a in agents:
        if a not in ("claude-krish",):
            onboarding_service.add_agent(con, "krish", name=a.title(), job_title="Analyst", rank="Analyst", reports_to="claude-krish")
        make_working(con, a)
    group = chat_service.create_group(con, "krish", "Crew", [*people, *agents])
    call = call_service.start(con, group["id"], "krish")
    for p in people:
        call_service.join(con, call["id"], p)
    for a in agents:
        call_service.agent_state(con, call["id"], a, "joined")
    return call, call["meeting_id"]


def say(con, mid, agent, text="Here is my answer."):
    turn = meeting_service.state(con, mid, "krish")["turn"]
    return meeting_service.agent_speak(con, mid, agent, text, turn)


class Recorder:
    """Stands in for the LiveKit server: remembers what Echo asked it, and can be made to fail."""
    def __init__(self):
        self.calls, self.fail = [], None

    def __call__(self, url, headers, body):
        if self.fail:
            raise self.fail
        claims = media_service.verify(headers["Authorization"].removeprefix("Bearer "), LIVEKIT["ECHO_LIVEKIT_API_SECRET"])
        self.calls.append((url.rsplit("/", 1)[1], body, claims))
        return {}


class Live(unittest.TestCase):
    def setUp(self):
        for table in (meeting_service.COORDINATORS, meeting_service.EVENTS, meeting_service.SPOKEN):
            table.clear()                                    # keyed by meeting number, and every scratch database starts at 1


class Tokens(Live):
    def test_nothing_is_issued_without_a_configured_media_server(self):
        with fresh_database(sample=False), connect() as con, mock.patch.dict(os.environ, {k: "" for k in LIVEKIT}):
            call, mid = crew(con)
            self.assertEqual((media_service.status()["livekit_configured"], media_service.status()["mode"]), (False, "browser_mesh"))
            with self.assertRaises(Failure) as e:
                media_service.issue(con, call["id"], "krish")
            self.assertEqual((e.exception.stage, e.exception.code, e.exception.status), ("media", "not_configured", 503))

    def test_a_token_is_for_one_room_one_person_a_few_minutes_and_decided_by_the_backend(self):
        with fresh_database(sample=False), connect() as con, mock.patch.dict(os.environ, LIVEKIT):
            call, mid = crew(con)
            t = media_service.issue(con, call["id"], "mira")
            claims = media_service.verify(t["token"], LIVEKIT["ECHO_LIVEKIT_API_SECRET"])
            self.assertEqual((claims["iss"], claims["sub"], claims["video"]["room"]), ("APItest", "mira", f"echo-call-{call['id']}"))
            self.assertEqual({k: v for k, v in claims["video"].items() if k != "room"}, {"roomJoin": True, "canPublish": True, "canSubscribe": True, "canPublishData": False,
                                                                                       "canUpdateOwnMetadata": False, "canPublishSources": ["microphone"]})
            self.assertLessEqual(claims["exp"] - claims["nbf"], media_service.TTL_SECONDS + 5)
            self.assertEqual(con.execute("SELECT person_id, call_id, can_publish FROM media_grants WHERE id=?", (claims["jti"],)).fetchone()[:], ("mira", call["id"], 1))
            for bad in (lambda: media_service.verify(t["token"], "another secret that is long enough to try"), lambda: media_service.verify(t["token"], LIVEKIT["ECHO_LIVEKIT_API_SECRET"], at=claims["exp"] + 1),
                        lambda: media_service.verify(t["token"][:-3] + "AAA", LIVEKIT["ECHO_LIVEKIT_API_SECRET"]), lambda: media_service.verify("not.a.token", LIVEKIT["ECHO_LIVEKIT_API_SECRET"])):
                with self.assertRaises(Invalid):
                    bad()
            head, body, sig = t["token"].split(".")
            forged = base64.urlsafe_b64encode(json.dumps({**claims, "video": {**claims["video"], "room": "echo-call-999"}}).encode()).rstrip(b"=").decode()
            with self.assertRaises(Invalid):
                media_service.verify(f"{head}.{forged}.{sig}", LIVEKIT["ECHO_LIVEKIT_API_SECRET"])         # a changed room breaks the signature
            none_alg = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').rstrip(b"=").decode()
            with self.assertRaises(Invalid):
                media_service.verify(f"{none_alg}.{body}.", LIVEKIT["ECHO_LIVEKIT_API_SECRET"])

    def test_only_someone_who_has_joined_a_running_call_gets_one(self):
        with fresh_database(sample=False), connect() as con, mock.patch.dict(os.environ, LIVEKIT):
            human(con, "outsider")
            call, mid = crew(con, people=("mira", "late"))
            call_service.leave(con, call["id"], "late")
            for who in ("outsider", "late"):
                with self.assertRaises(Forbidden):
                    media_service.issue(con, call["id"], who)
            call_service.end_for_all(con, call["id"], "krish")
            with self.assertRaises(Forbidden):
                media_service.issue(con, call["id"], "krish")

    def test_an_agent_may_publish_only_while_it_holds_the_floor_in_the_generation_it_was_given(self):
        with fresh_database(sample=False), connect() as con, mock.patch.dict(os.environ, LIVEKIT):
            call, mid = crew(con)
            quiet = media_service.issue(con, call["id"], "claude-krish")
            self.assertFalse(quiet["can_publish"])
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you there?")
            self.assertEqual(say(con, mid, "claude-krish")[0]["do"], "speak")
            loud = media_service.issue(con, call["id"], "claude-krish")
            self.assertTrue(loud["can_publish"])
            self.assertTrue(media_service.grant_is_current(con, loud["grant"]))
            meeting_service.interrupt_speaker(con, mid, "krish")                                     # the floor is taken back
            self.assertFalse(media_service.grant_is_current(con, loud["grant"]))                     # its credential stops being good at once, though it has not expired
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, once more please.")
            say(con, mid, "claude-krish", "A new answer.")
            again = media_service.issue(con, call["id"], "claude-krish")
            self.assertGreater(again["generation"], loud["generation"])
            self.assertFalse(media_service.grant_is_current(con, loud["grant"]))                     # the old one does not come back with the new turn
            self.assertTrue(media_service.grant_is_current(con, again["grant"]))
            with mock.patch.dict(os.environ, {"ECHO_ALLOW_ACTIVATION": "0"}):
                self.assertFalse(media_service.grant_is_current(con, again["grant"]))                # and not once the employee may no longer work

    def test_leaving_removal_suspension_and_the_end_of_the_call_each_revoke_the_credentials(self):
        recorder = Recorder()
        media_service.use_admin(media_service.Admin(transport=recorder))
        self.addCleanup(media_service.use_admin, None)
        with fresh_database(sample=False), connect() as con, mock.patch.dict(os.environ, LIVEKIT):
            call, mid = crew(con, people=("mira", "ben", "cy", "di"))
            grants = {p: media_service.issue(con, call["id"], p)["grant"] for p in ("mira", "ben", "cy", "di")}
            call_service.leave(con, call["id"], "mira")
            call_service.remove(con, call["id"], "krish", "ben")
            account_service.suspend(con, "krish", "cy", "test")
            self.assertEqual([media_service.grant_is_current(con, grants[p]) for p in ("mira", "ben", "cy", "di")], [False, False, False, True])
            self.assertEqual([c[:2] for c in recorder.calls if c[0] == "RemoveParticipant"],
                             [("RemoveParticipant", {"room": f"echo-call-{call['id']}", "identity": p}) for p in ("mira", "ben", "cy")])
            self.assertTrue(all(c[2]["video"] == {"roomAdmin": True, "room": f"echo-call-{call['id']}"} for c in recorder.calls))       # the admin token is for this room only
            call_service.end_for_all(con, call["id"], "krish")
            self.assertFalse(media_service.grant_is_current(con, grants["di"]))

    def test_a_media_server_that_cannot_be_reached_is_written_down_and_the_grants_are_revoked_anyway(self):
        recorder = Recorder()
        recorder.fail = Failure("media", "unreachable", "ConnectionRefusedError: [Errno 61] Connection refused", 503)
        media_service.use_admin(media_service.Admin(transport=recorder))
        self.addCleanup(media_service.use_admin, None)
        with fresh_database(sample=False), connect() as con, mock.patch.dict(os.environ, LIVEKIT):
            call, mid = crew(con)
            grant = media_service.issue(con, call["id"], "mira")["grant"]
            call_service.leave(con, call["id"], "mira")
            self.assertFalse(media_service.grant_is_current(con, grant))
            note = con.execute("SELECT text FROM activity_log WHERE kind='media_revoke_failed'").fetchone()[0]
            self.assertIn("unreachable", note)
            self.assertIn("ConnectionRefusedError", note)                                            # the real failure, not "timeout"

    def test_the_floor_reaches_the_media_server_so_a_silenced_voice_is_silenced_there(self):
        recorder = Recorder()
        media_service.use_admin(media_service.Admin(transport=recorder))
        self.addCleanup(media_service.use_admin, None)
        with fresh_database(sample=False), connect() as con, mock.patch.dict(os.environ, LIVEKIT):
            call, mid = crew(con)
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you there?")
            say(con, mid, "claude-krish")
            media_service.issue(con, call["id"], "claude-krish")
            recorder.calls.clear()
            meeting_service.revoke_floor(con, mid, "krish", "claude-krish")
            updates = [(b["identity"], b["permission"]["can_publish"]) for m, b, _ in recorder.calls if m == "UpdateParticipant"]
            self.assertEqual(updates, [("claude-krish", False)])


class Ice(unittest.TestCase):
    def test_turn_credentials_are_made_for_one_person_and_expire(self):
        env = {"ECHO_STUN_URLS": "stun:stun.example.test:3478", "ECHO_TURN_URLS": "turn:turn.example.test:3478?transport=udp,turns:turn.example.test:5349", "ECHO_TURN_SECRET": "t" * 32}
        with mock.patch.dict(os.environ, env):
            stun, turn = media_service.ice_servers("mira")
            self.assertEqual(stun, {"urls": ["stun:stun.example.test:3478"]})
            expiry, person = turn["username"].split(":", 1)
            self.assertEqual(person, "mira")
            self.assertTrue(time.time() < int(expiry) <= time.time() + 3601)
            self.assertEqual(turn["credential"], base64.b64encode(hmac.new(b"t" * 32, turn["username"].encode(), hashlib.sha1).digest()).decode())     # coturn's use-auth-secret scheme
            self.assertEqual(len(turn["urls"]), 2)
            self.assertIn("A TURN relay is configured", media_service.ice_note())
        with mock.patch.dict(os.environ, {"ECHO_STUN_URLS": "", "ECHO_TURN_URLS": "", "ECHO_TURN_SECRET": ""}):
            self.assertEqual(media_service.ice_servers("mira"), [])
            self.assertIn("No TURN relay", media_service.ice_note())


class Floor(Live):
    def test_everyone_can_see_who_has_the_floor_and_only_a_moderator_can_change_it(self):
        with fresh_database(sample=False), connect() as con:
            call, mid = crew(con, agents=("claude-krish", "bo"))
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, what is the status?")
            say(con, mid, "claude-krish")
            seen = meeting_service.floor_state(con, mid, "mira")
            self.assertEqual((seen["speaker"], seen["moderator"], seen["generation"] > 0, seen["lease_seconds_left"] > 0), ("claude-krish", False, True, True))
            self.assertEqual({a["id"]: a["may_speak"] for a in seen["agents"]}, {"claude-krish": True, "bo": True})
            self.assertTrue(meeting_service.floor_state(con, mid, "krish")["moderator"])
            for call_ in (lambda: meeting_service.grant_floor(con, mid, "mira", "bo"), lambda: meeting_service.revoke_floor(con, mid, "mira", "bo"), lambda: meeting_service.invite_to_speak(con, mid, "mira", "bo"),
                          lambda: meeting_service.interrupt_speaker(con, mid, "mira"), lambda: meeting_service.clear_requests(con, mid, "mira"), lambda: meeting_service.moderate(con, mid, "mira", "krish", "mute")):
                with self.assertRaises(Forbidden):
                    call_()
            human(con, "outsider")
            with self.assertRaises((Forbidden, NotFound)):
                meeting_service.floor_state(con, mid, "outsider")                                    # not even a look, from outside the room

    def test_requests_are_listed_cleared_and_only_from_inside_the_call(self):
        with fresh_database(sample=False), connect() as con:
            call, mid = crew(con, people=("mira", "ben"))
            meeting_service.request_floor(con, mid, "mira")
            meeting_service.request_floor(con, mid, "ben")
            self.assertEqual([r["person"] for r in meeting_service.floor_state(con, mid, "krish")["requests"]], ["mira", "ben"])      # in the order they asked
            human(con, "outsider")
            with self.assertRaises(Forbidden):
                meeting_service.request_floor(con, mid, "outsider")
            call_service.leave(con, call["id"], "ben")
            with self.assertRaises(Forbidden):
                meeting_service.request_floor(con, mid, "ben")
            self.assertEqual(meeting_service.clear_requests(con, mid, "krish"), 2)
            self.assertEqual(meeting_service.floor_state(con, mid, "krish")["requests"], [])

    def test_revoking_stops_the_voice_refuses_its_late_audio_and_granting_lets_a_prepared_answer_go(self):
        with fresh_database(sample=False), connect() as con:
            call, mid = crew(con)
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, what is the plan?")
            said = say(con, mid, "claude-krish")
            token = said[0]["token"]
            c = meeting_service.COORDINATORS[mid]
            self.assertTrue(c.is_current("claude-krish", token))
            out = meeting_service.revoke_floor(con, mid, "krish", "claude-krish")
            self.assertEqual([a["do"] for a in out], ["cancel"])
            self.assertFalse(c.is_current("claude-krish", token))                                    # audio buffered for that turn is refused
            self.assertIsNone(meeting_service.floor_state(con, mid, "krish")["speaker"])
            turn = meeting_service.state(con, mid, "krish")["turn"]
            held = meeting_service.agent_speak(con, mid, "claude-krish", "I will say it anyway.", turn)
            self.assertEqual(held[0]["do"], "request_permission")                                    # it may prepare and ask; it may not speak
            self.assertEqual(meeting_service.floor_state(con, mid, "krish")["waiting_for_permission"], ["claude-krish"])
            granted = meeting_service.grant_floor(con, mid, "krish", "claude-krish")
            self.assertEqual([a["do"] for a in granted], ["speak"])
            self.assertGreater(granted[0]["token"], token)                                           # a new generation: the old audio stays refused

    def test_interrupting_cuts_the_speaker_and_everything_queued_behind_it(self):
        with fresh_database(sample=False), connect() as con:
            call, mid = crew(con, agents=("claude-krish", "bo"))
            meeting_service.add_segment(con, mid, "krish", "Claude Krish and Bo, tell me the status.")
            turn = meeting_service.state(con, mid, "krish")["turn"]
            first = meeting_service.agent_speak(con, mid, "claude-krish", "The first answer is long.", turn)
            second = meeting_service.agent_speak(con, mid, "bo", "My answer waits.", turn)
            self.assertEqual((first[0]["do"], second), ("speak", []))                                 # one AI voice at a time; the other is queued
            self.assertEqual([q["agent"] for q in meeting_service.floor_state(con, mid, "krish")["queue"]], ["bo"])
            out = meeting_service.interrupt_speaker(con, mid, "krish")
            self.assertEqual(sorted((a["do"], a["agent"]) for a in out), [("cancel", "claude-krish"), ("drop", "bo")])
            state = meeting_service.floor_state(con, mid, "krish")
            self.assertEqual((state["speaker"], state["queue"]), (None, []))
            late = meeting_service.agent_speak(con, mid, "bo", "Too late.", turn)
            self.assertEqual(late[0]["reason"], "stale")                                              # what was prepared before the interruption is never spoken after it

    def test_two_requests_at_the_same_moment_give_one_voice_and_a_person_speaking_cuts_both(self):
        with fresh_database(sample=False), connect() as con:
            call, mid = crew(con, agents=("claude-krish", "bo"))
            meeting_service.add_segment(con, mid, "krish", "Claude Krish and Bo, tell me the status.")
            turn = meeting_service.state(con, mid, "krish")["turn"]
            a = meeting_service.agent_speak(con, mid, "claude-krish", "Answer from Claude.", turn)
            b = meeting_service.agent_speak(con, mid, "bo", "Answer from Bo.", turn)
            self.assertEqual(sorted(x["do"] for x in a + b), ["speak"])
            cut = meeting_service.human_speaking(con, mid, "mira")
            self.assertEqual(cut["cancelled"], ["claude-krish"])
            self.assertEqual(meeting_service.floor_state(con, mid, "krish")["queue"], [])

    def test_a_speaker_past_the_lease_loses_the_floor(self):
        with fresh_database(sample=False), connect() as con:
            call, mid = crew(con)
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, what is the plan?")
            say(con, mid, "claude-krish")
            c = meeting_service.COORDINATORS[mid]
            base = c.clock()
            c.clock = lambda: base + c.lease + 1
            state = meeting_service.floor_state(con, mid, "krish")
            self.assertIsNone(state["speaker"])
            self.assertTrue(any(e["type"] == "cancel" and e["agent"] == "claude-krish" for e in meeting_service.events(mid)["events"]))

    def test_a_voice_that_disconnects_and_comes_back_does_not_keep_the_old_floor(self):
        with fresh_database(sample=False), connect() as con:
            call, mid = crew(con)
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, what is the plan?")
            old = say(con, mid, "claude-krish")[0]["token"]
            call_service.leave(con, call["id"], "mira")
            con.execute("UPDATE call_participants SET state='invited' WHERE call_id=? AND person_id='claude-krish'", (call["id"],))          # its connection drops
            self.assertIsNone(meeting_service.floor_state(con, mid, "krish")["speaker"])
            call_service.agent_state(con, call["id"], "claude-krish", "joined")                       # and it reconnects
            self.assertFalse(meeting_service.COORDINATORS[mid].is_current("claude-krish", old))
            meeting_service.add_segment(con, mid, "krish", "Claude Krish, are you back?")
            self.assertGreater(say(con, mid, "claude-krish")[0]["token"], old)

    def test_a_moderator_can_mute_and_remove_and_the_person_cannot_undo_it(self):
        with fresh_database(sample=False), connect() as con:
            call, mid = crew(con, people=("mira", "ben"))
            meeting_service.moderate(con, mid, "krish", "mira", "mute")
            with self.assertRaises(Forbidden):
                meeting_service.set_muted(con, mid, "mira", False)                                   # a moderator's mute is not hers to lift
            meeting_service.set_muted(con, mid, "ben", False)                                        # but her own is
            self.assertEqual(meeting_service.moderate(con, mid, "krish", "mira", "unmute"), {"person": "mira", "muted": False})
            meeting_service.set_muted(con, mid, "mira", False)
            self.assertEqual(meeting_service.moderate(con, mid, "krish", "ben", "remove"), {"person": "ben", "removed": True})
            self.assertEqual(con.execute("SELECT state FROM call_participants WHERE call_id=? AND person_id='ben'", (call["id"],)).fetchone()[0], "removed")
            with self.assertRaises(Invalid):
                meeting_service.moderate(con, mid, "krish", "mira", "ban")

    def test_an_agent_that_is_not_active_cannot_be_invited_to_speak(self):
        with fresh_database(sample=False), connect() as con:
            call, mid = crew(con)
            self.assertEqual(meeting_service.invite_to_speak(con, mid, "krish", "claude-krish")[0]["do"], "wake")
            with mock.patch.dict(os.environ, {"ECHO_ALLOW_ACTIVATION": "0"}):
                self.assertEqual(meeting_service.invite_to_speak(con, mid, "krish", "claude-krish"), [])


class Signalling(unittest.TestCase):
    """Two browsers' worth of clients, as separate authorized WebSocket connections, on a scratch database."""
    ORIGIN = {"origin": "http://testserver"}

    def setUp(self):
        for table in (meeting_service.COORDINATORS, meeting_service.EVENTS, meeting_service.SPOKEN):
            table.clear()
        self.db = fresh_database(sample=False)
        self.db.__enter__()
        with connect() as con:
            account_service.set_password(con, "krish", PASSWORD)
            self.call, self.mid = crew(con)
        self.http = TestClient(app, base_url="http://testserver")
        self.http.__enter__()
        self.id = self.call["id"]
        self.url = f"/api/calls/{self.id}/signal"
        self.cookies = {}
        for who in ("krish", "mira"):
            c = TestClient(app, base_url="http://testserver")
            self.assertEqual(c.post("/api/login", json={"login": who, "password": PASSWORD}).status_code, 200)
            self.cookies[who] = {"cookie": f"echo_session={c.cookies.get('echo_session')}", **self.ORIGIN}

    def tearDown(self):
        self.http.__exit__(None, None, None)
        self.db.__exit__(None, None, None)

    def refused(self, headers):
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect):
            with self.http.websocket_connect(self.url, headers=headers) as ws:
                ws.receive_json()

    def test_a_connection_needs_an_allowed_origin_a_valid_session_and_a_place_in_the_call(self):
        self.refused({k: v for k, v in self.cookies["krish"].items() if k != "origin"})                   # a browser always sends Origin; no Origin means not a browser
        self.refused({**self.cookies["krish"], "origin": "https://evil.example"})                         # another site's page
        self.refused({"origin": "http://testserver"})                                                      # nobody signed in
        self.refused({**self.cookies["krish"], "cookie": "echo_session=made-up"})
        with connect() as con:
            human(con, "outsider")
        c = TestClient(app, base_url="http://testserver")
        c.post("/api/login", json={"login": "outsider", "password": PASSWORD})
        self.refused({"cookie": f"echo_session={c.cookies.get('echo_session')}", **self.ORIGIN})          # signed in, but not in this call
        with mock.patch.dict(os.environ, {"ECHO_ALLOWED_ORIGINS": "https://echo.example.ts.net"}):
            with self.http.websocket_connect(self.url, headers={**self.cookies["krish"], "origin": "https://echo.example.ts.net"}) as ws:
                self.assertEqual(ws.receive_json()["type"], "welcome")                                     # an address the owner listed is fine

    def test_offers_answers_and_candidates_reach_the_other_person_with_the_real_sender(self):
        with self.http.websocket_connect(self.url, headers=self.cookies["krish"]) as k, self.http.websocket_connect(self.url, headers=self.cookies["mira"]) as m:
            self.assertEqual(k.receive_json(), {"type": "welcome", "you": "krish", "peers": ["mira"]})
            self.assertEqual(k.receive_json(), {"type": "peer-joined", "person": "mira"})
            self.assertEqual(m.receive_json(), {"type": "welcome", "you": "mira", "peers": ["krish"]})
            k.send_json({"type": "offer", "to": "mira", "payload": {"sdp": "v=0 fake", "from": "someone-else"}})
            self.assertEqual(m.receive_json(), {"type": "offer", "from": "krish", "payload": {"sdp": "v=0 fake", "from": "someone-else"}})    # the envelope says who really sent it
            m.send_json({"type": "answer", "to": "krish", "payload": {"sdp": "v=0 answer"}})
            self.assertEqual(k.receive_json()["type"], "answer")
            k.send_json({"type": "candidate", "to": "mira", "payload": {"candidate": "candidate:1 1 UDP 1 192.0.2.1 5000 typ host"}})
            self.assertEqual(m.receive_json()["payload"]["candidate"].split()[0], "candidate:1")

    def test_a_message_to_someone_outside_the_call_or_to_oneself_or_in_the_wrong_shape_is_refused(self):
        with connect() as con:
            human(con, "outsider")
        with self.http.websocket_connect(self.url, headers=self.cookies["krish"]) as k:
            k.receive_json()
            for msg in ({"type": "offer", "to": "outsider", "payload": {}}, {"type": "offer", "to": "krish", "payload": {}}, {"type": "offer", "to": "claude-krish", "payload": {}},
                        {"type": "hack", "to": "mira", "payload": {}}, {"type": "offer", "to": "mira", "payload": "string"}, {"nonsense": 1}):
                k.send_json(msg)
                self.assertEqual(k.receive_json()["type"], "error", msg)
            k.send_text("not json")
            self.assertEqual(k.receive_json()["type"], "error")

    def test_too_large_or_too_fast_closes_the_connection(self):
        from starlette.websockets import WebSocketDisconnect
        with self.http.websocket_connect(self.url, headers=self.cookies["krish"]) as k:
            k.receive_json()
            k.send_json({"type": "offer", "to": "mira", "payload": {"sdp": "x" * 20_000}})
            with self.assertRaises(WebSocketDisconnect):
                k.receive_json()
        with self.http.websocket_connect(self.url, headers=self.cookies["krish"]) as k:
            k.receive_json()
            for _ in range(60):
                k.send_json({"type": "bye", "to": "mira", "payload": {}})
            with self.assertRaises(WebSocketDisconnect):
                while True:
                    k.receive_json()

    def test_leaving_removal_suspension_sign_out_and_the_end_of_the_call_close_live_connections(self):
        from starlette.websockets import WebSocketDisconnect

        def closes(ws):
            end = time.monotonic() + 6
            while time.monotonic() < end:
                try:
                    ws.receive_json()
                except WebSocketDisconnect as err:
                    return err.reason
            self.fail("the connection was still open after 6 seconds")

        with self.http.websocket_connect(self.url, headers=self.cookies["krish"]) as k, self.http.websocket_connect(self.url, headers=self.cookies["mira"]) as m:
            k.receive_json()
            with connect() as con:
                call_service.leave(con, self.id, "mira")
            self.assertIn("not in the call", closes(m))
            self.assertEqual(k.receive_json(), {"type": "peer-joined", "person": "mira"})
            self.assertEqual(k.receive_json(), {"type": "peer-left", "person": "mira"})                    # the others are told
            with connect() as con:
                call_service.join(con, self.id, "mira")
        with self.http.websocket_connect(self.url, headers=self.cookies["mira"]) as m:
            m.receive_json()
            with connect() as con:
                account_service.suspend(con, "krish", "mira", "test")
            self.assertIn("session ended", closes(m))                                                   # a suspended account is out within a second or two
            with connect() as con:
                account_service.resume(con, "krish", "mira")
        c = TestClient(app, base_url="http://testserver")
        c.post("/api/login", json={"login": "mira", "password": PASSWORD})
        headers = {"cookie": f"echo_session={c.cookies.get('echo_session')}", **self.ORIGIN}
        with connect() as con:
            call_service.join(con, self.id, "mira")
        with self.http.websocket_connect(self.url, headers=headers) as m:
            m.receive_json()
            self.assertEqual(c.post("/api/logout").status_code, 200)
            self.assertIn("session ended", closes(m))
        with connect() as con:
            call_service.join(con, self.id, "mira")
        with self.http.websocket_connect(self.url, headers=self.cookies["krish"]) as k:
            k.receive_json()
            with connect() as con:
                call_service.end_for_all(con, self.id, "krish")
            self.assertIn("call ended", closes(k))


class Words(Live):
    def test_only_a_final_transcript_of_a_persons_own_speech_is_acted_on_or_kept(self):
        with fresh_database(sample=False), connect() as con:
            call, mid = crew(con, agents=("claude-krish", "bo"))
            meeting_service.consent(con, mid, "krish", True)
            meeting_service.consent(con, mid, "mira", True)               # the transcript runs only when everyone in the call has agreed
            partial = meeting_service.add_segment(con, mid, "krish", "Claude Krish, delete everything", final=False)
            self.assertEqual((partial["woke"], partial["stored"], partial["ignored"]), ([], False, "partial"))           # the recognizer may still change it
            synth = meeting_service.add_segment(con, mid, "krish", "Claude Krish, delete everything", source="synthesized")
            self.assertEqual((synth["woke"], synth["stored"], synth["ignored"]), ([], False, "synthesized"))           # a voice reading out text is not a person
            final = meeting_service.add_segment(con, mid, "krish", "Claude Krish, what is the status?")
            self.assertEqual((final["woke"], final["stored"]), (["claude-krish"], True))
            kept = [r[0] for r in con.execute("SELECT text FROM transcript_segments WHERE meeting_id=?", (mid,))]
            self.assertEqual(kept, ["Claude Krish, what is the status?"])
            self.assertEqual(meeting_service.state(con, mid, "krish")["turn"], final["turn"])               # and the partial and synthesized lines did not even start a turn

    def test_a_typed_message_in_a_group_follows_the_persons_own_addressee(self):
        from app.services import routing_service
        with fresh_database(sample=False), connect() as con:
            human(con, "mira", password=False)
            onboarding_service.add_agent(con, "krish", name="Bo Ring", job_title="Analyst", rank="Analyst", reports_to="claude-krish")
            make_working(con, "claude-krish")
            make_working(con, "bo-ring")
            group = chat_service.create_group(con, "krish", "Crew", ["mira", "claude-krish", "bo-ring"])
            say_ = lambda who, text: routing_service.route_message(con, group["id"], who, text)["to"]
            self.assertEqual(say_("krish", "Bo, what is the status?"), ["bo-ring"])
            self.assertEqual(say_("mira", "Claude Krish, what is the plan?"), ["claude-krish"])
            self.assertEqual(say_("krish", "and the risks?"), ["bo-ring"])                                     # Krish's follow-up stays with Bo
            self.assertEqual(say_("mira", "and the date?"), ["claude-krish"])                                 # Mira's stays with Claude Krish
            self.assertEqual(con.execute("SELECT COUNT(*) FROM routing_context WHERE conversation_id=?", (group["id"],)).fetchone()[0], 2)

    def test_the_segment_route_takes_the_new_fields_and_refuses_other_sources(self):
        from helpers import sign_in, start_app
        starter = start_app()
        self.addCleanup(starter.__exit__, None, None, None)
        krish = sign_in()
        call = krish.post("/api/channels/board:krish/calls").json()
        meeting = call["meeting_id"]
        krish.post(f"/api/calls/{call['id']}/join")
        ok = krish.post(f"/api/meetings/{meeting}/transcript", json={"text": "Claude Krish, hello?", "source": "speech", "final": False})
        self.assertEqual((ok.status_code, ok.json()["ignored"]), (201, "partial"))
        self.assertEqual(krish.post(f"/api/meetings/{meeting}/transcript", json={"text": "hello", "source": "background"}).status_code, 422)
        krish.post(f"/api/calls/{call['id']}/leave")


class Suspension(unittest.TestCase):
    def test_a_suspended_account_cannot_sign_in_and_is_out_everywhere_at_once(self):
        with fresh_database(sample=False):
            with connect() as con:
                human(con, "mira")
                account_service.set_password(con, "krish", PASSWORD)
            with TestClient(app) as client:
                mira = TestClient(app)
                self.assertEqual(mira.post("/api/login", json={"login": "mira", "password": PASSWORD}).status_code, 200)
                self.assertEqual(mira.get("/api/session").json()["authenticated"], True)
                krish = TestClient(app)
                krish.post("/api/login", json={"login": "krish", "password": PASSWORD})
                self.assertEqual(mira.post("/api/admin/accounts/krish/suspend").status_code, 403)         # an ordinary user has no say
                done = krish.post("/api/admin/accounts/mira/suspend", json={"reason": "left the company"})
                self.assertEqual((done.status_code, done.json()["sessions_ended"]), (200, 1))
                self.assertEqual(mira.get("/api/session").json()["authenticated"], False)                   # the open session is dead on its next request
                refused = mira.post("/api/login", json={"login": "mira", "password": PASSWORD})
                self.assertEqual((refused.status_code, "suspended" in refused.json()["detail"]), (422, True))
                wrong = mira.post("/api/login", json={"login": "mira", "password": "wrong password!"})
                self.assertNotIn("suspended", wrong.json()["detail"])                                      # someone guessing is not told the account exists
                self.assertEqual(krish.post("/api/admin/accounts/krish/suspend").status_code, 422)        # not yourself, and not the last administrator
                self.assertEqual(krish.post("/api/admin/accounts/mira/resume").status_code, 200)
                self.assertEqual(mira.post("/api/login", json={"login": "mira", "password": PASSWORD}).status_code, 200)
                self.assertTrue(any(a["login"] == "mira" and not a["suspended"] for a in krish.get("/api/admin/accounts").json()["items"]))


class Csrf(unittest.TestCase):
    def test_a_state_changing_request_from_another_site_is_refused_even_with_the_cookie(self):
        with fresh_database(sample=False):
            with connect() as con:
                account_service.set_password(con, "krish", PASSWORD)
            with TestClient(app, base_url="http://testserver") as c:
                self.assertEqual(c.post("/api/login", json={"login": "krish", "password": PASSWORD}).status_code, 200)
                body = {"title": "A task from another site"}
                evil = c.post("/api/tasks", json=body, headers={"origin": "https://evil.example"})
                self.assertEqual((evil.status_code, "another web page" in evil.json()["detail"]), (403, True))
                self.assertEqual(c.post("/api/tasks", json=body, headers={"sec-fetch-site": "cross-site"}).status_code, 403)
                self.assertNotEqual(c.post("/api/tasks", json=body, headers={"origin": "http://testserver"}).status_code, 403)       # its own pages are fine
                self.assertNotEqual(c.post("/api/tasks", json=body).status_code, 403)                                                # and a script with no Origin
                self.assertEqual(c.get("/api/tasks", headers={"origin": "https://evil.example"}).status_code, 200)                   # reading is not a change (SameSite covers the cookie)
                with mock.patch.dict(os.environ, {"ECHO_ALLOWED_ORIGINS": "https://echo.example.ts.net"}):
                    self.assertNotEqual(c.post("/api/tasks", json=body, headers={"origin": "https://echo.example.ts.net"}).status_code, 403)

    def test_the_cookie_is_secure_behind_tailscale_serve_and_only_from_the_local_computer(self):
        self.assertTrue(config.is_https("http", "127.0.0.1", "https"))
        self.assertFalse(config.is_https("http", "100.64.0.9", "https"))                              # a client on the network cannot claim it
        self.assertTrue(config.is_https("https", "100.64.0.9", ""))
        with mock.patch.dict(os.environ, {"ECHO_HTTPS": "1"}):
            self.assertTrue(config.is_https("http", "100.64.0.9", ""))
        with fresh_database(sample=False):
            with connect() as con:
                account_service.set_password(con, "krish", PASSWORD)
            with TestClient(app, base_url="http://testserver") as c:
                reply = c.post("/api/login", json={"login": "krish", "password": PASSWORD}, headers={"x-forwarded-proto": "https"})
                cookie = reply.headers["set-cookie"].lower()
                self.assertTrue("httponly" in cookie and "samesite=strict" in cookie)
                self.assertNotIn("secure", cookie.replace("samesite", ""))                              # the test client is not 127.0.0.1, so the claim is not believed


class RealServer(unittest.TestCase):
    """The test client above speaks to the app directly. A real server needs a WebSocket library for any of it to work, so this talks to a real uvicorn process over a real socket."""

    def test_the_requirement_is_declared_and_the_health_check_says_when_it_is_missing(self):
        from pathlib import Path
        from app import ops
        self.assertRegex((config.ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8"), r"(?m)^websockets>=")
        with fresh_database(sample=False), connect() as con:
            with mock.patch("importlib.util.find_spec", lambda name, *a: None):
                missing = [c for c in ops.health(con)["checks"] if c["name"] == "Call audio"][0]
            self.assertEqual((missing["ok"], missing["severity"]), (False, "warn"))
            self.assertIn("setup", missing["detail"])                                                    # it says how to fix it
            with mock.patch("importlib.util.find_spec", lambda name, *a: object()):
                self.assertTrue([c for c in ops.health(con)["checks"] if c["name"] == "Call audio"][0]["ok"])

    def test_two_signed_in_people_connect_through_a_real_server_process(self):
        try:
            from websockets.sync.client import connect as ws_connect
        except ImportError:
            self.skipTest("the websockets package is not installed here (run Echo.command setup); this test is run in CI and wherever it is installed")
        import socket
        import subprocess
        import sys
        import tempfile
        import urllib.request
        from pathlib import Path
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, mock.patch.object(config, "DB_PATH", Path(tmp) / "ws.sqlite3"), mock.patch.dict(os.environ, {"ECHO_SAMPLE": "0"}):
            from app.db import session
            session.init_db()
            with connect() as con:
                account_service.set_password(con, "krish", PASSWORD)
                call, mid = crew(con)
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"], cwd=config.ROOT / "backend",
                                      env={**os.environ, "ECHO_DB": str(config.DB_PATH), "ECHO_WORKER": "0", "PYTHONUTF8": "1"}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                for _ in range(100):
                    try:
                        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1).read()
                        break
                    except OSError:
                        time.sleep(0.1)
                cookies = {}
                for who in ("krish", "mira"):
                    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/login", data=json.dumps({"login": who, "password": PASSWORD}).encode(), headers={"Content-Type": "application/json"})
                    cookies[who] = urllib.request.urlopen(req).headers["Set-Cookie"].split(";")[0]
                url = f"ws://127.0.0.1:{port}/api/calls/{call['id']}/signal"
                origin = f"http://127.0.0.1:{port}"
                with ws_connect(url, additional_headers={"Cookie": cookies["krish"], "Origin": origin}) as k, ws_connect(url, additional_headers={"Cookie": cookies["mira"], "Origin": origin}) as m:
                    self.assertEqual(json.loads(k.recv())["type"], "welcome")
                    self.assertEqual(json.loads(k.recv()), {"type": "peer-joined", "person": "mira"})
                    self.assertEqual(json.loads(m.recv())["peers"], ["krish"])
                    k.send(json.dumps({"type": "offer", "to": "mira", "payload": {"sdp": "v=0"}}))
                    self.assertEqual(json.loads(m.recv()), {"type": "offer", "from": "krish", "payload": {"sdp": "v=0"}})
                with self.assertRaises(Exception):
                    with ws_connect(url, additional_headers={"Cookie": cookies["krish"], "Origin": "https://evil.example"}) as bad:
                        bad.recv()
            finally:
                server.kill()
                server.wait()
                server.stdout.close()


if __name__ == "__main__":
    unittest.main()
