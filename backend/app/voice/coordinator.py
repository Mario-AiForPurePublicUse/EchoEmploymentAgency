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

MAX_AGENT_CHAIN = 2
COOLDOWN_SECONDS = 6.0
MIN_RELEVANCE = 0.7
REPEAT_SIMILARITY = 0.6
PRIORITY = {"addressed": 100, "coordinator": 50, "invited": 30, "volunteer": 10}
ROOM_WORDS = re.compile(r"\b(everyone|everybody|team|folks|all of you|we)\b", re.I)


@dataclass
class Agent:
    id: str
    name: str
    coordinator: bool = False
    connected: bool = True
    muted: bool = False
    working: bool = False

    def names(self) -> list[str]:
        parts = self.name.split()
        return [self.name, parts[0]] if len(parts) > 1 else [self.name]


@dataclass
class Pending:
    agent: str
    text: str
    turn: int
    priority: int
    order: int


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", text.lower()))


def similar(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa | wb else 0.0


class Coordinator:
    def __init__(self, agents: list[Agent], clock=time.monotonic, max_chain: int = MAX_AGENT_CHAIN, cooldown: float = COOLDOWN_SECONDS):
        self.agents = {a.id: a for a in agents}
        self.clock, self.max_chain, self.cooldown = clock, max_chain, cooldown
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

    # --- who hears what ----------------------------------------------------------------------------------
    def addressed(self, text: str, speaker: str = "") -> list[str]:
        found = []
        for a in self.agents.values():
            if a.id != speaker and a.connected and not a.muted and any(re.search(rf"\b{re.escape(n)}\b", text, re.I) for n in a.names()):
                found.append(a.id)
        return found

    def _wake(self, agent: str, reason: str) -> dict:
        self.woken[agent] = {"turn": self.turn, "reason": reason, "proposed": False}
        return {"do": "wake", "agent": agent, "turn": self.turn, "reason": reason}

    def hear(self, speaker: str, text: str, human: bool = True) -> list[dict]:
        """A finished utterance. Returns which agents to wake. An agent's own words never wake that agent."""
        actions = []
        if human:
            if self.floor == speaker:
                self.floor = None
            self.turn += 1
            self.chain = 0
            self.woken = {}
            self.queue = []
            named = self.addressed(text)
            for a in named:
                actions.append(self._wake(a, "addressed"))
            if not named and ("?" in text or ROOM_WORDS.search(text)):
                lead = next((a for a in self.agents.values() if a.coordinator and a.connected and not a.muted), None)
                if lead:
                    actions.append(self._wake(lead.id, "coordinator"))
            return actions
        if self.chain >= self.max_chain:
            return [{"do": "drop", "agent": speaker, "reason": "loop guard"}] if self.addressed(text, speaker) else []
        for a in self.addressed(text, speaker):
            actions.append(self._wake(a, "addressed_by_agent"))
        return actions

    def invite(self, agent: str) -> list[dict]:
        """The coordinator asks another agent to contribute. It does not need a high relevance, but it is not a priority."""
        return [self._wake(agent, "invited")] if agent in self.agents and self.agents[agent].connected and not self.agents[agent].muted else []

    def request_attention(self, agent: str) -> list[dict]:
        """A person asks an agent for its attention, the way a raised hand does."""
        a = self.agents.get(agent)
        if a is None or not a.connected or a.muted:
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
        if a is None or not a.connected or a.muted:
            return [{"do": "drop", "agent": agent, "reason": "not available"}]
        if not text.strip():
            return [{"do": "drop", "agent": agent, "reason": "nothing to add"}]
        if turn != self.turn:
            return [{"do": "drop", "agent": agent, "reason": "stale"}]
        why = self.woken.get(agent, {}).get("reason", "volunteer")
        by_human = why in ("addressed", "coordinator", "invited")
        if self.chain >= self.max_chain and not by_human:
            return [{"do": "drop", "agent": agent, "reason": "loop guard"}]
        if why == "volunteer" and not a.coordinator and relevance < MIN_RELEVANCE:
            return [{"do": "drop", "agent": agent, "reason": "not relevant"}]
        if why != "addressed" and self.clock() - self.last_spoke.get(agent, -1e9) < self.cooldown:
            return [{"do": "drop", "agent": agent, "reason": "cooldown"}]
        if why != "addressed" and self.last_text and similar(text, self.last_text) >= REPEAT_SIMILARITY:      # a person who asks for something again gets it again
            return [{"do": "drop", "agent": agent, "reason": "repeats"}]
        if agent in self.woken:
            self.woken[agent]["proposed"] = True
        priority = PRIORITY["addressed"] if why in ("addressed", "addressed_by_agent") else PRIORITY["coordinator"] if a.coordinator else PRIORITY["invited"] if why == "invited" else PRIORITY["volunteer"]
        self._order += 1
        self.queue.append(Pending(agent, text, turn, priority, self._order))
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
            self.floor, self.last_text = best.agent, best.text
            self.speaking_token[best.agent] = self.token
            actions.append({"do": "speak", "agent": best.agent, "text": best.text, "turn": best.turn, "token": self.token})
            break
        return actions

    # --- what each agent is doing, for the screen -----------------------------------------------------------------
    def set_working(self, agent: str, on: bool) -> None:
        if agent in self.agents:
            self.agents[agent].working = on

    def activity(self, agent: str) -> str:
        a = self.agents[agent]
        if not a.connected:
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
