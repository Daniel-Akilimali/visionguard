from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from visionguard_shared import MonitoringProfile

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Password = Annotated[str, StringConstraints(min_length=10, max_length=128)]
Role = Literal["admin", "operator", "reviewer", "viewer"]
ReviewStatus = Literal["unreviewed", "reviewed"]
Outcome = Literal["no_concern", "follow_up", "inconclusive"]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RegisterIn(BaseModel):
    email: EmailStr
    name: Name
    password: Password
    organisation: Name | None = None
    invitation: str | None = Field(None, max_length=100)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class PasswordIn(BaseModel):
    current: str = Field(max_length=128)
    new: Password


class OrgOut(Out):
    id: str
    name: str
    retention_days: int


class UserOut(Out):
    id: str
    email: str
    name: str
    role: str
    active: bool
    created_at: datetime
    last_login_at: datetime | None


class MeOut(UserOut):
    organisation: OrgOut
    permissions: list[str] = []


class TokenOut(BaseModel):
    access_token: str
    expires_in: int
    user: MeOut


class OrgIn(BaseModel):
    name: Name | None = None
    retention_days: int | None = Field(None, ge=1, le=3650)


class MemberIn(BaseModel):
    role: Role | None = None
    active: bool | None = None


class InviteIn(BaseModel):
    email: EmailStr
    role: Role = "viewer"


class InviteOut(Out):
    id: str
    email: str
    role: str
    expires_at: datetime
    accepted_at: datetime | None


class DeviceOut(Out):
    id: str
    name: str
    platform: str
    agent_version: str
    created_at: datetime
    last_seen_at: datetime | None
    online: bool = False
    health: dict | None = None


class DeviceIn(BaseModel):
    name: Name


class PairIn(BaseModel):
    code: str = Field(min_length=4, max_length=20)
    name: Name
    platform: str = Field("", max_length=120)
    agent_version: str = Field("", max_length=20)


class DeviceTokenIn(BaseModel):
    device_id: str = Field(max_length=36)
    device_secret: str = Field(max_length=100)


class ProfileIn(BaseModel):
    name: Name
    description: str = Field("", max_length=500)
    config: MonitoringProfile = Field(default_factory=MonitoringProfile)


class ProfileOut(Out):
    id: str
    name: str
    description: str
    is_default: bool
    config: MonitoringProfile  # validated on the way out: profiles saved by older versions get the newer settings
    updated_at: datetime


class SessionIn(BaseModel):
    device_id: str
    profile_id: str | None = None
    title: Label = ""
    subject_label: Label = ""


class SessionOut(Out):
    id: str
    device_id: str
    device_name: str = ""
    state: str
    origin: str
    title: str
    subject_label: str
    profile_name: str
    consent_at: datetime | None
    started_at: datetime | None
    ended_at: datetime | None
    end_reason: str | None
    camera_name: str | None
    camera_resolution: str | None
    stop_requested: bool
    created_at: datetime
    device_online: bool = False
    counts: dict[str, int] = {}


class NoteOut(Out):
    id: str
    author_name: str
    body: str
    created_at: datetime


class EventOut(Out):
    id: str
    session_id: str
    category: str
    type: str
    severity: str
    started_at: datetime
    ended_at: datetime | None
    duration_s: float
    occurrences: int
    confidence: float | None
    details: dict
    review_status: str
    review_outcome: str | None
    reviewed_at: datetime | None
    session_title: str = ""
    subject_label: str = ""
    device_name: str = ""


class EventDetail(EventOut):
    reviewer_name: str | None = None
    notes: list[NoteOut] = []


class ReviewIn(BaseModel):
    status: ReviewStatus
    outcome: Outcome | None = None


class BulkReviewIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=200)


class NoteIn(BaseModel):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class EventFilter(BaseModel):
    q: str | None = Field(None, max_length=100)
    session_id: str | None = None
    category: str | None = None
    type: str | None = None
    severity: str | None = None
    review_status: str | None = None
    date_from: AwareDatetime | None = None
    date_to: AwareDatetime | None = None


class Page(BaseModel):
    total: int
    items: list
