from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.repositories.preference import user_preference_repository
from app.repositories.token import token_repository
from app.repositories.user import user_repository
from app.schemas.user import UserPreferenceSchema, UserResponse, UserUpdate


class UserService:
    async def get_profile(self, db: AsyncSession, user: User) -> User:
        return user

    async def update_profile(
        self, db: AsyncSession, user: User, update: UserUpdate
    ) -> User:
        data = update.model_dump(exclude_unset=True)
        # User has no timezone column; it lives on user_preferences. Setting it
        # on the User object only changed the response, never the database.
        tz = data.pop("timezone", None)
        if tz is not None:
            prefs = await user_preference_repository.get_or_create(db, user.id)
            prefs.timezone = tz
        return await user_repository.update(db, user, **data)

    async def to_response(self, db: AsyncSession, user: User) -> UserResponse:
        prefs = await user_preference_repository.get_by_user(db, user.id)
        response = UserResponse.model_validate(user)
        if prefs:
            response.timezone = prefs.timezone or "UTC"
            response.notification_preferences = UserPreferenceSchema.model_validate(prefs)
        return response


    async def anonymize_account(self, db: AsyncSession, user: User) -> None:
        user.email = f"deleted-{user.id}@anonymous.com"
        user.full_name = "Deleted User"
        user.hashed_password = None
        user.is_active = False
        # End every session: refresh tokens can no longer be exchanged, and
        # get_current_user rejects inactive users for any remaining access token.
        await token_repository.revoke_all_user_tokens(db, user.id)
        await db.flush()

    async def export_user_data(self, db: AsyncSession, user: User) -> dict:
        return {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "is_active": user.is_active,
            "created_at": user.created_at.isoformat() if user.created_at else None,
        }


user_service = UserService()
