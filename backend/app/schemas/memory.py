from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MemoryIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=500)
    kind: Literal["fact", "preference", "decision", "note"] = "note"
    scope: Literal["private", "shared"] = "private"
    owner_id: str = "claude-krish"
