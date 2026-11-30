"""Echo Employment Agency: the organization and communications interface for Krish and Claude Krish.

It runs the same on macOS and Windows. Start it by double-clicking Echo.command (macOS) or Echo.bat (Windows).

Layers, each in its own place:
  authentication   core/auth.py, services/account_service.py, api/routes/session.py
  storage          db/ (tables, the connection, the first-start content)
  communications   services/chat_service.py, api/routes/chat.py
  intelligence     intelligence/ (the one place a model is connected; nothing is connected yet)
The rest are the organization (services/org_service.py), tasks, approvals, memory and the two append-only logs.
"""
import mimetypes
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import (admin, announcements, approvals, assistants, autopilot, calls, changelog, device_bridge, employees, ext_v1, knowledge, meetings, chat, health, home, memory, models,
                            notifications, people, products, projects, registry, session, support, tasks, usage)
from app.core import auth, config
from app.core import policy
from app.core.errors import Conflict, ExtError, Failure, Forbidden, Invalid, NotFound
from app.db.session import connect, init_db

# Windows takes file types from its registry, where .js is sometimes plain text. A browser refuses to run a
# script module that arrives as plain text, so the types the front end needs are fixed here.
for _suffix, _type in ((".js", "text/javascript"), (".css", "text/css"), (".json", "application/json"), (".html", "text/html"), (".webmanifest", "application/manifest+json"), (".png", "image/png")):
    mimetypes.add_type(_type, _suffix)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with connect() as con:                       # expired transcripts go at start-up too, whether or not the worker is on
        from app.services import meeting_service
        meeting_service.purge_expired(con)
    worker = None
    if config.worker_enabled():
        from app.background import Worker
        worker = Worker()
        worker.start()
    yield
    if worker:
        worker.stop()


app = FastAPI(title="Echo Employment Agency", lifespan=lifespan)

for module in (health, session, people, chat, calls, announcements, autopilot, usage, assistants, support, meetings, tasks, approvals, memory, home, models, changelog,
               employees, registry, products, notifications, knowledge, projects, admin):
    app.include_router(module.router, prefix="/api")
app.include_router(ext_v1.router, prefix="/api")          # the AiNanban API has its own token authentication and its own error envelope
app.include_router(device_bridge.router, prefix="/api")   # the device bridge has its own credential: a bearer token for one approved device

# What anyone may ask for without signing in: the sign-in itself, and whether the server is up.
OPEN_PATHS = ("/api/session", "/api/login", "/api/logout", "/api/health", "/api/version")
EXT_PREFIX = "/api/ext/v1/"        # the assistant API: bearer tokens, not the browser cookie
DEVICE_PREFIX = "/api/device/v1/"  # the device bridge: a device credential, not the browser cookie


def _answer(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


@app.exception_handler(NotFound)
async def _not_found(_request: Request, exc: NotFound):
    return _answer(404, str(exc))


@app.exception_handler(Invalid)
async def _invalid(_request: Request, exc: Invalid):
    return _answer(422, str(exc))


@app.exception_handler(Conflict)
async def _conflict(_request: Request, exc: Conflict):
    return _answer(409, str(exc))


@app.exception_handler(Forbidden)
async def _forbidden(_request: Request, exc: Forbidden):
    return _answer(403, str(exc))


@app.exception_handler(Failure)
async def _failure(_request: Request, exc: Failure):
    """A failure keeps where it happened and its code, so a screen or a device can show the real cause and never a generic one."""
    return JSONResponse({"detail": exc.detail, "stage": exc.stage, "code": exc.code}, status_code=exc.status)


def _ext_answer(status: int, code: str, message: str, **extra) -> JSONResponse:
    return JSONResponse({"ok": False, "error": {"code": code, "message": message, **extra}, "protocol_version": policy.PROTOCOL_VERSION}, status_code=status)


@app.exception_handler(ExtError)
async def _ext_error(_request: Request, exc: ExtError):
    return _ext_answer(exc.status, exc.code, str(exc), **exc.extra)


@app.exception_handler(OverflowError)
async def _too_big(request: Request, _exc: OverflowError):
    """A number too large for the database can match nothing, so it is answered as one: not found."""
    if request.url.path.startswith(EXT_PREFIX):
        return _ext_answer(404, "not_found", "There is nothing with that number.")
    return _answer(404, "There is nothing with that number.")


@app.exception_handler(RequestValidationError)
async def _bad_request(request: Request, exc: RequestValidationError):
    first = exc.errors()[0]
    if first["type"] == "json_invalid":
        message = "The request body is not valid JSON."
        return _ext_answer(422, "invalid_request", message) if request.url.path.startswith(EXT_PREFIX) else _answer(422, message)
    if request.url.path.startswith(EXT_PREFIX):
        return _ext_answer(422, "invalid_request", f"{str(first['loc'][-1]).replace('_', ' ').capitalize()}: {first['msg']}")
    field = str(first["loc"][-1]).replace("_", " ").capitalize()
    kind, limit = first["type"], (first.get("ctx") or {}).get("max_length")
    if kind == "string_pattern_mismatch":
        return _answer(422, f"{field}: use only letters, numbers and . _ : / - with no spaces.")
    if kind == "string_too_short":
        return _answer(422, f"{field} cannot be empty. Type something first.")
    if kind == "string_too_long":
        return _answer(422, f"{field} is too long. Keep it to {limit} characters or fewer.")
    if kind == "too_short":
        return _answer(422, f"{field}: choose at least one.")
    if kind == "missing":
        return _answer(422, f"{field} is required.")
    if kind in ("literal_error", "enum"):
        return _answer(422, f"{field}: choose one of the listed options.")
    return _answer(422, f"{field}: {first['msg']}")


@app.middleware("http")
async def sign_in_gate(request: Request, call_next):
    """Every call to the API needs the cookie a correct password earns, apart from the sign-in itself.
    The page and its scripts are only the shell, so they are open. Everything they show comes through the API."""
    path = request.url.path
    request.state.user = None
    if path.startswith("/api/") and not path.startswith(EXT_PREFIX) and not path.startswith(DEVICE_PREFIX):
        with connect() as con:
            request.state.user = auth.user_for_token(con, request.cookies.get(auth.COOKIE))
        if request.state.user is None and path not in OPEN_PATHS:
            return _answer(401, "Sign in first.")
    return await call_next(request)


@app.middleware("http")
async def no_cache(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


app.mount("/", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
