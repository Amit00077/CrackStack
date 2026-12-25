from __future__ import annotations

import logging
import math
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.roadmap import Roadmap, RoadmapTask, RoadmapWeek
from app.models.user import User
from app.repositories.roadmap import (
    roadmap_repository,
    roadmap_task_repository,
    roadmap_week_repository,
)
from app.schemas.onboarding import (
    CreateOnboardingRequest,
    OnboardingPhase,
    OnboardingPhaseWeek,
    OnboardingRoadmapResponse,
    OnboardingQuestionsResponse,
    SubmitAnswersRequest,
)
from app.services.goal import goal_service
from app.services.plan_builder import build_plan_for_goal
from app.utils.timezone import local_today, get_week_start_from_goal

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


@router.post("/questions", response_model=OnboardingQuestionsResponse)
async def get_questions(
    request: SubmitAnswersRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OnboardingQuestionsResponse:
    return OnboardingQuestionsResponse(
        onboarding_complete=True,
        questions=[],
    )


@router.post("/evaluate", response_model=OnboardingQuestionsResponse)
async def evaluate(
    request: SubmitAnswersRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OnboardingQuestionsResponse:
    return OnboardingQuestionsResponse(
        onboarding_complete=True,
        questions=[],
    )


@router.post("/complete", response_model=OnboardingRoadmapResponse)
async def complete_onboarding(
    request: CreateOnboardingRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OnboardingRoadmapResponse:
    goal_text = request.goal
    notes = request.notes

    # Read once up front: after a failed flush the ORM object is expired and
    # touching current_user.id would raise PendingRollbackError (turning a
    # clean 409 into a 500).
    user_id = current_user.id
    try:
        today = local_today()
        if request.target_date <= today:
            raise HTTPException(
                status_code=422,
                detail={"error": "Validation Error", "code": "INVALID_TARGET_DATE",
                        "details": "Target date must be in the future"},
            )
        if request.target_date > today + timedelta(days=3 * 365):
            raise HTTPException(
                status_code=422,
                detail={"error": "Validation Error", "code": "INVALID_TARGET_DATE",
                        "details": "Target date must be within 3 years"},
            )
        duration_days = (request.target_date - today).days

        goal_data = dict(
            goal_text=goal_text,
            target_company=goal_text[:255],
            target_role=goal_text[:255],
            # Informational only; the plan is sized from the real target date.
            duration_months=max(1, math.ceil(duration_days / 30)),
            daily_study_hours=request.daily_study_hours,
            skill_level=request.skill_level,
            weak_areas=[notes] if notes else [],
            start_date=today,
            target_date=request.target_date,
        )
        goal = await goal_service.create_goal(db, user_id, goal_data)
        _, ai_generated, plan = await build_plan_for_goal(db, user_id, goal, notes or "")

        phases_out = [
            OnboardingPhase(
                title=phase.get("title", ""),
                weeks=[OnboardingPhaseWeek(**w) for w in phase.get("weeks", [])],
            )
            for phase in plan.get("phases", [])
        ]
        return OnboardingRoadmapResponse(phases=phases_out, ai_generated=ai_generated)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to complete onboarding for user %s", user_id)
        raise
