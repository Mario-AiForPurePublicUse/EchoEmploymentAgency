"""Provider adapters: one interface for whatever generates text for an employee, so the model, the provider and the runtime can each be swapped.

An adapter declares what it can do (Capabilities) and separates three things that are easy to confuse:
- declared: what the provider is documented to support. Nothing here is believed until it is proven.
- verified: what a contract run actually proved (see tests/unit/test_providers.py). Only the mock adapter has been run so far.
- emulated: what Echo supplies itself because the runtime does not, for example tool calling written as a prompt convention.

Only MockAdapter works: it is deterministic, calls nothing, and keeps each employee's conversation in a session of its own, so many employees can share
one adapter without any of them seeing another's context. Every other kind is a DeclaredAdapter: it lists what the provider is documented to offer and
refuses every call with a Failure that says it is not connected. No account, key, endpoint or network is used.
"""
import hashlib
import itertools
import re
from dataclasses import dataclass, field
from typing import Iterator, Protocol

from app.core import policy
from app.core.errors import Failure


@dataclass(frozen=True)
class Capabilities:
    text: bool = True
    streaming: bool = False
    structured_output: bool = False
    tool_calling: bool = False
    sessions: bool = False
    cancellation: bool = False
    usage_reporting: bool = False
    health: bool = False
    context_tokens: int = 0
    parallel_requests: int = 1
    verified: frozenset = field(default_factory=frozenset)       # capability names proven by a contract run
    emulated: frozenset = field(default_factory=frozenset)       # capability names Echo supplies rather than the runtime

    def trusted(self, name: str) -> bool:
        """Only a verified capability may be relied on."""
        return name in self.verified


@dataclass
class Result:
    text: str
    input_tokens: int
    output_tokens: int
    request_id: str
    finish: str = "stop"


class ProviderAdapter(Protocol):
    kind: str

    def capabilities(self) -> Capabilities: ...
    def health(self) -> dict: ...
    def open_session(self, employee_id: str) -> str: ...
    def close_session(self, session: str) -> None: ...
    def generate(self, session: str, prompt: str, *, request_id: str = "") -> Result: ...
    def stream(self, session: str, prompt: str, *, request_id: str = "") -> Iterator[str]: ...
    def cancel(self, request_id: str) -> bool: ...


def _tokens(text: str) -> int:
    return len(re.findall(r"\S+", text))


class MockAdapter:
    """Deterministic: the reply to a prompt is always the same, built from the prompt and the employee's own earlier turns."""
    kind = "mock"

    def __init__(self, parallel: int = 4):
        self._sessions: dict[str, dict] = {}
        self._ids = itertools.count(1)
        self._cancelled: set[str] = set()
        self._parallel = parallel

    def capabilities(self) -> Capabilities:
        every = frozenset({"text", "streaming", "structured_output", "sessions", "cancellation", "usage_reporting", "health"})
        return Capabilities(text=True, streaming=True, structured_output=True, tool_calling=False, sessions=True, cancellation=True, usage_reporting=True, health=True,
                            context_tokens=8192, parallel_requests=self._parallel, verified=every, emulated=frozenset({"structured_output"}))

    def health(self) -> dict:
        return {"ok": True, "detail": "deterministic mock, no model", "sessions": len(self._sessions)}

    def open_session(self, employee_id: str) -> str:
        sid = f"mock-{next(self._ids)}"
        self._sessions[sid] = {"employee": employee_id, "turns": []}
        return sid

    def close_session(self, session: str) -> None:
        self._sessions.pop(session, None)

    def _session(self, session: str) -> dict:
        if session not in self._sessions:
            raise Failure("provider", "unknown_session", f"Session {session} is not open.", 404)
        return self._sessions[session]

    def _reply(self, s: dict, prompt: str) -> str:
        digest = hashlib.sha256(f"{s['employee']}|{len(s['turns'])}|{prompt}".encode()).hexdigest()[:8]
        return f"[{s['employee']}] heard {len(s['turns'])} earlier turns. Re: {prompt[:40]} ({digest})"

    def generate(self, session: str, prompt: str, *, request_id: str = "") -> Result:
        s = self._session(session)
        text = self._reply(s, prompt)
        s["turns"].append(prompt)
        return Result(text, _tokens(prompt) + sum(_tokens(t) for t in s["turns"][:-1]), _tokens(text), request_id or f"req-{next(self._ids)}")

    def stream(self, session: str, prompt: str, *, request_id: str = "") -> Iterator[str]:
        s = self._session(session)
        text = self._reply(s, prompt)
        s["turns"].append(prompt)
        for word in text.split(" "):
            if request_id in self._cancelled:
                self._cancelled.discard(request_id)
                return
            yield word + " "

    def cancel(self, request_id: str) -> bool:
        self._cancelled.add(request_id)
        return True


