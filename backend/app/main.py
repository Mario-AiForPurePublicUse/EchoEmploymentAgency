"""Echo Employment Agency: the communications and tasks interface for Krish.

Runs on this machine only (127.0.0.1) and has no sign-in yet. Start it with scripts/start.sh.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import agents, changelog, chat, health, models, tasks, usage
from app.core import config
from app.core.errors import Conflict, Invalid, NotFound
from app.db.session import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Echo Employment Agency", lifespan=lifespan)

for module in (health, agents, models, chat, tasks, usage, changelog):
    app.include_router(module.router, prefix="/api")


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
async def no_cache(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


app.mount("/", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
