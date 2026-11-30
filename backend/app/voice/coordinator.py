"""The group conversation coordinator: one place that decides when agents listen, prepare, and speak.

Rules it enforces
- Only one AI agent speaks at a time. Anyone else who has something ready waits in a queue, in priority order.
- A human starting to speak cancels the agent who is speaking and clears the queue. A response prepared for an earlier turn is
  stale and is dropped, so nothing outdated is ever spoken.
- An agent is woken only when its name is used, or (for the coordinator, Claude Krish) when a question is put to the room. Other
  agents stay quiet unless named or invited. Not every statement wakes every agent.
- An agent that has nothing useful to add says nothing: an empty answer is dropped, and one that is not relevant enough is dropped.
- An agent never reacts to its own voice, and agents cannot trigger each other in a loop: after MAX_AGENT_CHAIN agent turns in a row
  with no human in between, further agent replies are dropped. Repeating what was just said is dropped. A cooldown stops one agent
  from talking over and over.
- Every response carries the turn number it was prepared for and a token, so it can be cancelled at any moment, including mid-speech.

It holds no audio and calls no model. The real-time layer feeds it events (`hear`, `start_speaking`, `propose`, `finished`) and carries out
the actions it returns: ("speak", ...), ("cancel", ...), ("wake", ...), ("drop", ...). That is also what makes it testable without audio.
"""
import re
import time
from dataclasses import dataclass, field

from app.routing import router

MAX_AGENT_CHAIN = 2
SPEAKING_LEASE_SECONDS = 45.0       # the longest one turn of speech may last before the floor is taken back
QUEUE_TTL_SECONDS = 20.0            # a prepared response that has waited this long is stale
COOLDOWN_SECONDS = 6.0
MIN_RELEVANCE = 0.7
REPEAT_SIMILARITY = 0.6
PRIORITY = {"addressed": 100, "coordinator": 50, "invited": 30, "volunteer": 10}


@dataclass
class Agent:
    id: str
    name: str
    coordinator: bool = False
    connected: bool = True
    muted: bool = False
    working: bool = False       # busy on something now (an activity), not whether it may work: that is `active`
    active: bool = True         # the employee is Active and activation is on. An agent that is not active cannot be woken or speak
    aliases: tuple = ()
    may_speak: bool = True      # permission to speak is separate from permission to hear. Without it, an agent can prepare and ask, not speak.
    may_act: bool = False
    revoked: bool = False       # access withdrawn: it cannot be woken or speak, and anything it was saying is cut off

    def names(self) -> list[str]:
        parts = self.name.split()
        return [self.name, *( [parts[0]] if len(parts) > 1 else [] ), *self.aliases]

    def available(self) -> bool:
        return self.connected and not self.muted and not self.revoked and self.active


@dataclass
class Pending:
    agent: str
    text: str
    turn: int
    priority: int
    order: int
    at: float = 0.0


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", text.lower()))


