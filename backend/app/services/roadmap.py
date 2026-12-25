from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.ai import get_active_ai_client
from app.models.goal import Goal
from app.models.roadmap import Roadmap, RoadmapWeek, RoadmapTask
from app.repositories.goal import goal_repository
from app.repositories.roadmap import roadmap_repository, roadmap_week_repository, roadmap_task_repository
from app.repositories.user import user_repository
from app.utils.timezone import local_today, get_week_start_from_goal

logger = logging.getLogger(__name__)


class RoadmapService:
    async def generate_roadmap(self, db: AsyncSession, user_id: str, goal_id: str) -> Roadmap:
        user = await user_repository.get(db, id=user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "USER_NOT_FOUND", "details": "User not found"},
            )
        goal = await goal_repository.get(db, id=goal_id, user_id=user_id)
        if not goal:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "GOAL_NOT_FOUND", "details": "Goal not found"},
            )
        from app.services.plan_builder import build_plan_for_goal  # avoid import cycle

        roadmap, ai_generated, _ = await build_plan_for_goal(db, user_id, goal)
        # Not a DB column: exposed on RoadmapResponse so the UI can say when
        # the generic template was used because the AI was unavailable.
        roadmap.ai_generated = ai_generated
        return roadmap

    async def get_roadmap(self, db: AsyncSession, user_id: str) -> Roadmap | None:
        roadmap = await roadmap_repository.get_active_by_user(db, user_id)
        if not roadmap:
            return None
        query = (
            select(Roadmap)
            .options(
                joinedload(Roadmap.weeks).joinedload(RoadmapWeek.tasks)
            )
            .filter_by(id=roadmap.id)
        )
        result = await db.execute(query)
        return result.unique().scalar_one_or_none()

    async def create_week_internal(self, db: AsyncSession, user_id: str, roadmap_id: str, data: dict) -> RoadmapWeek:
        roadmap = await roadmap_repository.get(db, id=roadmap_id, user_id=user_id)
        if not roadmap:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "ROADMAP_NOT_FOUND", "details": "Roadmap not found"},
            )
        if "start_date" not in data and roadmap.goal_id:
            goal = await goal_repository.get(db, id=roadmap.goal_id)
            if goal:
                data["start_date"] = get_week_start_from_goal(goal.start_date, data.get("week_number", 1))
        weeks = await roadmap_week_repository.get_by_roadmap(db, roadmap_id)
        week = await roadmap_week_repository.create(
            db,
            roadmap_id=roadmap_id,
            week_number=data.get("week_number", len(weeks) + 1),
            title=data.get("title", f"Week {len(weeks) + 1}"),
            description=data.get("description", ""),
            sort_order=len(weeks),
            start_date=data.get("start_date"),
        )
        roadmap.weeks_count = len(weeks) + 1
        await db.flush()
        await db.refresh(week, ["tasks"])
        return week

    async def _update_week_internal(self, db: AsyncSession, week_id: str, user_id: str, data: dict) -> RoadmapWeek:
        week = await roadmap_week_repository.get(db, id=week_id)
        if not week:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "WEEK_NOT_FOUND", "details": "Week not found"},
            )
        roadmap = await roadmap_repository.get(db, id=week.roadmap_id, user_id=user_id)
        if not roadmap:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "ROADMAP_NOT_FOUND", "details": "Roadmap not found"},
            )
        update_data = {}
        for key in ("week_number", "title", "description", "sort_order"):
            if key in data:
                update_data[key] = data[key]
        week = await roadmap_week_repository.update(db, week, **update_data)
        await db.refresh(week, ["tasks"])
        return week

    async def _delete_week_internal(self, db: AsyncSession, week_id: str, user_id: str) -> None:
        week = await roadmap_week_repository.get(db, id=week_id)
        if not week:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "WEEK_NOT_FOUND", "details": "Week not found"},
            )
        roadmap = await roadmap_repository.get(db, id=week.roadmap_id, user_id=user_id)
        if not roadmap:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "ROADMAP_NOT_FOUND", "details": "Roadmap not found"},
            )
        await roadmap_task_repository.delete_by_week(db, week_id)
        await roadmap_week_repository.delete(db, week)
        weeks = await roadmap_week_repository.get_by_roadmap(db, roadmap.id)
        roadmap.weeks_count = len(weeks)
        await db.flush()

    async def reorder_weeks_internal(self, db: AsyncSession, user_id: str, items: list[dict]) -> list[RoadmapWeek]:
        if not items:
            return []
        # Every week in the request must belong to the same roadmap owned by
        # this user; checking only the first item let callers slip in weeks
        # from other users' roadmaps.
        ids = {item["id"] for item in items}
        result = await db.execute(
            select(RoadmapWeek.id, RoadmapWeek.roadmap_id)
            .join(Roadmap, Roadmap.id == RoadmapWeek.roadmap_id)
            .where(RoadmapWeek.id.in_(ids), Roadmap.user_id == user_id)
        )
        owned = result.all()
        if len(owned) != len(ids) or len({row.roadmap_id for row in owned}) != 1:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "WEEK_NOT_FOUND", "details": "Week not found"},
            )
        return await roadmap_week_repository.reorder(db, items)

    def _build_prompt(self, goal) -> str:
        return (
            f"Generate a detailed, comprehensive study roadmap for:\n"
            f"- Target: {goal.target_role} at {goal.target_company}\n"
            f"- Description: {goal.goal_text}\n"
            f"- Duration: {goal.duration_months} months\n"
            f"- Daily study time: {goal.daily_study_hours} hours\n"
            f"- Skill level: {goal.skill_level or 'beginner'}\n"
            f"- Weak areas: {goal.weak_areas or 'none specified'}\n\n"
            f"REQUIREMENTS:\n"
            f"1. Generate 6-10 specific, actionable tasks per day (42-70 per week).\n"
            f"2. Tasks must be VERY DETAILED — not 'Study math' but 'Solve 25 problems on Quadratic Equations: factorization, completing the square, discriminant, word problems'.\n"
            f"3. Cover the actual syllabus topics relevant to this exam/role — break down each subject into specific chapters/subtopics.\n"
            f"4. Include concrete resources where applicable (e.g., 'Read Chapter 4: Cell Division — mitosis, meiosis, differences').\n"
            f"5. Mix categories: study (learning concepts), practice (solving problems), review (revision), mock tests.\n"
            f"6. Each task must have a specific time_estimate in minutes (15-120). Sum per day should roughly equal {goal.daily_study_hours * 60} min.\n"
            f"7. Progress from fundamentals to advanced. Factor in weak areas: {goal.weak_areas or 'general coverage'}.\n"
        )


    async def delete(self, db: AsyncSession, user) -> None:
        uid = user.id if hasattr(user, "id") else user
        roadmap = await roadmap_repository.get_active_by_user(db, uid)
        if not roadmap:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "ROADMAP_NOT_FOUND", "details": "No active roadmap found"},
            )
        await roadmap_repository.delete(db, roadmap)

    async def generate(self, db: AsyncSession, user, goal_id: str) -> Roadmap:
        uid = user.id if hasattr(user, "id") else user
        return await self.generate_roadmap(db, uid, goal_id)

    async def get_active(self, db: AsyncSession, user) -> Roadmap | None:
        uid = user.id if hasattr(user, "id") else user
        return await self.get_roadmap(db, uid)

    async def create_week(self, db: AsyncSession, user, request) -> RoadmapWeek:
        data = request.model_dump() if hasattr(request, "model_dump") else dict(request)
        uid = user.id if hasattr(user, "id") else user
        return await self.create_week_internal(db, uid, data["roadmap_id"], data)

    async def update_week(self, db: AsyncSession, user, week_id: str, request) -> RoadmapWeek:
        data = request.model_dump(exclude_unset=True) if hasattr(request, "model_dump") else dict(request)
        uid = user.id if hasattr(user, "id") else user
        return await self._update_week_internal(db, week_id, uid, data)

    async def delete_week(self, db: AsyncSession, user, week_id: str) -> None:
        uid = user.id if hasattr(user, "id") else user
        return await self._delete_week_internal(db, week_id, uid)

    async def reorder_weeks(self, db: AsyncSession, user, items: list) -> list[RoadmapWeek]:
        uid = user.id if hasattr(user, "id") else user
        dict_items = [item.model_dump() if hasattr(item, "model_dump") else dict(item) for item in items]
        return await self.reorder_weeks_internal(db, uid, dict_items)

    async def create_task(self, db: AsyncSession, user, week_id: str, data: dict) -> RoadmapTask:
        uid = user.id if hasattr(user, "id") else user
        week = await roadmap_week_repository.get(db, id=week_id)
        if not week:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "WEEK_NOT_FOUND", "details": "Week not found"},
            )
        roadmap = await roadmap_repository.get(db, id=week.roadmap_id, user_id=uid)
        if not roadmap:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "ROADMAP_NOT_FOUND", "details": "Roadmap not found"},
            )
        tasks = await roadmap_task_repository.get_by_week(db, week_id)
        return await roadmap_task_repository.create(
            db,
            week_id=week_id,
            task_text=data["task_text"],
            category=data.get("category", "study"),
            time_estimate=data.get("time_estimate", 60),
            sort_order=len(tasks),
        )

    async def _get_owned_task(self, db: AsyncSession, user_id: str, task_id: str) -> RoadmapTask:
        """Return the roadmap task only if it belongs to one of the user's roadmaps.

        Responds 404 (not 403) for tasks owned by someone else so that task IDs
        of other users cannot be probed.
        """
        result = await db.execute(
            select(RoadmapTask)
            .join(RoadmapWeek, RoadmapWeek.id == RoadmapTask.week_id)
            .join(Roadmap, Roadmap.id == RoadmapWeek.roadmap_id)
            .where(RoadmapTask.id == task_id, Roadmap.user_id == user_id)
        )
        task = result.scalar_one_or_none()
        if not task:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "TASK_NOT_FOUND", "details": "Roadmap task not found"},
            )
        return task

    async def update_task(self, db: AsyncSession, user, task_id: str, request) -> RoadmapTask:
        uid = user.id if hasattr(user, "id") else user
        data = request.model_dump(exclude_unset=True) if hasattr(request, "model_dump") else dict(request)
        task = await self._get_owned_task(db, uid, task_id)
        return await roadmap_task_repository.update(db, task, **data)

    async def delete_task(self, db: AsyncSession, user, task_id: str) -> None:
        uid = user.id if hasattr(user, "id") else user
        task = await self._get_owned_task(db, uid, task_id)
        await roadmap_task_repository.delete(db, task)