# What each provider is documented to offer. Declared only, never verified by Echo, and none of it is connected.
_DECLARED = {
    "anthropic": Capabilities(streaming=True, structured_output=True, tool_calling=True, sessions=False, cancellation=True, usage_reporting=True, health=False, context_tokens=200000, parallel_requests=8),
    "claude-agent-sdk": Capabilities(streaming=True, structured_output=True, tool_calling=True, sessions=True, cancellation=True, usage_reporting=True, health=False, context_tokens=200000),
    "openai-compatible": Capabilities(streaming=True, structured_output=False, tool_calling=False, sessions=False, cancellation=True, usage_reporting=True, health=True),
    "llama.cpp": Capabilities(streaming=True, structured_output=False, tool_calling=False, sessions=False, cancellation=True, usage_reporting=True, health=True),
    "ollama": Capabilities(streaming=True, structured_output=False, tool_calling=False, sessions=False, cancellation=True, usage_reporting=True, health=True),
    "mobile-bridge": Capabilities(streaming=True, structured_output=False, tool_calling=False, sessions=False, cancellation=True, usage_reporting=False, health=True),
}


NOT_DISPATCHED = frozenset({"not_connected", "unknown_kind"})       # failure codes that mean nothing was sent to the provider, so nothing can have been charged


class DeclaredAdapter:
    """A provider Echo knows about but is not connected to. It says what the provider is documented to support and refuses to run."""

    def __init__(self, kind: str):
        if kind not in _DECLARED:
            raise Failure("provider", "unknown_kind", f"{kind} is not a provider kind.", 404)
        self.kind = kind

    def capabilities(self) -> Capabilities:
        return _DECLARED[self.kind]

    def _refuse(self, what: str):
        raise Failure("provider", "not_connected", f"{policy.PROVIDER_KINDS[self.kind]} is not connected: no credentials, endpoint or runtime have been configured, so {what} was not attempted.", 503)

    def health(self) -> dict:
        return {"ok": False, "detail": f"{policy.PROVIDER_KINDS[self.kind]} is not connected."}

    def open_session(self, employee_id: str) -> str:
        self._refuse("opening a session")

    def close_session(self, session: str) -> None:
        return None

    def generate(self, session: str, prompt: str, *, request_id: str = "") -> Result:
        self._refuse("generation")

    def stream(self, session: str, prompt: str, *, request_id: str = "") -> Iterator[str]:
        self._refuse("streaming")

    def cancel(self, request_id: str) -> bool:
        return False


_mock = MockAdapter()


def get_adapter(kind: str) -> ProviderAdapter:
    if kind == "mock":
        return _mock
    return DeclaredAdapter(kind)


def describe() -> list[dict]:
    """Every provider kind with what is declared, what is verified, and whether it is connected. For the administration screen."""
    out = []
    for kind, label in policy.PROVIDER_KINDS.items():
        a = get_adapter(kind)
        c = a.capabilities()
        out.append({"kind": kind, "label": label, "connected": kind == "mock", "health": a.health(), "context_tokens": c.context_tokens, "parallel_requests": c.parallel_requests,
                    "declared": sorted(k for k in ("text", "streaming", "structured_output", "tool_calling", "sessions", "cancellation", "usage_reporting", "health") if getattr(c, k)),
                    "verified": sorted(c.verified), "emulated": sorted(c.emulated)})
    return out
