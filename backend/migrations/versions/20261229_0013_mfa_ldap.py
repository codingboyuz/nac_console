"""Two-step login and directory (LDAP) users

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-29 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.models.base import JsonType

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("auth_source", sa.String(length=8), server_default="local", nullable=False)
        )
        batch.add_column(sa.Column("totp_secret", sa.String(length=255), nullable=True))
        batch.add_column(
            sa.Column("totp_last_step", sa.Integer(), server_default="0", nullable=False)
        )
        batch.add_column(sa.Column("recovery_codes", JsonType, server_default="[]", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        for name in ("recovery_codes", "totp_last_step", "totp_secret", "auth_source"):
            batch.drop_column(name)
