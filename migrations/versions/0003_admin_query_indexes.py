"""index admin dashboard and listing queries

Revision ID: 0003
Revises: 0002
"""
from typing import Sequence, Union

from alembic import op


revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_users_created_at", "users", ["created_at"], unique=False)
    op.create_index("ix_dub_jobs_created_at", "dub_jobs", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_dub_jobs_created_at", table_name="dub_jobs")
    op.drop_index("ix_users_created_at", table_name="users")
