"""Integrations remember where their last sync stopped (Trakt, Simkl)

Revision ID: d8e2b6f41a07
Revises: c41d7a0e2f93
"""

import sqlalchemy as sa
from alembic import op

revision: str = "d8e2b6f41a07"
down_revision: str | None = "c41d7a0e2f93"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("integrations") as batch:
        batch.add_column(sa.Column("sync_state", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("integrations") as batch:
        batch.drop_column("sync_state")
