from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def _check_password(value: str) -> str:
    if len(value.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 bytes.")
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if not any(c.isalpha() for c in value) or not any(c.isdigit() for c in value):
        raise ValueError("Password must contain letters and digits.")
    return value


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str
    organisation: str | None = Field(default=None, max_length=160)

    _pw = field_validator("password")(_check_password)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=72)


class ProfileUpdateIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    organisation: str | None = Field(default=None, max_length=160)
    current_password: str | None = Field(default=None, max_length=72)
    new_password: str | None = None

    @field_validator("new_password")
    @classmethod
    def _pw(cls, v):
        return _check_password(v) if v is not None else v


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    full_name: str
    email: EmailStr
    role: str
    organisation: str | None
    created_at: datetime


class SegmentEdit(BaseModel):
    index: int = Field(ge=0)
    text: str = Field(max_length=5000)


class TranscriptionCorrectionIn(BaseModel):
    segments: list[SegmentEdit] = Field(min_length=1, max_length=5000)


class CaseIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    reference_number: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=5000)
    incident_date: date | None = None

    @field_validator("title", "reference_number")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("This field cannot be blank.")
        return v

    @field_validator("description")
    @classmethod
    def _clean_description(cls, v):
        if v is None:
            return None
        v = v.strip()
        return v or None

    @field_validator("incident_date")
    @classmethod
    def _not_future(cls, v):
        if v is not None and v > date.today():
            raise ValueError("Incident date cannot be in the future.")
        return v
