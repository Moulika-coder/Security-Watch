"""shop / home security mode for cameras and uploaded videos

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-01 15:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("cameras", "video_jobs"):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(
                sa.Column("mode", sa.String(length=10), nullable=False, server_default="shop")
            )


def downgrade() -> None:
    for table in ("video_jobs", "cameras"):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column("mode")
