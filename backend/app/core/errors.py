"""Errors the services raise. main.py turns them into HTTP answers with a plain-English message."""


class NotFound(Exception):
    """The thing asked for does not exist."""


class Invalid(Exception):
    """The request is understood but not allowed or not sensible."""


class Conflict(Exception):
    """The request clashes with the current state, for example something that was already done."""


class Forbidden(Exception):
    """This account is not allowed to do that."""


class ExtError(Exception):
    """An error in the assistant API. The assistant gets a stable `code` to act on and a plain-English message, never a stack trace."""

    def __init__(self, code: str, message: str, status: int = 422, **extra):
        super().__init__(message)
        self.code, self.status, self.extra = code, status, extra
