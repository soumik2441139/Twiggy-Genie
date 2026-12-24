import argparse
from datetime import timedelta

from sqlalchemy import delete, func, literal, or_, select

from app.config import Settings
from app.db import Database, utcnow
from app.models import AuthSession, GenieSession, GroupOrder, RateBucket, User


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prune expired sessions and synthetic evaluation accounts"
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply retention rules. Default is dry run.",
    )
    args = parser.parse_args()
    db = Database(Settings())
    now = utcnow()
    targets = {
        "evaluation_users": (
            User,
            (User.evaluation.is_(True), User.created_at < now - timedelta(days=7)),
        ),
        "auth_sessions": (
            AuthSession,
            (
                or_(
                    AuthSession.revoked_at < now - timedelta(days=1),
                    (AuthSession.access_expires < now)
                    & (
                        AuthSession.refresh_expires.is_(None)
                        | (AuthSession.refresh_expires < now)
                    ),
                ),
            ),
        ),
        "rate_limits": (
            RateBucket,
            (RateBucket.minute < int((now - timedelta(days=1)).timestamp()) // 60,),
        ),
        "genie_sessions": (
            GenieSession,
            (
                GenieSession.expires_at < now,
                or_(
                    GenieSession.lease_owner.is_(None),
                    GenieSession.lease_expires_at <= now,
                ),
            ),
        ),
        "group_orders": (
            GroupOrder,
            (
                GroupOrder.status.in_(("OPEN", "EXPIRED", "CANCELLED")),
                GroupOrder.invite_expires_at < now - timedelta(days=1),
            ),
        ),
    }
    try:
        with db.transaction() as session:
            for name, (table, criteria) in targets.items():
                if args.apply:
                    deleted = delete(table).where(*criteria).returning(literal(1)).cte()
                    print(
                        name, session.scalar(select(func.count()).select_from(deleted))
                    )
                else:
                    print(
                        name,
                        session.scalar(
                            select(func.count()).select_from(table).where(*criteria)
                        ),
                    )
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    main()
