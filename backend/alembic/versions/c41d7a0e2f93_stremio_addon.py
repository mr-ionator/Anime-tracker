"""Stremio addon: personal links and now playing

Revision ID: c41d7a0e2f93
Revises: a7c3e91b5d24
"""

import sqlalchemy as sa
from alembic import op

revision: str = "c41d7a0e2f93"
down_revision: str | None = "a7c3e91b5d24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "addon_keys",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("encrypted_token", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_addon_keys_token_hash", "addon_keys", ["token_hash"], unique=True)
    op.create_table(
        "now_playing",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("anime_id", sa.Integer(), sa.ForeignKey("anime.id", ondelete="CASCADE"), nullable=False),
        sa.Column("episode", sa.Integer(), nullable=False),
        sa.Column("video_id", sa.String(128), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("position_s", sa.Float(), nullable=False),
        sa.Column("position_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_s", sa.Float(), nullable=True),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("now_playing")
    op.drop_table("addon_keys")
