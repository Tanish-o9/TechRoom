"""room_membership_and_visibility

Revision ID: 0002_room_membership
Revises: 0001_ecosystem
Create Date: 2026-12-01 16:50:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_room_membership"
down_revision = "0001_ecosystem"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "engineering_rooms",
        sa.Column("visibility", sa.String(length=20), nullable=False, server_default="public"),
    )
    op.create_table(
        "engineering_room_members",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("room_id", sa.String(length=36), sa.ForeignKey("engineering_rooms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(length=30), nullable=False, server_default="member"),
        sa.UniqueConstraint("room_id", "user_id", name="uq_room_member"),
    )
    op.create_index("ix_engineering_room_members_room_id", "engineering_room_members", ["room_id"])
    op.create_index("ix_engineering_room_members_user_id", "engineering_room_members", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_engineering_room_members_user_id", table_name="engineering_room_members")
    op.drop_index("ix_engineering_room_members_room_id", table_name="engineering_room_members")
    op.drop_table("engineering_room_members")
    op.drop_column("engineering_rooms", "visibility")
