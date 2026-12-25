from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog

from app.models.user import User
from app.repositories.audit import audit_log_repository
from app.repositories.user import user_repository


class AdminService:
    async def get_audit_logs(
        self, db: AsyncSession, user_id: str | None = None, skip: int = 0, limit: int = 50
    ) -> dict:
        query = select(AuditLog)
        count_query = select(func.count()).select_from(AuditLog)
        if user_id:
            query = query.where(AuditLog.user_id == user_id)
            count_query = count_query.where(AuditLog.user_id == user_id)
        total = (await db.execute(count_query)).scalar() or 0
        result = await db.execute(query.order_by(AuditLog.created_at.desc()).offset(skip).limit(limit))
        return {"items": list(result.scalars().all()), "total": total}

    async def log_action(
        self,
        db: AsyncSession,
        admin_user_id: str,
        action: str,
        resource: str,
        resource_id: str | None = None,
        details: dict | None = None,
        ip_address: str | None = None,
    ):
        admin = await user_repository.get(db, id=admin_user_id)
        if not admin:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "Not Found", "code": "USER_NOT_FOUND", "details": "Admin user not found"},
            )
        return await audit_log_repository.log(
            db,
            user_id=admin_user_id,
            action=action,
            resource=resource,
            resource_id=resource_id,
            details=details,
            ip_address=ip_address,
        )


admin_service = AdminService()
