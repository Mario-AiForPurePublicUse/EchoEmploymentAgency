from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class ProfilePatch(BaseModel):
    """Only the fields sent are changed."""
    model_config = ConfigDict(str_strip_whitespace=True)

    job_title: Optional[str] = Field(default=None, max_length=80)
    rank: Optional[str] = Field(default=None, max_length=40)
    status: Optional[str] = Field(default=None, max_length=20)
    responsibilities: Optional[list[str]] = None
    summary: Optional[str] = Field(default=None, max_length=300)
    reports_to: Optional[str] = None


class PictureIn(BaseModel):
    picture: str = Field(min_length=1, max_length=200_000)      # a data URL; org_service checks what it really is
