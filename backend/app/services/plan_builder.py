"""Build a study plan (roadmap + weeks + tasks) for a goal.

Single code path for onboarding, "Regenerate roadmap" on the Roadmap page and
"Regenerate roadmap" in Settings. They previously used two different
generators, and the Roadmap-page one always fell back to a fixed 4-week plan.
"""
from __future__ import annotations

import logging
import math
from datetime import date, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.daily_task import DailyTask
from app.models.goal import Goal
from app.models.roadmap import Roadmap, RoadmapTask, RoadmapWeek
from app.services.onboarding import generate_onboarding_roadmap
from app.utils.timezone import get_week_start_from_goal, local_today, spread_day_offset

logger = logging.getLogger(__name__)


async def retire_active_plan(db: AsyncSession, user_id: str, today: date | None = None) -> None:
    """Deactivate the user's active roadmap(s) and drop their unfinished future daily tasks.

    Completed tasks and anything before today are kept as history. Without the
    cleanup, today's list mixed tasks from the old plan with the new one.
    """
    today = today or local_today()
    old_ids = list((await db.execute(
        select(Roadmap.id).where(Roadmap.user_id == user_id, Roadmap.is_active == True)  # noqa: E712
    )).scalars().all())
    if not old_ids:
        return
    old_week_ids = select(RoadmapWeek.id).where(RoadmapWeek.roadmap_id.in_(old_ids))
    await db.execute(
        delete(DailyTask)
        .where(
            DailyTask.user_id == user_id,
            DailyTask.week_id.in_(old_week_ids),
            DailyTask.task_date >= today,
            DailyTask.is_done == False,  # noqa: E712
        )
        .execution_options(synchronize_session=False)
    )
    await db.execute(
        update(Roadmap).where(Roadmap.id.in_(old_ids)).values(is_active=False)
        .execution_options(synchronize_session=False)
    )
    await db.flush()


def plan_weeks(goal: Goal) -> int:
    days = (goal.target_date - goal.start_date).days if goal.target_date and goal.start_date else 0
    return max(1, math.ceil(days / 7)) if days > 0 else max(goal.duration_months * 4, 1)


async def build_plan_for_goal(db: AsyncSession, user_id: str, goal: Goal, notes: str = "") -> tuple[Roadmap, bool, dict]:
    """Create a new active roadmap for ``goal``.

    Returns ``(roadmap, ai_generated, raw_plan)``. ``ai_generated`` is False
    when the AI was unavailable and the generic template was used.
    """
    from app.services.roadmap import sync_active_week  # avoid import cycle

    await retire_active_plan(db, user_id)
    total_weeks = plan_weeks(goal)
    plan, ai_generated = await generate_onboarding_roadmap(
        goal.goal_text,
        {
            "skill_level": goal.skill_level,
            "daily_study_hours": goal.daily_study_hours,
            "duration_weeks": total_weeks,
            "target_date": goal.target_date.isoformat() if goal.target_date else None,
            "weak_areas": goal.weak_areas or [],
            "notes": notes or "",
        },
        db,
    )
    all_weeks = [w for phase in plan.get("phases", []) for w in phase.get("weeks", [])]

    roadmap = Roadmap(
        user_id=user_id,
        goal_id=goal.id,
        title=f"Roadmap to {goal.goal_text}"[:255],
        description=f"Study plan for {goal.goal_text}",
        weeks_count=len(all_weeks),
        is_active=True,
    )
    db.add(roadmap)
    await db.flush()

    for week_data in all_weeks:
        n = week_data["week_number"]
        week_start = get_week_start_from_goal(goal.start_date, n)
        week = RoadmapWeek(
            roadmap_id=roadmap.id,
            week_number=n,
            title=week_data["title"],
            description=week_data.get("description", ""),
            sort_order=n,
            start_date=week_start,
            status="pending",
        )
        db.add(week)
        await db.flush()
        tasks = week_data.get("tasks", [])
        for i, t in enumerate(tasks):
            day = spread_day_offset(i, len(tasks))
            db.add(RoadmapTask(
                week_id=week.id,
                goal_id=goal.id,
                user_id=user_id,
                task_text=t["task_text"],
                category=t.get("category", "study"),
                time_estimate=t.get("time_estimate", 60),
                sort_order=i,
                day_offset=day + 1,
                assigned_date=week_start + timedelta(days=day),
            ))
    await db.flush()
    await sync_active_week(db, user_id, goal.id)

    result = await db.execute(
        select(Roadmap)
        .options(selectinload(Roadmap.weeks).selectinload(RoadmapWeek.tasks))
        .where(Roadmap.id == roadmap.id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one(), ai_generated, plan
