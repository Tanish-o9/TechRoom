"""Add Comment.is_deleted and video_reports table for Phase 4.1.

Revision ID: 0003_phase4_1_social
Revises: 0002_room_membership
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op

revision = "0003_phase4_1_social"
down_revision = "0002_room_membership"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "comments",
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_comments_is_deleted", "comments", ["is_deleted"], unique=False)

    op.create_table(
        "video_reports",
        sa.Column("video_id", sa.String(length=36), nullable=False),
        sa.Column("reporter_id", sa.String(length=36), nullable=False),
        sa.Column("reason", sa.String(length=50), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="open"),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["video_id"], ["videos.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reporter_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("video_id", "reporter_id", name="uq_video_reporter_report"),
    )
    op.create_index("ix_video_reports_video_id", "video_reports", ["video_id"], unique=False)
    op.create_index("ix_video_reports_reporter_id", "video_reports", ["reporter_id"], unique=False)

    with op.batch_alter_table("video_processing_jobs") as batch_op:
        batch_op.create_unique_constraint("uq_video_job_type", ["video_id", "job_type"])


def downgrade() -> None:
    with op.batch_alter_table("video_processing_jobs") as batch_op:
        batch_op.drop_constraint("uq_video_job_type", type_="unique")

    op.drop_index("ix_video_reports_reporter_id", table_name="video_reports")
    op.drop_index("ix_video_reports_video_id", table_name="video_reports")
    op.drop_table("video_reports")

    op.drop_index("ix_comments_is_deleted", table_name="comments")
    op.drop_column("comments", "is_deleted")
