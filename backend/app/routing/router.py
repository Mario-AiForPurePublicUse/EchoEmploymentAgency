"""Who a spoken or written line is for. A pure function: it reads a line, the people present and who was being spoken to, and returns a decision.
It calls no model and touches no database, which is what makes every rule below testable.

The rules, in the order they are applied:
1. Audio that did not come from an authenticated participant (background sound, a speaker's own output) never routes anywhere.
2. A line is *addressed* to someone only when it speaks to them: an @mention, a name at the start (after a greeting such as "hey" or "thanks"), or a
   name used as a vocative ("Ana, ..." or "..., Ana?"). Mentioning someone ("I asked Bo yesterday", "tell Ana the plan") does not address them.
3. A line addressed to one employee goes to that employee only. Others stay silent unless the coordinator invites them.
4. A line addressed to several people, or to everyone ("everyone", "each of you", "team"), is answered by each in turn, one at a time.
5. A name that fits more than one person is not guessed: the decision asks for clarification and nobody is woken.
6. A follow-up (a question or request with no name) goes to whoever was being spoken to, until the speaker addresses someone else.
7. A question or request to the room with nobody addressed goes to the meeting coordinator.
8. A statement that is not a request wakes no one.
Separate permissions decide what each target may then do: hear, receive context, speak, act.
"""
import re
from dataclasses import dataclass, field

GREETING = r"(?:hey|hi|hello|ok|okay|so|and|well|please|thanks|thank you|thank|right|now)"
GROUP_WORDS = r"(?:everyone|everybody|all of you|each of you|you all|you guys|team|folks)"
REQUEST_START = re.compile(r"(?:^|[,:;]|\band)\s*\W*(?:please|can you|could you|would you|will you|do you|are you|is there|tell|ask|get|help|fix|start|stop|open|close|give|show|check|find|make|send|write|run|"
                           r"update|add|remove|draft|review|explain|summari[sz]e|list|create|prepare|schedule|look|investigate|research|let's|what|why|how|when|where|who|which)\b(?!\s+(?:time|date|of|is|was|were|has|had|are)\b)", re.I)
HELLO = r"(?:hey|hi|hello|ok|okay|yo)"
WE_REQUEST = re.compile(r"\bwe\s+(?:should|need to|must|have to|ought to)\b|\blet's\b|\b(?:can|shall|should|do|did|could|would)\s+we\b", re.I)


@dataclass
class Entry:
    """One person who can be addressed. `names` are every way people may call them: full name, first name, aliases, titles."""
    id: str
    names: list[str]
    kind: str = "agent"
    available: bool = True
    coordinator: bool = False
    hear: bool = True
    context: bool = True
    speak: bool = True
    act: bool = False


@dataclass
class Decision:
    kind: str                                  # deliver | sequential | clarify | coordinator | none
    targets: list[dict] = field(default_factory=list)   # [{"id", "reason", "may_speak", "may_act", "context"}]
    reason: str = ""
    candidates: list[str] = field(default_factory=list)  # for clarify: who the name could mean
    addressee: str | None = None               # who is now being spoken to, kept for the next line

    def ids(self) -> list[str]:
        return [t["id"] for t in self.targets]


def _name_pattern(name: str) -> str:
    return rf"(?<!\w)@?{re.escape(name)}(?!\w)"


def _find(text: str, entries: list[Entry]) -> list[dict]:
    """Every use of a person's name in the line. Longer names are tried first, so "Claude Krish" is one person, not "Claude"."""
    spans, found = [], []
    pairs = sorted(((n, e) for e in entries for n in e.names if n.strip()), key=lambda p: -len(p[0]))
    for name, e in pairs:
        for m in re.finditer(_name_pattern(name), text, re.I):
            if any(m.start() < b and m.end() > a for a, b in spans):
                continue
            spans.append((m.start(), m.end()))
            found.append({"entry": e, "name": name, "start": m.start(), "end": m.end(), "at_sign": text[m.start()] == "@"})
    return sorted(found, key=lambda f: f["start"])


def _addresses(text: str, f: dict, all_names: list[str]) -> bool:
    """Is this use of a name speaking to that person? An @mention; a name followed by a comma or colon at the start of a sentence or in a list of names ("Ana and Bo,
    ..."); a name closing the line after a comma; or the first word of a line that is a request or opens with hey, hi or hello. "Ola shipped it yesterday",
    "Claude, Ola is blocked" and "Thanks Claude for that" only mention people."""
    if f["at_sign"]:
        return True
    before, after = text[:f["start"]], text[f["end"]:]
    first = re.sub(rf"^\W*(?:{GREETING}\W+)*", "", before, flags=re.I).strip(" ,.;:-\u2014") == ""      # nothing but greetings in front of it
    names = "|".join(re.escape(n) for n in sorted(all_names, key=len, reverse=True))
    lead = re.sub(rf"^\W*(?:{GREETING}\W+)*", "", before, flags=re.I)
    for n in sorted(all_names, key=len, reverse=True):
        lead = re.sub(_name_pattern(n), " ", lead, flags=re.I)
    opens = re.sub(r"\b(?:and)\b|[&,;:\s.\u2014-]", "", lead, flags=re.I) == ""                      # only greetings and earlier names in front
    called = bool(re.match(r"^\s*[,:]", after)) or bool(names and re.match(rf"^(?:\s*(?:,|and|&)\s*(?:{names}))+\s*[,:]", after, re.I))
    if opens and called:
        return True
    if re.match(r"^\s*[,:]", after) and re.search(r"(?:^|[.!?;])\s*$", before.rstrip(" ,")):
        return True                                                                    # "Thanks. Ana, can you ..."
    if first and (is_request(text) or re.match(rf"^\W*{HELLO}\W+$", before, re.I)):
        return True
    return bool(re.match(r"^\s*[?!.]?\s*$", after) and before.rstrip().endswith(","))


