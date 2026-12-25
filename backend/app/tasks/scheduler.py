from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.core.database import async_session_factory
from app.models.goal import Goal
from app.models.roadmap import Roadmap, RoadmapWeek
from app.models.user import User
from app.models.user_preference import UserPreference
from app.services.notification import notification_service
from app.services.roadmap import sync_active_week
from app.services.task import task_service
from app.utils.timezone import is_valid_timezone, local_today, set_request_timezone

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()

WEEKLY_REPORT_WEEKDAY = 6  # Sunday
WEEKLY_REPORT_HOUR = 20


async def _active_users_with_prefs(db) -> list[tuple[Goal, UserPreference | None]]:
    result = await db.execute(
        select(Goal, UserPreference)
        .join(User, User.id == Goal.user_id)
        .outerjoin(UserPreference, UserPreference.user_id == Goal.user_id)
        .where(Goal.is_active == True, User.is_active == True)  # noqa: E712
    )
    return list(result.all())


async def daily_task_sync_job() -> None:
    """Roll each user's plan forward: mark the current week active and create its daily tasks."""
    logger.info("Running daily task sync job")
    ok = failed = 0
    async with async_session_factory() as db:
        for goal, prefs in await _active_users_with_prefs(db):
            # Each user gets their own "today" and their own savepoint, so one
            # bad record cannot abort the whole run.
            set_request_timezone(prefs.timezone if prefs else None)
            try:
                async with db.begin_nested():
                    today = local_today()
                    await sync_active_week(db, goal.user_id, goal.id, today)
                    active_week = await _get_active_week(db, goal.user_id, goal.id)
                    if active_week:
                        await task_service.generate_daily_tasks_for_week(
                            db, goal.user_id, week_id=active_week.id
                        )
                ok += 1
            except Exception:
                failed += 1
                logger.exception("Daily task sync failed for user %s goal %s", goal.user_id, goal.id)
        await db.commit()
    set_request_timezone(None)
    logger.info("Daily task sync completed: %d ok, %d failed", ok, failed)


async def notification_job() -> None:
    """Hourly: daily reminders at each user's local reminder time, weekly report on Sunday evening."""
    from app.services.report import report_service  # heavy import; keep startup light

    now_utc = datetime.now(ZoneInfo("UTC"))
    async with async_session_factory() as db:
        for goal, prefs in await _active_users_with_prefs(db):
            tz_name = prefs.timezone if prefs and is_valid_timezone(prefs.timezone) else "UTC"
            set_request_timezone(tz_name)
            local_now = now_utc.astimezone(ZoneInfo(tz_name))
            try:
                async with db.begin_nested():
                    daily_reminder = prefs.daily_reminder if prefs else True
                    reminder_hour = int((prefs.reminder_time if prefs else "09:00")[:2])
                    if daily_reminder and local_now.hour == reminder_hour:
                        await notification_service.send_daily_reminder(db, goal.user_id, local_now.date())

                    weekly = prefs.weekly_report_enabled if prefs else True
                    if (weekly and local_now.weekday() == WEEKLY_REPORT_WEEKDAY
                            and local_now.hour == WEEKLY_REPORT_HOUR
                            and not await notification_service._sent_recently(db, goal.user_id, "report_ready")):
                        report = await report_service.generate_report(db, goal.user_id)
                        await notification_service.send_report_ready(db, goal.user_id, report.id)
            except Exception:
                logger.exception("Notification job failed for user %s", goal.user_id)
        await db.commit()
    set_request_timezone(None)


async def _get_active_week(db, user_id: str, goal_id: str) -> RoadmapWeek | None:
    query = (
        select(RoadmapWeek)
        .options(joinedload(RoadmapWeek.tasks))
        .join(Roadmap, Roadmap.id == RoadmapWeek.roadmap_id)
        .where(
            Roadmap.user_id == user_id,
            Roadmap.goal_id == goal_id,
            Roadmap.is_active == True,  # noqa: E712
            RoadmapWeek.status == "active",
        )
        .limit(1)
    )
    result = await db.execute(query)
    return result.unique().scalar_one_or_none()


def setup_scheduler() -> None:
    # Hourly rather than once at 00:01 server time: users are in different
    # timezones, and each run handles whoever's local midnight has passed.
    scheduler.add_job(daily_task_sync_job, "cron", minute=1, id="daily_task_sync", replace_existing=True)
    scheduler.add_job(notification_job, "cron", minute=0, id="notifications", replace_existing=True)
    scheduler.start()
    logger.info("Scheduler started: task sync hourly at :01, notifications hourly at :00")
