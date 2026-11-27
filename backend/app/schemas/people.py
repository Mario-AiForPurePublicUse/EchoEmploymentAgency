from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class DetailIn(BaseModel):
    """One extra line on a profile, such as Time zone: Europe/London."""
    model_config = ConfigDict(str_strip_whitespace=True)
    label: str = Field(max_length=40)
    value: str = Field(max_length=200)


class VoiceIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    provider: Optional[str] = Field(default=None, max_length=20)
    voice: Optional[str] = Field(default=None, max_length=80)
    language: Optional[str] = Field(default=None, max_length=20)
    speed: Optional[float] = None
    tone: Optional[str] = Field(default=None, max_length=20)
    style: Optional[str] = Field(default=None, max_length=20)


class ProfilePatch(BaseModel):
    """Only the fields sent are changed."""
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Optional[str] = Field(default=None, max_length=60)
    color: Optional[str] = Field(default=None, max_length=7)
    fields: Optional[list[DetailIn]] = None
    voice: Optional[VoiceIn] = None
    job_title: Optional[str] = Field(default=None, max_length=80)
    rank: Optional[str] = Field(default=None, max_length=40)
    status: Optional[str] = Field(default=None, max_length=20)
    responsibilities: Optional[list[str]] = None
    permissions: Optional[list[str]] = None        # shown as Abilities
    summary: Optional[str] = Field(default=None, max_length=300)
    reports_to: Optional[str] = None


class PictureIn(BaseModel):
    picture: str = Field(min_length=1, max_length=200_000)      # a data URL; org_service checks what it really is


class AgentIn(BaseModel):
    """A new AI agent. Everything else about it is filled in by onboarding, then fine-tuned from its profile."""
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=60)
    job_title: str = Field(min_length=1, max_length=80)
    rank: str = Field(min_length=1, max_length=40)
    reports_to: str = Field(min_length=1, max_length=80)
    model_id: Optional[str] = Field(default=None, max_length=120)
    summary: str = Field(default="", max_length=300)


class PromotionIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    to_rank: str = Field(min_length=1, max_length=40)
    note: str = Field(default="", max_length=300)
