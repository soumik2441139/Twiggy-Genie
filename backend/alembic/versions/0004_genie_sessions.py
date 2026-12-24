"""Add persistent genie_sessions table for cross-instance conversation continuity."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "genie_sessions",
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "state_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("state_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("profile_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("lease_owner", sa.String(length=64), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state_version >= 1 AND schema_version >= 1 AND profile_version >= 1",
            name="genie_session_versions",
        ),
        sa.CheckConstraint(
            "pg_column_size(state_json) <= 131072",
            name="genie_session_state_size",
        ),
    )
    op.create_index(
        "ix_genie_sessions_expires_at",
        "genie_sessions",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_genie_sessions_expires_at", table_name="genie_sessions")
    op.drop_table("genie_sessions")
