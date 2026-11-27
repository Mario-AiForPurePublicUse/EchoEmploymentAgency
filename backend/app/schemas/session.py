from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class LoginIn(BaseModel):
    login: str = Field(min_length=1, max_length=200)           # an email address or a name
    password: str = Field(min_length=1, max_length=200)        # not trimmed: spaces may be part of a password
    model_config = ConfigDict(str_strip_whitespace=False)


class PasswordChange(BaseModel):
    current: str = Field(min_length=1, max_length=200)
    new: str = Field(min_length=1, max_length=200)
    model_config = ConfigDict(str_strip_whitespace=False)


class PreferencesIn(BaseModel):
    session_days: Optional[int] = None
    enter_sends: Optional[bool] = None
