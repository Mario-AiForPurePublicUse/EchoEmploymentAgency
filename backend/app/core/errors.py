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


class Failure(Exception):
    """Something outside the request's control failed (a device, a provider, a mailbox, a queue that is full). It keeps where it failed (`stage`),
    the underlying code, and the cause, so none of them is rewritten as a timeout or an unknown error on the way to the screen or the record."""

    def __init__(self, stage: str, code: str, detail: str, status: int = 503):
        super().__init__(f"[{stage}] {code}: {detail}")
        self.stage, self.code, self.detail, self.status = stage, code, detail, status
