from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["todo", "working", "blocked", "review", "waiting", "done", "cancelled"]
Priority = Literal["low", "normal", "high", "critical"]


class TicketIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    priority: Priority = "normal"
    owner_id: Optional[str] = None
    reviewer_id: Optional[str] = None
    parent_id: Optional[int] = None


class TicketPatch(BaseModel):
    """Only the fields sent are changed. Send null to clear an owner or reviewer."""
    model_config = ConfigDict(str_strip_whitespace=True)

    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=4000)
    status: Optional[Status] = None
    priority: Optional[Priority] = None
    owner_id: Optional[str] = None
    reviewer_id: Optional[str] = None
    blocker: Optional[str] = Field(default=None, max_length=500)
    ask: Optional[str] = Field(default=None, max_length=500)
    ask_kind: Optional[Literal["decide", "accept", ""]] = None


class CommentIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=2000)


class DecisionIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    decision: Literal["approve", "changes"]
    note: str = Field(default="", max_length=500)
