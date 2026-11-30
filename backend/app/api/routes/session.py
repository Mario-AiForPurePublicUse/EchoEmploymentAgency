from fastapi import APIRouter, Depends, Request, Response

from app.api.deps import current_user
from app.core import auth, config
from app.core.errors import Invalid, NotFound
from app.db.session import connect
from app.schemas.session import LoginIn, PasswordChange, PreferencesIn
from app.services import account_service, activity_service

router = APIRouter()


def _address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.get("/session")
def session(request: Request):
    """Who is signed in on this browser, if anyone."""
    user = request.state.user
    if user is None:
        return {"authenticated": False, "user": None}
    with connect() as con:
        return {"authenticated": True, "user": account_service.payload(con, user)}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    address = _address(request)
    if auth.too_many_tries(address):
        raise Invalid("Too many tries. Wait a minute, then try again.")
    with connect() as con:
        row = account_service.find(con, body.login)
        if row is not None and not row["password_hash"]:
            raise Invalid("No password has been set for this account yet. On the computer that runs Echo Employment Agency, run Echo.command (Mac) or Echo.bat (Windows) with the argument set-password.")
        if row is None or not auth.check_password(row["password_hash"], body.password):
            auth.record_failure(address)
            activity_service.record(con, "system", "sign_in_failed", "account", body.login.strip().lower()[:80], f"A sign-in failed from {address}.")
            con.commit()          # keep the record even though the request ends in an error
            raise Invalid("That name or password is not right. Try again.")
        if row["suspended_at"]:                    # said only to someone who knew the password
            activity_service.record(con, row["person_id"], "sign_in_refused", "account", row["login"], f"A sign-in to the suspended account {row['login']} from {address} was refused.")
            con.commit()
            raise Invalid("This account is suspended. Ask the administrator.")
        token, session_id = auth.start_session(con, row["login"], row["session_days"], address, request.headers.get("user-agent", ""))
        activity_service.record(con, row["person_id"], "sign_in", "account", row["login"], f"{row['name']} signed in from {address}.")
        user = account_service.payload(con, {"login": row["login"]})
        days = row["session_days"]
    response.set_cookie(auth.COOKIE, token, max_age=days * 86400, httponly=True, samesite="strict", secure=config.is_https(request.url.scheme, request.client.host if request.client else "", request.headers.get("x-forwarded-proto", "")), path="/")
    return {"user": user}


@router.post("/logout")
def logout(request: Request, response: Response):
    user = request.state.user
    if user is not None:
        with connect() as con:
            auth.revoke(con, user["login"], user["session_id"])
            activity_service.record(con, user["person_id"], "sign_out", "account", user["login"], f"{user['name']} signed out.")
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@router.post("/password")
def change_password(body: PasswordChange, user: dict = Depends(current_user)):
    with connect() as con:
        account_service.change_password(con, user, body.current, body.new)
    return {"ok": True}


@router.put("/preferences")
def preferences(body: PreferencesIn, user: dict = Depends(current_user)):
    with connect() as con:
        return {"user": account_service.set_preferences(con, user, body.session_days, body.enter_sends)}


@router.get("/sessions")
def sessions(user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": auth.sessions_for(con, user["login"], user["session_id"])}


@router.post("/sessions/end-others")
def end_others(user: dict = Depends(current_user)):
    with connect() as con:
        ended = auth.revoke_others(con, user["login"], user["session_id"])
        if ended:
            activity_service.record(con, user["person_id"], "sessions_ended", "account", user["login"], f"{user['name']} signed out {ended} other session{'s' if ended != 1 else ''}.")
        return {"ended": ended}


@router.delete("/sessions/{session_id}")
def end_session(session_id: str, user: dict = Depends(current_user)):
    with connect() as con:
        if not auth.revoke(con, user["login"], session_id):
            raise NotFound("That session does not exist, or it already ended.")
        activity_service.record(con, user["person_id"], "sessions_ended", "account", user["login"], f"{user['name']} signed out one session.")
    return {"ok": True}
