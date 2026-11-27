"""Errors the services raise. main.py turns them into HTTP answers with a plain-English message."""


class NotFound(Exception):
    """The thing asked for does not exist."""


class Invalid(Exception):
    """The request is understood but not allowed or not sensible."""


class Conflict(Exception):
    """The request clashes with the current state, for example something that was already done."""


class Forbidden(Exception):
    """This account is not allowed to do that."""
