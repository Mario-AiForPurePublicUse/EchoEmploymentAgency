from pydantic import BaseModel


class AutopilotIn(BaseModel):
    on: bool
