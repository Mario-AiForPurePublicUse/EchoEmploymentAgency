"""Who is asking, and whether they may."""
from typing import Callable

from fastapi import Depends, Request

from app.core import policy
from app.core.errors import Forbidden


def current_user(request: Request) -> dict:
    """The signed-in account. main.py has already turned away anyone who is not signed in."""
    return request.state.user


def requires(capability: str, message: str) -> Callable[..., dict]:
    """A dependency that lets through only accounts whose role has this capability, and says why otherwise."""
    def check(user: dict = Depends(current_user)) -> dict:
        if not policy.can(user["role"], capability):
            raise Forbidden(message)
        return user
    return check


def idempotency_key(request: Request) -> str | None:
    """The request ID the browser sent, so that sending the same action twice runs it once."""
    return request.headers.get("Idempotency-Key")