def similar(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa | wb else 0.0


class Coordinator:
    def __init__(self, agents: list[Agent], clock=time.monotonic, max_chain: int = MAX_AGENT_CHAIN, cooldown: float = COOLDOWN_SECONDS,
                 lease: float = SPEAKING_LEASE_SECONDS, queue_ttl: float = QUEUE_TTL_SECONDS):
        self.agents = {a.id: a for a in agents}
        self.clock, self.max_chain, self.cooldown = clock, max_chain, cooldown
        self.lease, self.queue_ttl = lease, queue_ttl
        self.addressees: dict[str, str | None] = {}   # for each person, who they are speaking to now; their follow-up with no name goes to them, and nobody else's does
        self.floor_since = 0.0                   # when the current speaker took the floor, for the speaking lease
        self.sequence: dict[str, int] = {}       # the order a group request is answered in
        self.pending_permission: dict[str, tuple] = {}
        self.humans: list[router.Entry] = []     # the people in the room, so naming one of them is not mistaken for a question to the room
        self.turn = 0                       # raised each time a human starts or finishes speaking, so older responses go stale
        self.floor: str | None = None       # who is speaking now: an agent or a human
        self.token = 0
        self.queue: list[Pending] = []
        self.chain = 0                      # agent turns since a human last spoke
        self.last_spoke: dict[str, float] = {}
        self.last_text = ""
        self.woken: dict[str, dict] = {}    # agent -> {"turn", "reason", "proposed"} for the current turn
        self._order = 0
        self.speaking_token: dict[str, int] = {}
        self.requests: dict[str, float] = {}     # who has asked for the floor (raised a hand), and when

    # --- who hears what ----------------------------------------------------------------------------------
    def entries(self) -> list[router.Entry]:
        return [router.Entry(a.id, a.names(), "agent", a.available(), a.coordinator, True, True, a.may_speak, a.may_act) for a in self.agents.values()] + list(self.humans)

    def addressed(self, text: str, speaker: str = "") -> list[str]:
        """Agents the line speaks to by name (never one that merely appears in it). An unavailable agent is left out."""
        people = [e for e in self.entries() if e.id != speaker]
        names = [n for e in people for n in e.names]
        found = [f["entry"].id for f in router._find(text, people) if router._addresses(text, f, names) and f["entry"].available]
        return list(dict.fromkeys(found))

    def _wake(self, agent: str, reason: str) -> dict:
        self.woken[agent] = {"turn": self.turn, "reason": reason, "proposed": False}
        return {"do": "wake", "agent": agent, "turn": self.turn, "reason": reason}

    def hear(self, speaker: str, text: str, human: bool = True) -> list[dict]:
        """A finished utterance by a person (human=True) or by an employee. Returns which agents to wake. Only a person's words wake anyone: an employee's words, its own or
        another's, never do, so no chain of employees can start without a person, and nothing an employee says (or a voice reads out) is an instruction to another."""
        actions = []
        if human:
            if self.floor == speaker:
                self.floor = None
            self.turn += 1
            self.chain = 0
            self.woken = {}
            self.queue = []
            decision = router.route(text, speaker, self.entries(), current=self.addressees.get(speaker))
            if decision.kind == "clarify":
                return [{"do": "clarify", "candidates": decision.candidates, "reason": decision.reason}]
            if decision.kind == "sequential":
                self.addressees[speaker] = None
            elif decision.addressee is not None:
                self.addressees[speaker] = decision.addressee
            self.sequence = {t["id"]: i for i, t in enumerate(decision.targets)}
            for t in decision.targets:
                why = {"coordinator": "coordinator", "group request": "group"}.get(t["reason"], "addressed")
                actions.append({**self._wake(t["id"], why), "may_speak": t["may_speak"], "may_act": t["may_act"], "context": t["context"]})
            return actions
        if self.addressed(text, speaker):             # an employee that names another is heard by the room, and wakes nobody: only a person, or a structured invitation, does
            return [{"do": "drop", "agent": speaker, "reason": "an employee cannot wake another by speaking its name"}]
        return actions

    def invite(self, agent: str) -> list[dict]:
        """The coordinator asks another agent to contribute. It does not need a high relevance, but it is not a priority."""
        return [self._wake(agent, "invited")] if agent in self.agents and self.agents[agent].available() else []

    def request_attention(self, agent: str) -> list[dict]:
        """A person asks an agent for its attention, the way a raised hand does."""
        a = self.agents.get(agent)
        if a is None or not a.available():
            return [{"do": "drop", "agent": agent, "reason": "not available"}]
        return [self._wake(agent, "addressed")]

    def start_speaking(self, speaker: str) -> list[dict]:
        """A human has started to speak: whoever is speaking is cut off at once, and everything prepared is stale."""
        actions = []
        if self.floor in self.agents:
            actions.append({"do": "cancel", "agent": self.floor, "token": self.speaking_token.get(self.floor, self.token), "reason": "interrupted"})
        for p in self.queue:
            actions.append({"do": "drop", "agent": p.agent, "reason": "interrupted"})
        self.queue, self.floor = [], speaker
        self.turn += 1
        self.chain = 0
        self.woken = {}
        return actions

    # --- when an agent has something to say --------------------------------------------------------------------
    def propose(self, agent: str, text: str, turn: int, relevance: float = 1.0) -> list[dict]:
        a = self.agents.get(agent)
        if a is None or not a.connected or a.muted or a.revoked or not a.active:
            return [{"do": "drop", "agent": agent, "reason": "revoked" if a and a.revoked else "not active" if a and not a.active else "not available"}]
        if not text.strip():
            return [{"do": "drop", "agent": agent, "reason": "nothing to add"}]
        if turn != self.turn:
            return [{"do": "drop", "agent": agent, "reason": "stale"}]
        if a.revoked:
            return [{"do": "drop", "agent": agent, "reason": "revoked"}]
        if not a.may_speak:                          # it may prepare an answer and ask; a person decides whether it may say it
            self.pending_permission[agent] = (text, turn, relevance)
            return [{"do": "request_permission", "agent": agent, "text": text, "turn": turn}]
        why = self.woken.get(agent, {}).get("reason", "volunteer")
        by_human = why in ("addressed", "coordinator", "invited", "group")
        if self.chain >= self.max_chain and not by_human:
            return [{"do": "drop", "agent": agent, "reason": "loop guard"}]
        if why in ("volunteer", "group") and not a.coordinator and relevance < MIN_RELEVANCE:
            return [{"do": "drop", "agent": agent, "reason": "not relevant"}]
        if why != "addressed" and self.clock() - self.last_spoke.get(agent, -1e9) < self.cooldown:
            return [{"do": "drop", "agent": agent, "reason": "cooldown"}]
        if why != "addressed" and self.last_text and similar(text, self.last_text) >= REPEAT_SIMILARITY:      # a person who asks for something again gets it again
            return [{"do": "drop", "agent": agent, "reason": "repeats"}]
        if agent in self.woken:
            self.woken[agent]["proposed"] = True
        priority = PRIORITY["addressed"] if why in ("addressed", "addressed_by_agent") else PRIORITY["coordinator"] if a.coordinator else PRIORITY["invited"] if why in ("invited", "group") else PRIORITY["volunteer"]
        self._order += 1
        self.queue.append(Pending(agent, text, turn, priority, self.sequence.get(agent, 10_000 + self._order), self.clock()))
        return self._advance()

    def finished(self, agent: str) -> list[dict]:
        """An agent finished speaking. The next ready response, if still current, may now go."""
        if self.floor == agent:
            self.floor = None
            self.chain += 1
            self.last_spoke[agent] = self.clock()
            self.speaking_token.pop(agent, None)
        return self._advance()

    def _advance(self) -> list[dict]:
        actions = []
        if self.floor is not None:
            return actions
        while self.queue:
            self.queue.sort(key=lambda p: (-p.priority, p.order))
            best = self.queue.pop(0)
            if best.turn != self.turn:
                actions.append({"do": "drop", "agent": best.agent, "reason": "stale"})
                continue
            if best.priority < PRIORITY["addressed"] and self.last_text and similar(best.text, self.last_text) >= REPEAT_SIMILARITY:
                actions.append({"do": "drop", "agent": best.agent, "reason": "repeats"})
                continue
            self.token += 1
            self.floor_since = self.clock()
            self.floor, self.last_text = best.agent, best.text
            self.speaking_token[best.agent] = self.token
            actions.append({"do": "speak", "agent": best.agent, "text": best.text, "turn": best.turn, "token": self.token})
            break
        return actions

    # --- the speaking floor: leases, expiry, disconnection and revoked access ---------------------------------------
    def tick(self) -> list[dict]:
        """Called regularly. Takes the floor back from a speaker who has gone past the lease, and drops responses that waited too long."""
        actions = []
        if self.floor in self.agents and self.clock() - self.floor_since > self.lease:
            who = self.floor
            actions.append({"do": "cancel", "agent": who, "token": self.speaking_token.get(who, self.token), "reason": "speaking lease ended"})
            self.floor = None
            self.speaking_token.pop(who, None)
            self.last_spoke[who] = self.clock()
        keep = []
        for p in self.queue:
            (actions.append({"do": "drop", "agent": p.agent, "reason": "expired"}) if self.clock() - p.at > self.queue_ttl else keep.append(p))
        self.queue = keep
        return actions + self._advance()

    def _remove(self, agent: str, reason: str) -> list[dict]:
        actions = []
        if self.floor == agent:
            actions.append({"do": "cancel", "agent": agent, "token": self.speaking_token.pop(agent, self.token), "reason": reason})
            self.floor = None
        for p in [p for p in self.queue if p.agent == agent]:
            actions.append({"do": "drop", "agent": agent, "reason": reason})
        self.queue = [p for p in self.queue if p.agent != agent]
        self.woken.pop(agent, None)
        self.pending_permission.pop(agent, None)
        return actions + self._advance()

    def disconnect(self, agent: str) -> list[dict]:
        """The participant left or lost connection: whatever it was saying stops and its queued answers are dropped, so the floor never sits with someone who is gone."""
        if agent in self.agents:
            self.agents[agent].connected = False
        return self._remove(agent, "disconnected")

    def reconnect(self, agent: str) -> None:
        if agent in self.agents:
            self.agents[agent].connected = True

    def revoke(self, agent: str) -> list[dict]:
        """Access withdrawn. It can no longer be woken, queue or speak, and the token of anything in flight is gone, so late audio is refused."""
        if agent in self.agents:
            self.agents[agent].revoked = True
            self.agents[agent].may_speak = False
        return self._remove(agent, "revoked")

    def grant_speak(self, agent: str) -> list[dict]:
        """A manager lets an agent speak. A response it prepared for the current turn goes into the queue; an older one is dropped."""
        if agent not in self.agents or self.agents[agent].revoked:
            return [{"do": "drop", "agent": agent, "reason": "revoked" if agent in self.agents else "not available"}]
        self.agents[agent].may_speak = True
        held = self.pending_permission.pop(agent, None)
        return self.propose(agent, *held) if held else []

    # --- what a moderator and the room can see and do with the floor ----------------------------------------------
    def request_floor(self, who: str) -> list[dict]:
        self.requests[who] = self.clock()
        return [{"do": "floor_requested", "person": who}]

    def clear_requests(self, who: str | None = None) -> int:
        n = len(self.requests) if who is None else int(who in self.requests)
        self.requests = {} if who is None else {k: v for k, v in self.requests.items() if k != who}
        return n

    def interrupt(self) -> list[dict]:
        """A moderator cuts off whoever is speaking, and everything waiting to be said. Nothing prepared for before this moment is spoken after it."""
        actions = []
        if self.floor in self.agents:
            actions.append({"do": "cancel", "agent": self.floor, "token": self.speaking_token.pop(self.floor, self.token), "reason": "interrupted by a moderator"})
        actions += [{"do": "drop", "agent": p.agent, "reason": "interrupted by a moderator"} for p in self.queue]
        self.queue, self.floor = [], None
        self.turn += 1
        self.woken = {}
        return actions

    def revoke_floor(self, agent: str) -> list[dict]:
        """The permission to speak is withdrawn (it can be granted again). Whatever it was saying stops and its audio in flight is refused."""
        if agent in self.agents:
            self.agents[agent].may_speak = False
        self.pending_permission.pop(agent, None)
        self.requests.pop(agent, None)
        return self._remove(agent, "floor revoked")

    def view(self) -> dict:
        left = max(0.0, self.lease - (self.clock() - self.floor_since)) if self.floor in self.agents else None
        return {"speaker": self.floor, "generation": self.token, "lease_seconds_left": None if left is None else round(left, 1), "turn": self.turn,
                "queue": [{"agent": p.agent, "waited_seconds": round(self.clock() - p.at, 1)} for p in sorted(self.queue, key=lambda p: (-p.priority, p.order))],
                "requests": [{"person": k, "waited_seconds": round(self.clock() - v, 1)} for k, v in sorted(self.requests.items(), key=lambda kv: kv[1])],
                "waiting_for_permission": sorted(self.pending_permission)}

    def is_current(self, agent: str, token: int) -> bool:
        """Is this audio still the one the floor was given for? Late or cancelled audio fails this and must not be played."""
        return self.floor == agent and self.speaking_token.get(agent) == token

    # --- what each agent is doing, for the screen -----------------------------------------------------------------
    def set_working(self, agent: str, on: bool) -> None:
        if agent in self.agents:
            self.agents[agent].working = on

    def activity(self, agent: str) -> str:
        a = self.agents[agent]
        if not a.connected or a.revoked:
            return "disconnected"
        if a.muted:
            return "muted"
        if self.floor == agent:
            return "speaking"
        if a.working:
            return "working"
        woken = self.woken.get(agent)
        if woken and woken["turn"] == self.turn and not woken["proposed"]:
            return "preparing"
        if any(p.agent == agent for p in self.queue):
            return "waiting"
        return "listening"
