"""Transactional PostgreSQL group-ordering service reusing authoritative commerce policy."""

from datetime import datetime, timedelta
from secrets import token_urlsafe
from typing import cast

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth import Identity, digest, owner
from app.carts import Carts, cart_state
from app.catalogue import restaurant_view
from app.config import Settings
from app.db import Clock, Database
from app.errors import DomainError, missing
from app.models import (
    CartItem,
    Confirmation,
    Dish,
    GroupOrder,
    GroupOrderItem,
    GroupOrderMember,
    Order,
    Restaurant,
    User,
)
from app.orders import Orders, order_view, snapshot_digest
from app.policy import (
    HIGH_VALUE_MINOR,
    MAX_CART_LINES,
    MAX_CART_QUANTITY,
    dish_policy,
)
from app.schemas import (
    Constraints,
    GroupCheckoutRequest,
    GroupCheckoutResponse,
    GroupCreate,
    GroupCreateResponse,
    GroupItemAdd,
    GroupItemUpdate,
    GroupItemView,
    GroupJoin,
    GroupMemberView,
    GroupStatus,
    GroupView,
    Preview,
    city_keys,
    minor,
)
from app.telemetry import event

MAX_GROUP_MEMBERS = 20


class Groups:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        clock: Clock,
        carts: Carts,
        orders: Orders,
    ):
        self.db = db
        self.settings = settings
        self.clock = clock
        self.carts = carts
        self.orders = orders

    def _lock_group(self, session: Session, group_id: str) -> GroupOrder:
        group = session.scalar(
            select(GroupOrder).where(GroupOrder.id == group_id).with_for_update()
        )
        if group is None:
            raise missing("Group order")
        return group

    def _require_member(
        self, session: Session, group_id: str, user_id: str
    ) -> GroupOrderMember:
        member = session.scalar(
            select(GroupOrderMember).where(
                GroupOrderMember.group_id == group_id,
                GroupOrderMember.user_id == user_id,
            )
        )
        if member is None:
            raise DomainError(
                "NOT_A_MEMBER",
                "You do not have access to this group order.",
                403,
            )
        return member

    def _reconcile_status(
        self, session: Session, group: GroupOrder, now: datetime
    ) -> None:
        """Reconcile LOCKED/OPEN groups against authoritative orders and confirmation expiry."""
        if group.status == "LOCKED" and group.confirmation_digest:
            placed = session.scalar(
                select(Order).where(
                    Order.user_id == group.host_user_id,
                    Order.confirmation_digest == group.confirmation_digest,
                )
            )
            if placed is not None:
                group.order_id = placed.id
                group.status = "ORDERED"
                group.updated_at = now
                return
            conf = session.scalar(
                select(Confirmation).where(
                    Confirmation.user_id == group.host_user_id,
                    Confirmation.digest == group.confirmation_digest,
                )
            )
            if conf is None or (conf.consumed_at is None and conf.expires_at <= now):
                # Expired or abandoned checkout never leaves a group permanently locked.
                group.status = "OPEN"
                group.confirmation_digest = None
                group.version += 1
                group.updated_at = now
        if group.status == "OPEN" and group.invite_expires_at <= now:
            group.status = "EXPIRED"
            group.updated_at = now

    def _build_view(
        self, session: Session, group: GroupOrder, actor_user_id: str, now: datetime
    ) -> GroupView:
        members = list(
            session.scalars(
                select(GroupOrderMember)
                .where(GroupOrderMember.group_id == group.id)
                .order_by(GroupOrderMember.joined_at)
            )
        )
        label_by_user = {m.user_id: m.display_label for m in members}
        rows = list(
            session.scalars(
                select(GroupOrderItem)
                .where(GroupOrderItem.group_id == group.id)
                .order_by(GroupOrderItem.added_at, GroupOrderItem.id)
            )
        )
        dish_ids = list({r.dish_id for r in rows})
        dishes_by_id: dict[str, Dish] = {}
        if dish_ids:
            for d in session.scalars(select(Dish).where(Dish.id.in_(dish_ids))):
                dishes_by_id[d.id] = d

        restaurant_row = (
            session.get(Restaurant, group.restaurant_id)
            if group.restaurant_id
            else None
        )
        rest_view = (
            restaurant_view(restaurant_row, now) if restaurant_row is not None else None
        )

        subtotal_by_user: dict[str, int] = {m.user_id: 0 for m in members}
        item_views: list[GroupItemView] = []
        total_minor = 0
        for row in rows:
            dish = dishes_by_id.get(row.dish_id)
            if dish is None:
                continue
            line_total = dish.price_minor * row.quantity
            total_minor += line_total
            subtotal_by_user[row.user_id] = (
                subtotal_by_user.get(row.user_id, 0) + line_total
            )
            item_views.append(
                GroupItemView.model_validate(
                    {
                        "item_id": row.id,
                        "dish_id": row.dish_id,
                        "dish_name": dish.name,
                        "user_id": row.user_id,
                        "added_by_label": label_by_user.get(row.user_id, "Guest"),
                        "quantity": row.quantity,
                        "unit_price_minor": dish.price_minor,
                        "line_total_minor": line_total,
                        "available": dish.available is True,
                    }
                )
            )

        linked_order = None
        if group.order_id is not None:
            order_row = session.get(Order, group.order_id)
            if order_row is not None:
                linked_order = order_view(session, order_row)

        return GroupView.model_validate(
            {
                "group_id": group.id,
                "host_user_id": group.host_user_id,
                "is_host": actor_user_id == group.host_user_id,
                "status": cast(GroupStatus, group.status),
                "version": group.version,
                "restaurant": rest_view,
                "budget_minor": group.budget_minor,
                "total_minor": total_minor,
                "invite_expires_at": group.invite_expires_at,
                "invite_revoked": group.invite_revoked,
                "members": [
                    GroupMemberView.model_validate(
                        {
                            "user_id": m.user_id,
                            "display_label": m.display_label,
                            "is_host": m.user_id == group.host_user_id,
                            "subtotal_minor": subtotal_by_user.get(m.user_id, 0),
                        }
                    )
                    for m in members
                ],
                "items": item_views,
                "order": linked_order,
            }
        )

    def create(self, identity: Identity, data: GroupCreate) -> GroupCreateResponse:
        with self.db.transaction() as session:
            host = owner(session, identity)
            now = self.clock()
            raw_token = token_urlsafe(32)
            group = GroupOrder(
                host_user_id=host.id,
                invite_digest=digest(raw_token),
                invite_expires_at=now + timedelta(minutes=data.invite_ttl_minutes),
                invite_revoked=False,
                version=1,
                budget_minor=minor(data.budget) if data.budget is not None else None,
                status="OPEN",
                created_at=now,
                updated_at=now,
            )
            session.add(group)
            session.flush()
            session.add(
                GroupOrderMember(
                    group_id=group.id,
                    user_id=host.id,
                    display_label=data.display_label,
                    joined_at=now,
                )
            )
            session.flush()
            return GroupCreateResponse(
                group=self._build_view(session, group, host.id, now),
                invite_token=raw_token,
            )

    def join(self, identity: Identity, data: GroupJoin) -> GroupView:
        with self.db.transaction() as session:
            user = owner(session, identity)
            now = self.clock()
            group = session.scalar(
                select(GroupOrder)
                .where(GroupOrder.invite_digest == digest(data.invite_token))
                .with_for_update()
            )
            if group is None:
                raise DomainError(
                    "INVITE_INVALID", "Group invitation token is invalid.", 404
                )
            self._reconcile_status(session, group, now)
            if group.invite_revoked or group.status != "OPEN":
                raise DomainError(
                    "INVITE_UNAVAILABLE",
                    "This group invitation is expired, revoked, or no longer open.",
                    409,
                )
            existing = session.scalar(
                select(GroupOrderMember).where(
                    GroupOrderMember.group_id == group.id,
                    GroupOrderMember.user_id == user.id,
                )
            )
            if existing is None:
                members = list(
                    session.scalars(
                        select(GroupOrderMember).where(
                            GroupOrderMember.group_id == group.id
                        )
                    )
                )
                if len(members) >= MAX_GROUP_MEMBERS:
                    raise DomainError(
                        "GROUP_FULL", "This group order has reached its member limit."
                    )
                session.add(
                    GroupOrderMember(
                        group_id=group.id,
                        user_id=user.id,
                        display_label=data.display_label,
                        joined_at=now,
                    )
                )
                group.version += 1
                group.updated_at = now
                session.flush()
            return self._build_view(session, group, user.id, now)

    def get(self, identity: Identity, group_id: str) -> GroupView:
        with self.db.transaction() as session:
            now = self.clock()
            group = self._lock_group(session, group_id)
            self._require_member(session, group.id, identity.user_id)
            self._reconcile_status(session, group, now)
            return self._build_view(session, group, identity.user_id, now)

    def add_item(
        self, identity: Identity, group_id: str, data: GroupItemAdd
    ) -> GroupView:
        with self.db.transaction() as session:
            user = owner(session, identity)
            now = self.clock()
            group = self._lock_group(session, group_id)
            self._require_member(session, group.id, user.id)
            self._reconcile_status(session, group, now)
            if group.status != "OPEN":
                raise DomainError(
                    "GROUP_NOT_OPEN",
                    "Items cannot be added in the current group state.",
                    409,
                )
            if data.expected_version != group.version:
                raise DomainError(
                    "GROUP_VERSION_CONFLICT",
                    "The group order changed concurrently. Refresh and retry.",
                    409,
                )

            dish = session.get(Dish, data.dish_id)
            if dish is None:
                raise missing("Dish")
            restaurant = session.get(Restaurant, dish.restaurant_id)
            assert restaurant is not None
            host = session.get(User, group.host_user_id)
            assert host is not None

            if restaurant.city_key not in city_keys(host.city):
                raise DomainError(
                    "OUT_OF_LOCATION",
                    "The selected restaurant does not deliver to the host's city.",
                )
            if group.restaurant_id is not None and group.restaurant_id != restaurant.id:
                raise DomainError(
                    "MIXED_RESTAURANT",
                    "All group items must come from the same restaurant.",
                )

            # Enforce participant's own dietary, Jain, allergen, and live availability rules.
            dish_policy(user, dish, restaurant, Constraints(), now)

            existing = session.scalar(
                select(GroupOrderItem).where(
                    GroupOrderItem.group_id == group.id,
                    GroupOrderItem.user_id == user.id,
                    GroupOrderItem.dish_id == dish.id,
                )
            )
            if existing is not None:
                new_qty = existing.quantity + data.quantity
                if new_qty > 20:
                    raise DomainError(
                        "QUANTITY_LIMIT",
                        "Maximum quantity per dish per participant is 20.",
                    )
                existing.quantity = new_qty
            else:
                session.add(
                    GroupOrderItem(
                        group_id=group.id,
                        user_id=user.id,
                        dish_id=dish.id,
                        quantity=data.quantity,
                        added_at=now,
                    )
                )

            group.restaurant_id = restaurant.id
            group.version += 1
            group.updated_at = now
            session.flush()

            view = self._build_view(session, group, user.id, now)
            if group.budget_minor is not None and view.total_minor > group.budget_minor:
                raise DomainError(
                    "BUDGET_EXCEEDED",
                    "Adding this dish exceeds the group order budget.",
                )
            return view

    def update_item(
        self, identity: Identity, group_id: str, item_id: str, data: GroupItemUpdate
    ) -> GroupView:
        with self.db.transaction() as session:
            now = self.clock()
            group = self._lock_group(session, group_id)
            self._require_member(session, group.id, identity.user_id)
            self._reconcile_status(session, group, now)
            if group.status != "OPEN":
                raise DomainError(
                    "GROUP_NOT_OPEN",
                    "Items cannot be edited in the current group state.",
                    409,
                )
            if data.expected_version != group.version:
                raise DomainError(
                    "GROUP_VERSION_CONFLICT",
                    "The group order changed concurrently. Refresh and retry.",
                    409,
                )
            item = session.scalar(
                select(GroupOrderItem).where(
                    GroupOrderItem.id == item_id,
                    GroupOrderItem.group_id == group.id,
                )
            )
            if item is None:
                raise missing("Group item")
            if item.user_id != identity.user_id:
                raise DomainError(
                    "ITEM_OWNERSHIP_REQUIRED",
                    "Participants may only modify their own selections.",
                    403,
                )
            item.quantity = data.quantity
            group.version += 1
            group.updated_at = now
            session.flush()
            view = self._build_view(session, group, identity.user_id, now)
            if group.budget_minor is not None and view.total_minor > group.budget_minor:
                raise DomainError(
                    "BUDGET_EXCEEDED",
                    "Updated quantity exceeds the group order budget.",
                )
            return view

    def delete_item(self, identity: Identity, group_id: str, item_id: str) -> GroupView:
        with self.db.transaction() as session:
            now = self.clock()
            group = self._lock_group(session, group_id)
            self._require_member(session, group.id, identity.user_id)
            self._reconcile_status(session, group, now)
            if group.status != "OPEN":
                raise DomainError(
                    "GROUP_NOT_OPEN",
                    "Items cannot be removed in the current group state.",
                    409,
                )
            item = session.scalar(
                select(GroupOrderItem).where(
                    GroupOrderItem.id == item_id,
                    GroupOrderItem.group_id == group.id,
                )
            )
            if item is None:
                raise missing("Group item")
            if (
                item.user_id != identity.user_id
                and group.host_user_id != identity.user_id
            ):
                raise DomainError(
                    "ITEM_OWNERSHIP_REQUIRED",
                    "Participants may only remove their own selections.",
                    403,
                )
            session.delete(item)
            session.flush()
            remaining = session.scalar(
                select(GroupOrderItem.id)
                .where(GroupOrderItem.group_id == group.id)
                .limit(1)
            )
            if remaining is None:
                group.restaurant_id = None
            group.version += 1
            group.updated_at = now
            return self._build_view(session, group, identity.user_id, now)

    def leave(self, identity: Identity, group_id: str) -> None:
        with self.db.transaction() as session:
            now = self.clock()
            group = self._lock_group(session, group_id)
            member = self._require_member(session, group.id, identity.user_id)
            self._reconcile_status(session, group, now)
            if identity.user_id == group.host_user_id:
                raise DomainError(
                    "HOST_CANNOT_LEAVE",
                    "The host cannot leave an active group; cancel the group instead.",
                )
            if group.status == "LOCKED":
                raise DomainError(
                    "GROUP_LOCKED",
                    "Cannot leave while host checkout is in progress.",
                    409,
                )
            session.execute(
                delete(GroupOrderItem).where(
                    GroupOrderItem.group_id == group.id,
                    GroupOrderItem.user_id == identity.user_id,
                )
            )
            session.delete(member)
            session.flush()
            remaining = session.scalar(
                select(GroupOrderItem.id)
                .where(GroupOrderItem.group_id == group.id)
                .limit(1)
            )
            if remaining is None:
                group.restaurant_id = None
            group.version += 1
            group.updated_at = now

    def cancel(self, identity: Identity, group_id: str) -> GroupView:
        with self.db.transaction() as session:
            now = self.clock()
            group = self._lock_group(session, group_id)
            if identity.user_id != group.host_user_id:
                raise DomainError(
                    "HOST_ONLY", "Only the host may cancel this group order.", 403
                )
            self._reconcile_status(session, group, now)
            if group.status == "ORDERED":
                raise DomainError(
                    "ALREADY_ORDERED",
                    "Group order has already been placed; cancel the order instead.",
                    409,
                )
            group.status = "CANCELLED"
            group.invite_revoked = True
            group.confirmation_digest = None
            group.version += 1
            group.updated_at = now
            return self._build_view(session, group, identity.user_id, now)

    def unlock(self, identity: Identity, group_id: str) -> GroupView:
        """Allow host to abandon pending checkout and reopen the group cleanly."""
        with self.db.transaction() as session:
            now = self.clock()
            group = self._lock_group(session, group_id)
            if identity.user_id != group.host_user_id:
                raise DomainError(
                    "HOST_ONLY", "Only the host may unlock this group order.", 403
                )
            self._reconcile_status(session, group, now)
            if group.status == "ORDERED":
                raise DomainError(
                    "ALREADY_ORDERED", "Group order has already been placed.", 409
                )
            if group.status == "LOCKED":
                group.status = "OPEN"
                group.confirmation_digest = None
                group.version += 1
                group.updated_at = now
            return self._build_view(session, group, identity.user_id, now)

    def checkout(
        self, identity: Identity, group_id: str, command: GroupCheckoutRequest
    ) -> GroupCheckoutResponse:
        """Atomically validate all group items, populate host cart, and issue snapshot preview.

        If ANY validation fails (availability, diet, allergen, budget, existing host cart),
        the transaction rolls back completely — host cart is untouched and group stays OPEN.
        """
        with self.db.transaction() as session:
            now = self.clock()
            group = self._lock_group(session, group_id)
            if identity.user_id != group.host_user_id:
                raise DomainError(
                    "HOST_ONLY", "Only the host may initiate group checkout.", 403
                )
            self._reconcile_status(session, group, now)
            if group.status != "OPEN":
                raise DomainError(
                    "GROUP_NOT_OPEN",
                    f"Group order cannot start checkout from status '{group.status}'.",
                    409,
                )
            if command.expected_version != group.version:
                raise DomainError(
                    "GROUP_VERSION_CONFLICT",
                    "The group order changed concurrently. Refresh and review again.",
                    409,
                )

            host = owner(session, identity, lock=True)
            cart, existing_cart_items = cart_state(session, host)
            if existing_cart_items and not command.replace_existing_cart:
                raise DomainError(
                    "HOST_CART_NOT_EMPTY",
                    "Your personal cart already has items. Confirm replacing your cart to checkout this group order.",
                    409,
                )

            group_rows = list(
                session.scalars(
                    select(GroupOrderItem).where(GroupOrderItem.group_id == group.id)
                )
            )
            if not group_rows:
                raise DomainError(
                    "EMPTY_GROUP", "Add at least one dish before group checkout."
                )

            aggregated: dict[str, int] = {}
            for row in group_rows:
                aggregated[row.dish_id] = aggregated.get(row.dish_id, 0) + row.quantity
            if len(aggregated) > MAX_CART_LINES:
                raise DomainError(
                    "CART_LINE_LIMIT", "Group order exceeds maximum distinct dishes."
                )
            if sum(aggregated.values()) > MAX_CART_QUANTITY:
                raise DomainError(
                    "CART_QUANTITY_LIMIT",
                    "Group order exceeds maximum total item quantity.",
                )

            # Validate EVERY aggregated item BEFORE modifying host cart_items.
            validated_snapshot = self.carts.snapshot(
                session,
                host,
                cart,
                aggregated,
                Constraints(),
                now,
                enforce=True,
                lock_catalogue=True,
            )
            if (
                group.budget_minor is not None
                and validated_snapshot.total_minor > group.budget_minor
            ):
                raise DomainError(
                    "BUDGET_EXCEEDED",
                    "The combined group order exceeds the group budget.",
                )

            # Atomic replacement of host cart inside the same transaction.
            session.execute(delete(CartItem).where(CartItem.user_id == host.id))
            for dish_id, qty in sorted(aggregated.items()):
                session.add(CartItem(user_id=host.id, dish_id=dish_id, quantity=qty))
            cart.constraints = {}
            cart.version += 1
            session.flush()

            final_snapshot = self.carts.snapshot(
                session,
                host,
                cart,
                aggregated,
                Constraints(),
                now,
                enforce=True,
                lock_catalogue=False,
            )
            token = token_urlsafe(32)
            expires = now + timedelta(seconds=self.settings.confirmation_seconds)
            needs_approval = final_snapshot.total_minor > HIGH_VALUE_MINOR
            conf_digest = digest(token)
            session.add(
                Confirmation(
                    digest=conf_digest,
                    user_id=host.id,
                    cart_id=cart.id,
                    cart_version=cart.version,
                    profile_version=host.version,
                    snapshot_digest=snapshot_digest(final_snapshot),
                    total_minor=final_snapshot.total_minor,
                    needs_approval=needs_approval,
                    expires_at=expires,
                    created_at=now,
                )
            )
            event(
                session,
                host.id,
                cart.id,
                "ORDER_PREVIEWED",
                now,
                {
                    "version": cart.version,
                    "total_minor": final_snapshot.total_minor,
                    "group_id": group.id,
                },
            )
            group.status = "LOCKED"
            group.confirmation_digest = conf_digest
            group.version += 1
            group.updated_at = now
            session.flush()

            return GroupCheckoutResponse(
                group=self._build_view(session, group, host.id, now),
                preview=Preview(
                    cart=final_snapshot,
                    confirmation_id=token,
                    expires_at=expires,
                    requires_high_value_approval=needs_approval,
                ),
            )
