"""incident clips and details, camera exit zone

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-25 13:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("incidents", schema=None) as batch_op:
        batch_op.add_column(sa.Column("clip_file", sa.String(length=80), nullable=True))
        batch_op.add_column(
            sa.Column("details", sa.String(length=300), nullable=False, server_default="")
        )
    with op.batch_alter_table("cameras", schema=None) as batch_op:
        batch_op.add_column(sa.Column("exit_zone", sa.String(length=60), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("cameras", schema=None) as batch_op:
        batch_op.drop_column("exit_zone")
    with op.batch_alter_table("incidents", schema=None) as batch_op:
        batch_op.drop_column("details")
        batch_op.drop_column("clip_file")
