from __future__ import annotations

from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

from fastapi import Request

UTC = timezone.utc

# Timezone of the user making the current request, set by middleware from the
# X-User-Timezone header. Services call local_today() instead of date.today()
# so "today" is the user's calendar day, not the server's.
_request_timezone: ContextVar[str | None] = ContextVar("request_timezone", default=None)


@lru_cache(maxsize=1)
def _valid_timezones() -> frozenset[str]:
    return frozenset(available_timezones())


def is_valid_timezone(tz: str | None) -> bool:
    return bool(tz) and tz in _valid_timezones()


def set_request_timezone(tz: str | None) -> None:
    _request_timezone.set(tz if is_valid_timezone(tz) else None)


def local_today(tz_name: str | None = None) -> date:
    """Today's date in ``tz_name``, else the request's timezone, else UTC."""
    name = tz_name if is_valid_timezone(tz_name) else _request_timezone.get()
    return datetime.now(ZoneInfo(name) if name else UTC).date()


def get_user_timezone(request: Request | None = None, user_timezone: str | None = None) -> ZoneInfo:
    tz_str = "UTC"
    if request:
        header_tz = request.headers.get("X-User-Timezone")
        if is_valid_timezone(header_tz):
            tz_str = header_tz
    if tz_str == "UTC" and is_valid_timezone(user_timezone):
        tz_str = user_timezone
    return ZoneInfo(tz_str)


def get_today_in_timezone(tz: ZoneInfo) -> date:
    return datetime.now(tz).date()


def get_current_week_start(today: date | None = None, tz: ZoneInfo | None = None) -> date:
    if today is None:
        if tz:
            today = get_today_in_timezone(tz)
        else:
            today = datetime.now(UTC).date()
    return today - timedelta(days=today.weekday())


def get_week_start_from_goal(goal_start_date: date, week_number: int) -> date:
    """Week N of a plan starts N-1 weeks after the goal's start date.

    Weeks used to be snapped back to the previous Monday, so a user who signed
    up on a Friday found week 1's tasks already in the past.
    """
    return goal_start_date + timedelta(weeks=week_number - 1)


def spread_day_offset(index: int, count: int) -> int:
    """0-based day (0..6) for task ``index`` of ``count`` spread over a week."""
    if count <= 0:
        return 0
    return min((index * 7) // count, 6)
