from fastapi import APIRouter, Depends

from app.api.deps import current_user, requires
from app.db.session import connect
from app.schemas.autopilot import AutopilotIn
from app.services import autopilot_service

router = APIRouter()


@router.get("/autopilot")
def autopilot():
    with connect() as con:
        return autopilot_service.state(con)


@router.put("/autopilot", dependencies=[Depends(requires("autopilot", "Only the administrator can turn Autopilot on or off."))])
def set_autopilot(body: AutopilotIn, user: dict = Depends(current_user)):
    with connect() as con:
        return autopilot_service.set_on(con, body.on, user["person_id"])
