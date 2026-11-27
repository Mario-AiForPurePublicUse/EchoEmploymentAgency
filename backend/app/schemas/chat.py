from pydantic import BaseModel, ConfigDict, Field


class MessageIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=4000)


class GroupIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    purpose: str = Field(default="", max_length=200)
    members: list[str] = Field(min_length=1)


class MembersChange(BaseModel):
    add: list[str] = []
    remove: list[str] = []
