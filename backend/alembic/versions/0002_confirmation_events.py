"""Record durable confirmation expiry events."""

import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "order_confirmations",
        sa.Column("expired_event_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "confirmation_due",
        "order_confirmations",
        ["expires_at"],
        postgresql_where=sa.text("consumed_at IS NULL AND expired_event_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("confirmation_due", table_name="order_confirmations")
    op.drop_column("order_confirmations", "expired_event_at")
