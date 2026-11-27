from pydantic import BaseModel, ConfigDict, Field


class MessageIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=4000)


class GroupIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=60)
    members: list[str] = Field(min_length=1)        # who to add, besides the person making the group


class PersonRef(BaseModel):
    person: str = Field(min_length=1, max_length=80)


class ArchiveIn(BaseModel):
    archived: bool
