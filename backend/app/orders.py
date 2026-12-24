from collections import Counter
from datetime import datetime, timedelta
from secrets import token_urlsafe
from typing import cast

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.auth import Auth, Identity, digest, owner
from app.carts import Carts, cart_state
from app.config import Settings
from app.db import Clock, Database
from app.errors import DomainError, missing
from app.models import (
    Cart,
    CartItem,
    Confirmation,
    Event,
    Order,
    OrderHistory,
    OrderItem,
    User,
)
from app.policy import HIGH_VALUE_MINOR
from app.schemas import (
    Approval,
    CartView,
    Constraints,
    EventView,
    Frequency,
    OrderLine,
    OrderView,
    Placement,
    Preferences,
    Preview,
    Status,
    StatusChange,
)
from app.telemetry import event

NEXT_STATE = {
    "PLACED": "ACCEPTED",
    "ACCEPTED": "PREPARING",
    "PREPARING": "OUT_FOR_DELIVERY",
    "OUT_FOR_DELIVERY": "DELIVERED",
}
CANCELLABLE = {"PLACED", "ACCEPTED"}


def snapshot_digest(snapshot: CartView, *, legacy: bool = False) -> str:
    if legacy:
        # Allow confirmations issued before numeric spice appeared in the snapshot.
        return digest(
            snapshot.model_dump_json(
                exclude={
                    "constraints": {"max_spice_level"},
                    "items": {"__all__": {"spice_level"}},
                }
            )
        )
    return digest(snapshot.model_dump_json())


def order_view(session: Session, row: Order) -> OrderView:
    items = session.scalars(
        select(OrderItem)
        .where(OrderItem.order_id == row.id)
        .order_by(OrderItem.dish_id)
    )
    history = session.scalars(
        select(OrderHistory).where(OrderHistory.order_id == row.id)
    )
    timeline = {item.status: item.at for item in history}
    states = (*NEXT_STATE, "DELIVERED", "CANCELLED")
    return OrderView.model_validate(
        {
            "order_id": row.id,
            "restaurant_id": row.restaurant_id,
            "restaurant_name": row.restaurant_name,
            "status": row.status,
            "total_minor": row.total_minor,
            "eta_minutes": row.eta_minutes,
            "created_at": row.created_at,
            "items": [
                OrderLine(
                    dish_id=item.dish_id,
                    name=item.name,
                    quantity=item.quantity,
                    unit_price_minor=item.unit_price_minor,
                )
                for item in items
            ],
            "history": [
                StatusChange(status=cast(Status, state), at=timeline[state])
                for state in states
                if state in timeline
            ],
        }
    )


