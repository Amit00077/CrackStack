from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field


class DailyTaskCreate(BaseModel):
    task_text: str = Field(..., min_length=1, max_length=2000)
    # Defaults instead of None: a missing category used to hit a NOT NULL
    # constraint and return 500.
    category: str = Field("study", min_length=1, max_length=100)
    time_estimate: int = Field(60, ge=1, le=600)
    assigned_date: date


class DailyTaskUpdate(BaseModel):
    task_text: Optional[str] = Field(None, min_length=1, max_length=2000)
    category: Optional[str] = Field(None, min_length=1, max_length=100)
    time_estimate: Optional[int] = Field(None, ge=1, le=600)
    sort_order: Optional[int] = None


class DailyTaskResponse(BaseModel):
    id: str
    user_id: str
    week_id: Optional[str] = None
    task_text: str
    category: Optional[str] = None
    time_estimate: int
    task_date: date
    is_done: bool
    completed_at: Optional[datetime] = None
    source: str
    sort_order: int
    created_at: datetime

    model_config = {"from_attributes": True}