def is_request(text: str) -> bool:
    """A question or a request, as opposed to a plain statement."""
    return "?" in text or bool(REQUEST_START.search(text)) or bool(WE_REQUEST.search(text))


def route(text: str, speaker: str, entries: list[Entry], *, current: str | None = None, source: str = "human") -> Decision:
    """Decide who `text` is for. `entries` are the people present (the speaker is ignored as a target). `current` is who the speaker was last talking to."""
    if source != "human":
        return Decision("none", reason="This did not come from an authenticated person speaking, so it is not routed (background audio and synthesized speech never trigger anyone).")
    people = [e for e in entries if e.id != speaker]
    by_id = {e.id: e for e in people}

    def target(e: Entry, why: str) -> dict:
        return {"id": e.id, "reason": why, "may_speak": e.speak, "may_act": e.act and is_request(text), "context": e.context}

    def usable(e: Entry) -> bool:
        return e.kind == "agent" and e.available and e.hear

    uses = _find(text, people)
    names = [n for e in people for n in e.names]
    if re.search(rf"^\W*(?:{GREETING}\W+)*{GROUP_WORDS}\b(?:\s*[,:]|(?=.*\?)|(?=\s+(?:please|can|could|would|should|let's|we)\b))", text, re.I) and not any(_addresses(text, f, names) for f in uses):
        everyone = [e for e in people if usable(e)]
        everyone.sort(key=lambda e: (not e.coordinator, e.id))                      # the coordinator speaks first, then in a fixed order
        return Decision("sequential", [target(e, "group request") for e in everyone], "Addressed to everyone: each answers in turn, one at a time.", addressee=None) if everyone else Decision("none", reason="Addressed to everyone, but nobody is available.")
    addressed = [f for f in uses if _addresses(text, f, names)]
    if addressed:
        by_text: dict[str, list[Entry]] = {}
        for f in addressed:
            by_text.setdefault(f["name"].lower(), [])
            if f["entry"] not in by_text[f["name"].lower()]:
                by_text[f["name"].lower()].append(f["entry"])
        for name, who in by_text.items():                                         # one word that fits more than one person: ask, never guess
            owners = {e.id for e in people if name in {n.lower() for n in e.names}}
            if len(owners) > 1:
                return Decision("clarify", candidates=sorted(owners), reason=f"“{name}” could mean {len(owners)} people. Nobody was woken. Ask who is meant.")
        chosen: list[Entry] = []
        for f in addressed:
            if f["entry"] not in chosen:
                chosen.append(f["entry"])
        agents = [e for e in chosen if usable(e)]
        if not agents:
            first = chosen[0]
            lead = next((e for e in people if e.coordinator and usable(e)), None)
            if first.kind == "agent" and lead and is_request(text):          # the one asked cannot answer, so the coordinator can say so instead of leaving it unanswered
                return Decision("coordinator", [target(lead, "coordinator")], f"{first.id} cannot hear right now, so the meeting coordinator takes it.", addressee=lead.id)
            return Decision("none", reason=f"Addressed to {first.id}, who {'is a person' if first.kind == 'human' else 'cannot hear right now (muted, disconnected or without permission)'}.", addressee=first.id)
        return Decision("deliver" if len(agents) == 1 else "sequential", [target(e, "addressed") for e in agents],
                        "Addressed by name." if len(agents) == 1 else "Several people were addressed: they answer in turn.", addressee=agents[-1].id if len(agents) == 1 else None)
    if not is_request(text):
        return Decision("none", reason="A statement, not a request: nobody is woken.", addressee=current)
    if current and current in by_id and usable(by_id[current]):
        return Decision("deliver", [target(by_id[current], "follow-up")], "A follow-up goes to whoever was being spoken to.", addressee=current)
    lead = next((e for e in people if e.coordinator and usable(e)), None)
    if lead:
        return Decision("coordinator", [target(lead, "coordinator")], "Nobody was addressed, so the meeting coordinator takes it.", addressee=lead.id)
    return Decision("none", reason="Nobody was addressed and no coordinator is available.")
