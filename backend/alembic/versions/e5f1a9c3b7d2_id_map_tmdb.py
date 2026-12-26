"""id_map: TMDB ids and episode offsets

Revision ID: e5f1a9c3b7d2
Revises: d8e2b6f41a07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5f1a9c3b7d2"
down_revision: str | None = "d8e2b6f41a07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("id_map") as batch:
        batch.add_column(sa.Column("episode_offset", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("tmdb_tv_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("tmdb_movie_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("tmdb_season", sa.Integer(), nullable=True))
        batch.create_index("ix_id_map_tmdb_tv", ["tmdb_tv_id"])
        batch.create_index("ix_id_map_tmdb_movie", ["tmdb_movie_id"])
    # Items that were only ever in the Stremio library (never played) were filed as "unmatched";
    # they're re-sorted on the next sync.


def downgrade() -> None:
    with op.batch_alter_table("id_map") as batch:
        batch.drop_index("ix_id_map_tmdb_movie")
        batch.drop_index("ix_id_map_tmdb_tv")
        batch.drop_column("tmdb_season")
        batch.drop_column("tmdb_movie_id")
        batch.drop_column("tmdb_tv_id")
        batch.drop_column("episode_offset")
