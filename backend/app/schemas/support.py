from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

REQUEST_ID = r"^[A-Za-z0-9_\-:.]{8,100}$"


class RegisterIn(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    account_ref: str = Field(default="", max_length=120)
    device: str = Field(default="", max_length=120)
    app_version: str = Field(default="", max_length=40)
    protocol_version: str = Field(min_length=1, max_length=10)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=200)


class TicketIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    request_id: str = Field(pattern=REQUEST_ID)
    category: Optional[str] = Field(default=None, max_length=30)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=8000)
    external_message_id: str = Field(default="", max_length=300)
    requester_ref: str = Field(default="", max_length=120)


class ReplyIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    request_id: str = Field(pattern=REQUEST_ID)
    body: str = Field(min_length=1, max_length=8000)


class LinkCodeIn(BaseModel):
    scopes: Optional[list[str]] = None


class ScopesIn(BaseModel):
    scopes: list[str]


class TicketPatch(BaseModel):
    status: Optional[str] = None
    category: Optional[str] = None


class DraftIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    body: str = Field(min_length=1, max_length=8000)


class AnalysisIn(BaseModel):
    feasibility: Optional[str] = Field(default=None, max_length=4000)
    privacy_security: Optional[str] = Field(default=None, max_length=4000)
    proposal: Optional[str] = Field(default=None, max_length=4000)


class StageIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    to: str = Field(min_length=1, max_length=40)
    note: str = Field(default="", max_length=300)
    release_id: Optional[int] = None


class ConsentIn(BaseModel):
    transcript: bool


class SegmentIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=2000)
    source: str = Field(default="speech", pattern="^(speech|synthesized)$")
    final: bool = True                       # False for a partial transcript the recognizer may still change: it is shown, never stored or acted on


class ItemIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: str = Field(min_length=1, max_length=20)
    text: str = Field(min_length=1, max_length=500)
    owner_id: Optional[str] = Field(default=None, max_length=80)


class ReviewIn(BaseModel):
    decision: str = Field(pattern="^(confirm|reject)$")


class FinalizeIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(default="", max_length=2000)


class PersonIn(BaseModel):
    person: str = Field(min_length=1, max_length=80)


class MutedIn(BaseModel):
    muted: bool


class SpokenIn(BaseModel):
    agent: str = Field(min_length=1, max_length=80)
    token: int


class MetricIn(BaseModel):
    kind: str = Field(pattern="^(response_latency_ms|recognition_ms|synthesis_ms|model_tokens|voice_seconds)$")
    value: float = Field(ge=0)
    person: Optional[str] = Field(default=None, max_length=80)
