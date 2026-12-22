"""Store official catalogue price bands, ratings and numeric spice levels."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("restaurants", sa.Column("price_band", sa.Integer()))
    op.create_check_constraint(
        "restaurant_price_band", "restaurants", "price_band BETWEEN 1 AND 4"
    )
    op.add_column("dishes", sa.Column("rating", sa.Float()))
    op.create_check_constraint("dish_rating", "dishes", "rating BETWEEN 0 AND 5")
    op.add_column("dishes", sa.Column("spice_level", sa.Integer()))
    op.create_check_constraint(
        "dish_spice_level", "dishes", "spice_level BETWEEN 0 AND 5"
    )


def downgrade() -> None:
    op.drop_constraint("dish_spice_level", "dishes", type_="check")
    op.drop_column("dishes", "spice_level")
    op.drop_constraint("dish_rating", "dishes", type_="check")
    op.drop_column("dishes", "rating")
    op.drop_constraint("restaurant_price_band", "restaurants", type_="check")
    op.drop_column("restaurants", "price_band")
