from pydantic import BaseModel, ConfigDict, Field


class ModelIn(BaseModel):
    """A model an agent can run on. The id is the exact identifier the provider uses."""
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/\-]*$")
    label: str = Field(default="", max_length=80)
    provider: str = Field(default="", max_length=60)
    note: str = Field(default="", max_length=200)


class ModelAssignments(BaseModel):
    assignments: dict[str, str]     # agent id -> model id
