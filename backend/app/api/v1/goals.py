from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.goal import GoalCreate, GoalResponse, GoalUpdate
from app.schemas.roadmap import RoadmapResponse
from app.services.roadmap import roadmap_service
from app.services.goal import goal_service

router = APIRouter(prefix="/goals", tags=["goals"])


@router.post("", response_model=GoalResponse, status_code=status.HTTP_201_CREATED)
async def create_goal(
    request: GoalCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> GoalResponse:
    goal = await goal_service.create(db, current_user, request)
    return GoalResponse.model_validate(goal)


@router.get("/active", response_model=GoalResponse)
async def get_active_goal(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> GoalResponse:
    goal = await goal_service.get_active(db, current_user)
    if not goal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "Not Found", "code": "NO_ACTIVE_GOAL", "details": "No active goal found"},
        )
    return GoalResponse.model_validate(goal)


@router.post("/regenerate-roadmap", response_model=RoadmapResponse)
async def regenerate_roadmap(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RoadmapResponse:
    """Rebuild the plan for the active goal (used by Settings)."""
    goal = await goal_service.get_active(db, current_user)
    if not goal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "Not Found", "code": "NO_ACTIVE_GOAL", "details": "No active goal found"},
        )
    roadmap = await roadmap_service.generate(db, current_user, goal.id)
    return RoadmapResponse.model_validate(roadmap)


@router.put("/{goal_id}", response_model=GoalResponse)
async def update_goal(
    goal_id: str,
    request: GoalUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> GoalResponse:
    goal = await goal_service.update(db, current_user, goal_id, request)
    return GoalResponse.model_validate(goal)


@router.delete("/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_goal(
    goal_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    await goal_service.delete(db, current_user, goal_id)