async def sync_active_week(
    db: AsyncSession,
    user_id: str,
    goal_id: str,
    today: date | None = None,
) -> None:
    if today is None:
        today = local_today()
    goal = await goal_repository.get(db, id=goal_id, user_id=user_id)
    if not goal:
        return
    query = (
        select(RoadmapWeek)
        .join(Roadmap, Roadmap.id == RoadmapWeek.roadmap_id)
        .where(
            Roadmap.user_id == user_id,
            Roadmap.goal_id == goal_id,
            Roadmap.is_active == True,
        )
    )
    result = await db.execute(query)
    weeks = list(result.scalars().all())
    for week in weeks:
        sd = week.start_date
        if sd is None:
            sd = get_week_start_from_goal(goal.start_date, week.week_number)
            week.start_date = sd
        if isinstance(sd, str):
            try:
                sd = date.fromisoformat(sd)
            except (ValueError, TypeError):
                continue
        week_end = sd + timedelta(days=6)
        if week_end < today:
            week.status = "done"
        elif sd <= today <= week_end:
            week.status = "active"
        else:
            week.status = "pending"
    await db.flush()


async def get_weeks_for_goal(db: AsyncSession, goal_id: str, user_id: str) -> list[RoadmapWeek]:
    query = (
        select(RoadmapWeek)
        .join(Roadmap, Roadmap.id == RoadmapWeek.roadmap_id)
        .where(
            Roadmap.user_id == user_id,
            Roadmap.goal_id == goal_id,
            Roadmap.is_active == True,
        )
        .order_by(RoadmapWeek.week_number)
    )
    result = await db.execute(query)
    return list(result.scalars().all())


roadmap_service = RoadmapService()
