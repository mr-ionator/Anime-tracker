"""Sign in with Google / AniList / MAL, and password reset

Revision ID: a7c3e91b5d24
Revises: 870f31c0a18e
"""

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e91b5d24"
down_revision: str | None = "870f31c0a18e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("email_verified", sa.Boolean(), server_default=sa.false(), nullable=False))
        batch.alter_column("email", existing_type=sa.String(320), nullable=True)
        batch.alter_column("password_hash", existing_type=sa.String(255), nullable=True)
    with op.batch_alter_table("oauth_states") as batch:
        batch.alter_column("user_id", existing_type=sa.Integer(), nullable=True)
        batch.add_column(sa.Column("browser_hash", sa.String(64), nullable=True))
        batch.add_column(sa.Column("app_challenge", sa.String(64), nullable=True))
    op.create_table(
        "identities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("provider_user_id", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("provider", "provider_user_id"),
    )
    op.create_index("ix_identities_user_id", "identities", ["user_id"])
    op.create_table(
        "auth_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("purpose", sa.String(20), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("challenge", sa.String(64), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_auth_tokens_user_id", "auth_tokens", ["user_id"])
    op.create_index("ix_auth_tokens_token_hash", "auth_tokens", ["token_hash"], unique=True)
    # Accounts that already linked AniList / MAL can sign in with them too.
    op.execute(
        "INSERT INTO identities (user_id, provider, provider_user_id, created_at) "
        "SELECT MIN(user_id), provider, external_user_id, MIN(created_at) FROM integrations "
        "WHERE provider IN ('anilist', 'mal') AND external_user_id IS NOT NULL AND external_user_id <> '' "
        "GROUP BY provider, external_user_id"
    )


def downgrade() -> None:
    op.drop_table("auth_tokens")
    op.drop_table("identities")
    with op.batch_alter_table("oauth_states") as batch:
        batch.drop_column("app_challenge")
        batch.drop_column("browser_hash")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("email_verified")
