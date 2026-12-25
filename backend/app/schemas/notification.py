from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from app.utils.timezone import is_valid_timezone


class NotificationResponse(BaseModel):
    id: str
    type: str
    title: str
    message: str
    is_read: bool
    channel: str
    sent_at: Optional[datetime] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class NotificationPreferenceResponse(BaseModel):
    timezone: str = "UTC"
    email_notifications: bool = True
    push_notifications: bool = False
    daily_reminder: bool = True
    reminder_time: str = "09:00"
    weekly_report_enabled: bool = True

    model_config = {"from_attributes": True}


class NotificationPreferenceUpdate(BaseModel):
    # Field names match the user_preferences columns. The old names
    # (weekly_report, streak_reminder) matched no column, so those settings
    # were silently dropped.
    timezone: Optional[str] = Field(None, max_length=50)
    email_notifications: Optional[bool] = None
    push_notifications: Optional[bool] = None
    daily_reminder: Optional[bool] = None
    reminder_time: Optional[str] = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekly_report_enabled: Optional[bool] = None

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not is_valid_timezone(v):
            raise ValueError("Unknown timezone")
        return v
