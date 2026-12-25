"""one active roadmap per user

Users who re-ran onboarding ended up with several active roadmaps, which made
every roadmap/daily-task endpoint fail with "Multiple rows were found". This
keeps only each user's newest active roadmap active, then enforces the rule
with a partial unique index (mirroring ix_unique_active_goal_per_user).

Revision ID: b3d9e1f0c2a7
Revises: 2afcaf75f8d2
Create Date: 2026-12-25 00:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b3d9e1f0c2a7'
down_revision: Union[str, None] = '2afcaf75f8d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE roadmaps SET is_active = false
        WHERE is_active = true
          AND id NOT IN (
            SELECT DISTINCT ON (user_id) id
            FROM roadmaps
            WHERE is_active = true
            ORDER BY user_id, created_at DESC
          )
        """
    )
    op.create_index(
        'ix_unique_active_roadmap_per_user',
        'roadmaps',
        ['user_id'],
        unique=True,
        postgresql_where=sa.text('is_active = true'),
    )


def downgrade() -> None:
    op.drop_index('ix_unique_active_roadmap_per_user', table_name='roadmaps')
