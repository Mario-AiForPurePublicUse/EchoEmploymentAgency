from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["requested", "active", "blocked", "in_review", "completed", "cancelled"]
Priority = Literal["low", "normal", "high", "critical"]


class TaskIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    priority: Priority = "normal"
    owner_id: Optional[str] = None
    reviewer_id: Optional[str] = None
    parent_id: Optional[int] = None
    product_id: Optional[str] = Field(default=None, max_length=40)
    project_id: Optional[int] = None
    milestone_id: Optional[int] = None
    objective_id: Optional[int] = None
    due_at: Optional[str] = Field(default=None, max_length=20, pattern=r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}Z)?$")
    acceptance: str = Field(default="", max_length=2000)


class TaskPatch(BaseModel):
    """Only the fields sent are changed. Send null to clear an owner or reviewer."""
    model_config = ConfigDict(str_strip_whitespace=True)

    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=4000)
    status: Optional[Status] = None
    priority: Optional[Priority] = None
    owner_id: Optional[str] = None
    reviewer_id: Optional[str] = None
    blocker: Optional[str] = Field(default=None, max_length=500)
    product_id: Optional[str] = Field(default=None, max_length=40)
    project_id: Optional[int] = None
    milestone_id: Optional[int] = None
    objective_id: Optional[int] = None
    due_at: Optional[str] = Field(default=None, max_length=20, pattern=r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}Z)?$")
    acceptance: Optional[str] = Field(default=None, max_length=2000)


class CommentIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=2000)
