"""Echo Employment Agency: the organization and communications interface for Krish and Claude Krish.

It runs the same on macOS and Windows. Start it with scripts/start.sh (macOS) or scripts\\start.cmd (Windows).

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

from app.api.routes import approvals, changelog, chat, health, home, memory, models, people, session, tasks
from app.core import auth, config
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.db.session import connect, init_db

# Windows takes file types from its registry, where .js is sometimes plain text. A browser refuses to run a
# script module that arrives as plain text, so the types the front end needs are fixed here.
for _suffix, _type in ((".js", "text/javascript"), (".css", "text/css"), (".json", "application/json"), (".html", "text/html")):
    mimetypes.add_type(_type, _suffix)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Echo Employment Agency", lifespan=lifespan)

for module in (health, session, people, chat, tasks, approvals, memory, home, models, changelog):
    app.include_router(module.router, prefix="/api")

# What anyone may ask for without signing in: the sign-in itself, and whether the server is up.
OPEN_PATHS = ("/api/session", "/api/login", "/api/logout", "/api/health")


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


@app.exception_handler(RequestValidationError)
async def _bad_request(_request: Request, exc: RequestValidationError):
    first = exc.errors()[0]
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
    if path.startswith("/api/"):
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
