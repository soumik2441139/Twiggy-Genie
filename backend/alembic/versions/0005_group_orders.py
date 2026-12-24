"""Add persistent group_orders, group_order_members, and group_order_items tables."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "group_orders",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "host_user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "restaurant_id",
            sa.String(length=80),
            sa.ForeignKey("restaurants.id"),
            nullable=True,
        ),
        sa.Column("invite_digest", sa.String(length=64), nullable=False, unique=True),
        sa.Column("invite_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "invite_revoked",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("budget_minor", sa.Integer(), nullable=True),
        sa.Column(
            "status", sa.String(length=16), nullable=False, server_default="OPEN"
        ),
        sa.Column("confirmation_digest", sa.String(length=64), nullable=True),
        sa.Column(
            "order_id",
            sa.String(length=36),
            sa.ForeignKey("orders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version >= 1", name="group_order_version"),
        sa.CheckConstraint(
            "budget_minor IS NULL OR budget_minor >= 0", name="group_order_budget"
        ),
        sa.CheckConstraint(
            "status IN ('OPEN','LOCKED','ORDERED','CANCELLED','EXPIRED')",
            name="group_order_status",
        ),
    )
    op.create_index(
        "ix_group_orders_host_created",
        "group_orders",
        ["host_user_id", "created_at"],
    )
    op.create_index(
        "ix_group_orders_expires",
        "group_orders",
        ["invite_expires_at"],
    )

    op.create_table(
        "group_order_members",
        sa.Column(
            "group_id",
            sa.String(length=36),
            sa.ForeignKey("group_orders.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("display_label", sa.String(length=64), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_group_order_members_user",
        "group_order_members",
        ["user_id"],
    )

    op.create_table(
        "group_order_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "group_id",
            sa.String(length=36),
            sa.ForeignKey("group_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dish_id",
            sa.String(length=80),
            sa.ForeignKey("dishes.id"),
            nullable=False,
        ),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity BETWEEN 1 AND 20", name="group_item_quantity"),
        sa.UniqueConstraint(
            "group_id", "user_id", "dish_id", name="uq_group_member_dish"
        ),
    )
    op.create_index(
        "ix_group_order_items_group",
        "group_order_items",
        ["group_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_group_order_items_group", table_name="group_order_items")
    op.drop_table("group_order_items")
    op.drop_index("ix_group_order_members_user", table_name="group_order_members")
    op.drop_table("group_order_members")
    op.drop_index("ix_group_orders_expires", table_name="group_orders")
    op.drop_index("ix_group_orders_host_created", table_name="group_orders")
    op.drop_table("group_orders")
