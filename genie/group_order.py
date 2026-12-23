"""Group ordering domain foundations with optimistic concurrency and host-only checkout.

Participants share only group-scoped items via an expiring, revocable invite token.
No participant can view another user's private profile, private cart, or private orders.
"""

from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe

from pydantic import Field

from genie.resilience import sanitize_untrusted_text
from genie.schemas import Schema


class GroupError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class GroupItem(Schema):
    dish_id: str
    dish_name: str
    unit_price_minor: int = Field(gt=0)
    quantity: int = Field(ge=1, le=20)
    added_by_user_id: str
    added_by_label: str


class GroupOrderSession(Schema):
    group_id: str
    host_user_id: str
    restaurant_id: str | None = None
    invite_token: str = Field(repr=False)
    invite_expires_at: datetime
    invite_revoked: bool = False
    version: int = 1
    budget_minor: int | None = Field(default=None, ge=0)
    participant_ids: list[str] = Field(default_factory=list)
    items: list[GroupItem] = Field(default_factory=list)
    locked_for_checkout: bool = False

    @property
    def total_minor(self) -> int:
        return sum(i.unit_price_minor * i.quantity for i in self.items)

    def per_participant_totals(self) -> dict[str, int]:
        totals: dict[str, int] = {}
        for item in self.items:
            totals[item.added_by_user_id] = (
                totals.get(item.added_by_user_id, 0)
                + item.unit_price_minor * item.quantity
            )
        return totals


class GroupOrderManager:
    """In-memory reference manager matching the proposed PostgreSQL group-order contract."""

    def __init__(self) -> None:
        self._groups: dict[str, GroupOrderSession] = {}
        self._by_token: dict[str, str] = {}

    def create_group(
        self,
        *,
        host_user_id: str,
        budget_minor: int | None = None,
        invite_ttl_minutes: int = 60,
    ) -> GroupOrderSession:
        gid = f"grp_{token_urlsafe(9)}"
        token = token_urlsafe(24)
        session = GroupOrderSession(
            group_id=gid,
            host_user_id=host_user_id,
            invite_token=token,
            invite_expires_at=datetime.now(UTC) + timedelta(minutes=invite_ttl_minutes),
            budget_minor=budget_minor,
            participant_ids=[host_user_id],
        )
        self._groups[gid] = session
        self._by_token[token] = gid
        return session

    def join_with_token(
        self, invite_token: str, user_id: str, *, now: datetime | None = None
    ) -> GroupOrderSession:
        gid = self._by_token.get(invite_token)
        if gid is None:
            raise GroupError("INVITE_INVALID", "Group invitation token is invalid.")
        group = self._groups[gid]
        t = now or datetime.now(UTC)
        if group.invite_revoked or t >= group.invite_expires_at:
            raise GroupError(
                "INVITE_EXPIRED", "Group invitation has expired or been revoked."
            )
        if group.locked_for_checkout:
            raise GroupError("GROUP_LOCKED", "Group order is locked for host checkout.")
        if user_id not in group.participant_ids:
            if len(group.participant_ids) >= 20:
                raise GroupError("GROUP_FULL", "Group order reached participant limit.")
            group.participant_ids.append(user_id)
        return group

    def revoke_invite(self, group_id: str, actor_user_id: str) -> None:
        group = self._require_group(group_id)
        if actor_user_id != group.host_user_id:
            raise GroupError("HOST_ONLY", "Only the host can revoke the invite link.")
        group.invite_revoked = True

    def add_item(
        self,
        *,
        group_id: str,
        actor_user_id: str,
        actor_label: str,
        expected_version: int,
        restaurant_id: str,
        dish_id: str,
        dish_name: str,
        unit_price_minor: int,
        quantity: int,
    ) -> GroupOrderSession:
        group = self._require_group(group_id)
        if actor_user_id not in group.participant_ids:
            raise GroupError("NOT_A_MEMBER", "Join the group before adding items.")
        if group.locked_for_checkout:
            raise GroupError("GROUP_LOCKED", "Group order is locked for host checkout.")
        if expected_version != group.version:
            raise GroupError(
                "CART_VERSION_CONFLICT",
                "Group cart changed concurrently. Refresh and retry.",
            )
        if group.restaurant_id is not None and group.restaurant_id != restaurant_id:
            raise GroupError(
                "RESTAURANT_CONFLICT",
                "All group items must come from the same restaurant.",
            )
        projected_total = group.total_minor + unit_price_minor * quantity
        if group.budget_minor is not None and projected_total > group.budget_minor:
            raise GroupError(
                "GROUP_BUDGET_EXCEEDED", "Adding this item exceeds the group budget."
            )

        clean_label = sanitize_untrusted_text(actor_label, max_chars=40)
        clean_dish = sanitize_untrusted_text(dish_name, max_chars=120)
        group.restaurant_id = restaurant_id
        for existing in group.items:
            if (
                existing.dish_id == dish_id
                and existing.added_by_user_id == actor_user_id
            ):
                new_qty = existing.quantity + quantity
                if new_qty > 20:
                    raise GroupError(
                        "QUANTITY_LIMIT", "Max 20 per dish per participant."
                    )
                existing.quantity = new_qty
                group.version += 1
                return group
        group.items.append(
            GroupItem(
                dish_id=dish_id,
                dish_name=clean_dish,
                unit_price_minor=unit_price_minor,
                quantity=quantity,
                added_by_user_id=actor_user_id,
                added_by_label=clean_label,
            )
        )
        group.version += 1
        return group

    def lock_for_host_checkout(
        self, group_id: str, actor_user_id: str
    ) -> GroupOrderSession:
        group = self._require_group(group_id)
        if actor_user_id != group.host_user_id:
            raise GroupError("HOST_ONLY", "Only the group host may initiate checkout.")
        if not group.items:
            raise GroupError(
                "EMPTY_GROUP_CART", "Add at least one item before checkout."
            )
        group.locked_for_checkout = True
        group.version += 1
        return group

    def _require_group(self, group_id: str) -> GroupOrderSession:
        group = self._groups.get(group_id)
        if group is None:
            raise GroupError("NOT_FOUND", "Group order session not found.")
        return group
