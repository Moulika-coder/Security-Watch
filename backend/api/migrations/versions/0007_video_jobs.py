"""uploaded video analysis jobs

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-25 15:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "video_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=200), nullable=False),
        sa.Column("stored_file", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=True),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["camera_id"], ["cameras.id"], name="fk_video_jobs_camera_id", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["users.id"], name="fk_video_jobs_created_by_id", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("video_jobs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_video_jobs_status"), ["status"], unique=False)
        batch_op.create_index(batch_op.f("ix_video_jobs_created_at"), ["created_at"], unique=False)
    with op.batch_alter_table("incidents", schema=None) as batch_op:
        batch_op.add_column(sa.Column("video_job_id", sa.Integer(), nullable=True))
        batch_op.create_index(
            batch_op.f("ix_incidents_video_job_id"), ["video_job_id"], unique=False
        )
        batch_op.create_foreign_key(
            "fk_incidents_video_job_id", "video_jobs", ["video_job_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    with op.batch_alter_table("incidents", schema=None) as batch_op:
        batch_op.drop_constraint("fk_incidents_video_job_id", type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_incidents_video_job_id"))
        batch_op.drop_column("video_job_id")
    with op.batch_alter_table("video_jobs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_video_jobs_created_at"))
        batch_op.drop_index(batch_op.f("ix_video_jobs_status"))
    op.drop_table("video_jobs")
