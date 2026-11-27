from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DecisionIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    decision: Literal["approve", "decline"]
    note: str = Field(default="", max_length=500)