class Orders:
    def __init__(self, db: Database, settings: Settings, clock: Clock, carts: Carts):
        self.db, self.settings, self.clock, self.carts = db, settings, clock, carts
        self.step = timedelta(seconds=settings.simulator_step_seconds)

    def _snapshot(self, session: Session, user: User) -> tuple[Cart, CartView]:
        cart, items = cart_state(session, user)
        if not items:
            raise DomainError("EMPTY_CART", "Add at least one dish before checkout.")
        result = self.carts.snapshot(
            session,
            user,
            cart,
            items,
            Constraints.model_validate(cart.constraints),
            self.clock(),
            enforce=True,
            lock_catalogue=True,
        )
        return cart, result

    def preview(self, identity: Identity) -> Preview:
        with self.db.transaction() as session:
            user = owner(session, identity, lock=True)
            pending = session.scalar(
                select(func.count())
                .select_from(Confirmation)
                .where(
                    Confirmation.user_id == user.id,
                    Confirmation.expires_at > self.clock(),
                    Confirmation.consumed_at.is_(None),
                )
            )
            if pending is not None and pending >= 20:
                raise DomainError(
                    "PREVIEW_QUOTA",
                    "Too many pending previews. Try again after one expires.",
                    429,
                )
            cart, snapshot = self._snapshot(session, user)
            now = self.clock()
            raw = token_urlsafe(32)
            high_value = snapshot.total_minor > HIGH_VALUE_MINOR
            expires = now + timedelta(seconds=self.settings.confirmation_seconds)
            session.add(
                Confirmation(
                    digest=digest(raw),
                    user_id=user.id,
                    cart_id=cart.id,
                    cart_version=cart.version,
                    profile_version=user.version,
                    snapshot_digest=snapshot_digest(snapshot),
                    total_minor=snapshot.total_minor,
                    issued_at=now,
                    expires_at=expires,
                    needs_approval=high_value,
                )
            )
            event(
                session,
                user.id,
                cart.id,
                "ORDER_PREVIEWED",
                now,
                {"version": cart.version, "high_value": high_value},
            )
            return Preview(
                cart=snapshot,
                confirmation_id=raw,
                expires_at=expires,
                requires_high_value_approval=high_value,
            )

    def _confirmation(self, session: Session, user: User, raw: str) -> Confirmation:
        confirmation = session.scalar(
            select(Confirmation)
            .where(
                Confirmation.digest == digest(raw),
                Confirmation.user_id == user.id,
            )
            .with_for_update()
        )
        if confirmation is None or confirmation.user_id != user.id:
            raise DomainError(
                "INVALID_CONFIRMATION",
                "The confirmation is invalid for this account.",
                404,
            )
        return confirmation

    def _validate(
        self, session: Session, user: User, confirmation: Confirmation
    ) -> tuple[Cart, CartView]:
        if confirmation.consumed_at is not None:
            raise DomainError("CONFIRMATION_USED", "The confirmation was already used.")
        if confirmation.expires_at <= self.clock():
            raise DomainError(
                "CONFIRMATION_EXPIRED",
                "Preview the cart again before placing this order.",
            )
        cart = session.get(Cart, user.id)
        if (
            cart is None
            or cart.id != confirmation.cart_id
            or cart.version != confirmation.cart_version
        ):
            raise DomainError(
                "CART_CHANGED", "The cart changed since preview. Preview it again."
            )
        if user.version != confirmation.profile_version:
            raise DomainError(
                "PROFILE_CHANGED",
                "Your profile changed since preview. Preview the cart again.",
            )
        _, snapshot = self._snapshot(session, user)
        if confirmation.expires_at <= self.clock():
            raise DomainError(
                "CONFIRMATION_EXPIRED",
                "Preview the cart again before placing this order.",
            )
        if snapshot.total_minor != confirmation.total_minor or (
            snapshot_digest(snapshot) != confirmation.snapshot_digest
            and (
                snapshot.constraints.max_spice_level is not None
                or snapshot_digest(snapshot, legacy=True)
                != confirmation.snapshot_digest
            )
        ):
            raise DomainError(
                "CATALOGUE_CHANGED",
                "The catalogue changed since preview. Preview the cart again.",
            )
        return cart, snapshot

    def approve(self, identity: Identity, approval: Approval) -> None:
        with self.db.transaction() as session:
            user = owner(session, identity, lock=True)
            confirmation = self._confirmation(session, user, approval.confirmation_id)
            self._validate(session, user, confirmation)
            if not confirmation.needs_approval:
                raise DomainError(
                    "APPROVAL_NOT_REQUIRED",
                    "This order does not require high-value acknowledgement.",
                )
            if confirmation.approved_at is None:
                confirmation.approved_at = self.clock()

    def place(self, identity: Identity, command: Placement) -> OrderView:
        with self.db.transaction() as session:
            user = owner(session, identity, lock=True)
            confirmation = self._confirmation(session, user, command.confirmation_id)
            if command.idempotency_key:
                keyed = session.scalar(
                    select(Order).where(
                        Order.user_id == user.id,
                        Order.idempotency_key == command.idempotency_key,
                    )
                )
                if keyed is not None:
                    if keyed.confirmation_digest != confirmation.digest:
                        raise DomainError(
                            "IDEMPOTENCY_CONFLICT",
                            "The key already belongs to another confirmation.",
                        )
                    return order_view(session, keyed)
            if confirmation.consumed_at is not None:
                existing = session.scalar(
                    select(Order).where(
                        Order.user_id == user.id,
                        Order.confirmation_digest == confirmation.digest,
                    )
                )
                if existing is not None:
                    return order_view(session, existing)
            cart, snapshot = self._validate(session, user, confirmation)
            if (
                snapshot.total_minor > HIGH_VALUE_MINOR
                and confirmation.approved_at is None
            ):
                if not command.acknowledge_high_value:
                    raise DomainError(
                        "HIGH_VALUE_APPROVAL_REQUIRED",
                        "Acknowledge the high-value preview before checkout.",
                    )
                confirmation.approved_at = self.clock()
            if user.evaluation:
                orders = session.scalar(
                    select(func.count())
                    .select_from(Order)
                    .where(Order.user_id == user.id)
                )
                if orders is not None and orders >= 20:
                    raise DomainError(
                        "ORDER_QUOTA",
                        "The evaluation account has reached its order limit.",
                        429,
                    )
            now = self.clock()
            restaurant = snapshot.restaurant
            assert restaurant is not None
            order = Order(
                user_id=user.id,
                confirmation_digest=confirmation.digest,
                idempotency_key=command.idempotency_key,
                restaurant_id=restaurant.restaurant_id,
                restaurant_name=restaurant.name,
                status="PLACED",
                total_minor=snapshot.total_minor,
                eta_minutes=snapshot.eta_minutes,
                created_at=now,
                next_transition_at=now + self.step,
            )
            session.add(order)
            session.flush()
            session.add_all(
                [
                    OrderItem(
                        order_id=order.id,
                        dish_id=line.dish_id,
                        name=line.name,
                        quantity=line.quantity,
                        unit_price_minor=line.price_minor,
                        attributes=line.model_dump(mode="json"),
                    )
                    for line in snapshot.items
                ]
            )
            session.add(OrderHistory(order_id=order.id, status=order.status, at=now))
            confirmation.consumed_at = now
            session.execute(delete(CartItem).where(CartItem.user_id == user.id))
            cart.version += 1
            cart.constraints = {}
            event(session, user.id, order.id, "ORDER_PLACED", now, {"status": "PLACED"})
            event(
                session,
                user.id,
                cart.id,
                "CART_UPDATED",
                now,
                {"version": cart.version},
            )
            return order_view(session, order)

    def _owned_order(
        self, session: Session, identity: Identity, order_id: str, *, lock: bool = False
    ) -> Order:
        query = select(Order).where(
            Order.id == order_id, Order.user_id == identity.user_id
        )
        row = session.scalar(
            query.with_for_update() if lock else query.with_for_update(read=True)
        )
        if row is None:
            raise missing("Order")
        return row

    def _maybe_tick(self) -> None:
        if self.settings.simulator_on_demand:
            self.tick()

    def list_orders(
        self, identity: Identity, *, limit: int = 20, offset: int = 0
    ) -> list[OrderView]:
        """Return bounded, deterministically ordered orders owned by the authenticated user."""
        with self.db.transaction() as session:
            rows = list(
                session.scalars(
                    select(Order)
                    .where(Order.user_id == identity.user_id)
                    .order_by(Order.created_at.desc(), Order.id.desc())
                    .offset(offset)
                    .limit(limit)
                )
            )
            if not rows:
                return []
            order_ids = [row.id for row in rows]
            items_by_order: dict[str, list[OrderLine]] = {oid: [] for oid in order_ids}
            for item in session.scalars(
                select(OrderItem)
                .where(OrderItem.order_id.in_(order_ids))
                .order_by(OrderItem.order_id, OrderItem.dish_id)
            ):
                items_by_order[item.order_id].append(
                    OrderLine(
                        dish_id=item.dish_id,
                        name=item.name,
                        quantity=item.quantity,
                        unit_price_minor=item.unit_price_minor,
                    )
                )
            history_by_order: dict[str, dict[str, datetime]] = {
                oid: {} for oid in order_ids
            }
            for hist in session.scalars(
                select(OrderHistory).where(OrderHistory.order_id.in_(order_ids))
            ):
                history_by_order[hist.order_id][hist.status] = hist.at
            states = (*NEXT_STATE, "DELIVERED", "CANCELLED")
            return [
                OrderView.model_validate(
                    {
                        "order_id": row.id,
                        "restaurant_id": row.restaurant_id,
                        "restaurant_name": row.restaurant_name,
                        "status": row.status,
                        "total_minor": row.total_minor,
                        "eta_minutes": row.eta_minutes,
                        "created_at": row.created_at,
                        "items": items_by_order[row.id],
                        "history": [
                            StatusChange(
                                status=cast(Status, state),
                                at=history_by_order[row.id][state],
                            )
                            for state in states
                            if state in history_by_order[row.id]
                        ],
                    }
                )
                for row in rows
            ]

    def track(self, identity: Identity, order_id: str) -> OrderView:
        self._maybe_tick()
        with self.db.transaction() as session:
            return order_view(session, self._owned_order(session, identity, order_id))

    def cancel(self, identity: Identity, order_id: str) -> OrderView:
        self._maybe_tick()
        with self.db.transaction() as session:
            order = self._owned_order(session, identity, order_id, lock=True)
            if order.status == "CANCELLED":
                return order_view(session, order)
            if order.status not in CANCELLABLE:
                raise DomainError(
                    "CANCELLATION_NOT_ALLOWED",
                    "Only placed or accepted orders may be canceled.",
                )
            self.transition(session, order, "CANCELLED", self.clock(), None)
            return order_view(session, order)

    @staticmethod
    def transition(
        session: Session,
        order: Order,
        status: str,
        at: datetime,
        next_at: datetime | None,
    ) -> None:
        order.status = status
        order.next_transition_at = next_at
        session.add(OrderHistory(order_id=order.id, status=status, at=at))
        kind = "ORDER_CANCELLED" if status == "CANCELLED" else "ORDER_STATUS_CHANGED"
        event(session, order.user_id, order.id, kind, at, {"status": status})

    def tick(self) -> int:
        with self.db.transaction() as session:
            now = self.clock()
            expired = session.scalars(
                select(Confirmation)
                .where(
                    Confirmation.expires_at <= now,
                    Confirmation.consumed_at.is_(None),
                    Confirmation.expired_event_at.is_(None),
                )
                .order_by(Confirmation.expires_at, Confirmation.digest)
                .limit(50)
                .with_for_update(skip_locked=True)
            )
            for confirmation in expired:
                confirmation.expired_event_at = now
                event(
                    session,
                    confirmation.user_id,
                    confirmation.cart_id,
                    "CONFIRMATION_EXPIRED",
                    now,
                    {"version": confirmation.cart_version},
                )
            due = list(
                session.scalars(
                    select(Order)
                    .where(Order.next_transition_at <= now)
                    .order_by(Order.next_transition_at, Order.id)
                    .limit(50)
                    .with_for_update(skip_locked=True)
                )
            )
            for order in due:
                status = NEXT_STATE[order.status]
                scheduled = order.next_transition_at
                assert scheduled is not None
                next_at = scheduled + self.step if status in NEXT_STATE else None
                self.transition(session, order, status, now, next_at)
            return len(due)

    def events(self, identity: Identity, order_id: str, cursor: int) -> list[EventView]:
        self._maybe_tick()
        with self.db.transaction() as session:
            self._owned_order(session, identity, order_id)
            rows = session.scalars(
                select(Event)
                .where(
                    Event.user_id == identity.user_id,
                    Event.resource_id == order_id,
                    Event.sequence > cursor,
                )
                .order_by(Event.sequence)
                .limit(25)
            )
            return [EventView.model_validate(row, from_attributes=True) for row in rows]

    def preferences(self, identity: Identity) -> Preferences:
        self._maybe_tick()
        with self.db.transaction() as session:
            user = owner(session, identity)
            rows = list(
                session.scalars(
                    select(Order)
                    .where(
                        Order.user_id == user.id,
                        Order.status == "DELIVERED",
                    )
                    .order_by(Order.created_at.desc(), Order.id)
                    .limit(50)
                )
            )
            dishes = Counter(
                session.scalars(
                    select(OrderItem.dish_id).where(
                        OrderItem.order_id.in_([row.id for row in rows]),
                    )
                )
            )
            restaurants = Counter(row.restaurant_id for row in rows)

            def top(counter: Counter[str]) -> list[Frequency]:
                return [
                    Frequency(id=key, order_count=count)
                    for key, count in sorted(
                        counter.items(), key=lambda pair: (-pair[1], pair[0])
                    )[:5]
                ]

            profile = Auth.profile(user)
            return Preferences.model_validate(
                {
                    "profile": profile.model_dump(
                        include={"diet", "allergens", "city", "budget"}
                    ),
                    "sample_orders": len(rows),
                    "frequent_dishes": top(dishes),
                    "frequent_restaurants": top(restaurants),
                    "typical_total_minor": sum(row.total_minor for row in rows)
                    // len(rows)
                    if rows
                    else None,
                    "observed_through": rows[0].created_at if rows else None,
                }
            )
