"""Collect read-only PostgreSQL plan evidence for catalogue and scheduler lookups."""

import json

from sqlalchemy import text

from app.config import Settings
from app.db import Database

QUERIES = {
    "catalogue": """
        SELECT r.id, d.id FROM restaurants AS r JOIN dishes AS d ON r.id = d.restaurant_id
        WHERE r.city_key = :city AND d.available AND d.diet = 'veg'
          AND d.price_minor <= :budget AND d.allergens IS NOT NULL
          AND NOT (d.allergens && ARRAY['peanut']::varchar[])
        ORDER BY r.id, d.id
    """,
    "due_orders": """
        SELECT id FROM orders WHERE next_transition_at <= now()
        ORDER BY next_transition_at, id LIMIT 50
    """,
    "expiring_confirmations": """
        SELECT digest FROM order_confirmations WHERE expires_at <= now()
          AND consumed_at IS NULL AND expired_event_at IS NULL
        ORDER BY expires_at, digest LIMIT 50
    """,
}


def main() -> None:
    db = Database(Settings())
    try:
        with db.transaction() as session:
            session.execute(text("SET TRANSACTION READ ONLY"))
            result = {
                name: session.execute(
                    text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query),
                    {"city": "bangalore", "budget": 30000},
                ).scalar_one()
                for name, query in QUERIES.items()
            }
        print(json.dumps(result, indent=2))
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    main()
