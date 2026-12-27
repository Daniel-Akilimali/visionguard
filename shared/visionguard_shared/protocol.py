"""Durable records exchanged between agent and cloud.

Every record carries its *complete* current state and a monotonically increasing
revision, so delivery is idempotent: replays and out-of-date copies are harmless.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .enums import CATEGORY_BY_TYPE, EventCategory, EventType, SessionState, Severity
from .profile import MonitoringProfile

UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"


class _Record(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(pattern=UUID_PATTERN)
    revision: int = Field(ge=1)


class EventRecord(_Record):
    session_id: str = Field(pattern=UUID_PATTERN)
    category: EventCategory
    type: EventType
    severity: Severity
    started_at: AwareDatetime
    ended_at: AwareDatetime | None = None
    duration_s: float = Field(0, ge=0)
    occurrences: int = Field(1, ge=1)
    confidence: float | None = Field(None, ge=0, le=1)
    details: dict[str, float | int | str | bool | None] = Field(default_factory=dict, max_length=20)

    @model_validator(mode="after")
    def _check(self) -> "EventRecord":
        if self.category != CATEGORY_BY_TYPE[self.type]:
            raise ValueError("category does not match event type")
        if self.ended_at and self.ended_at < self.started_at:
            raise ValueError("ended_at precedes started_at")
        return self


class SessionRecord(_Record):
    state: SessionState
    origin: Literal["local", "cloud"] = "local"
    title: str = Field("", max_length=200)
    subject_label: str = Field("", max_length=200)
    profile_id: str | None = None
    profile_name: str = Field("Default", max_length=120)
    profile: MonitoringProfile = Field(default_factory=MonitoringProfile)
    consent_at: AwareDatetime | None = None
    started_at: AwareDatetime | None = None
    ended_at: AwareDatetime | None = None
    end_reason: str | None = Field(None, max_length=60)
    camera_name: str | None = Field(None, max_length=200)
    camera_resolution: str | None = Field(None, max_length=20)


class OutboxItem(BaseModel):
    seq: int
    kind: Literal["session", "event"]
    revision: int
    payload: dict[str, Any]
