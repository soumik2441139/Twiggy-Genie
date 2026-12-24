"""Group ordering coordinator with MCP-authoritative pricing and pluggable persistence.

NOTE: Production PostgreSQL persistence requires owner approval of Alembic migration
0004_group_orders (documented in .internal/GROUP_ORDER_PROPOSAL.md). Do NOT use
InMemoryGroupOrderRepository for production deployment.
"""

from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from typing import Any, Protocol

from pydantic import Field

from genie.mcp_client import GenieMCPClient
from genie.resilience import sanitize_untrusted_text
from genie.schemas import Schema, ToolCall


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


class GroupOrderRepository(Protocol):
    """Persistence contract to be backed by PostgreSQL migration 0004 once approved."""

    def save(self, session: GroupOrderSession) -> None: ...
    def get(self, group_id: str) -> GroupOrderSession | None: ...
    def get_by_token(self, invite_token: str) -> GroupOrderSession | None: ...


class InMemoryGroupOrderRepository:
    """Offline test-only repository. Not permitted for production persistence."""

    def __init__(self) -> None:
        self._groups: dict[str, GroupOrderSession] = {}
        self._by_token: dict[str, str] = {}

    def save(self, session: GroupOrderSession) -> None:
        self._groups[session.group_id] = session
        self._by_token[session.invite_token] = session.group_id

    def get(self, group_id: str) -> GroupOrderSession | None:
        return self._groups.get(group_id)

    def get_by_token(self, invite_token: str) -> GroupOrderSession | None:
        gid = self._by_token.get(invite_token)
        return self._groups.get(gid) if gid is not None else None


class GroupOrderCoordinator:
    """Enforces group isolation, optimistic concurrency, MCP-verified pricing, and host-only checkout."""

    def __init__(self, repo: GroupOrderRepository) -> None:
        self.repo = repo

    def create_group(
        self,
        *,
        host_user_id: str,
        budget_minor: int | None = None,
        invite_ttl_minutes: int = 60,
    ) -> GroupOrderSession:
        session = GroupOrderSession(
            group_id=f"grp_{token_urlsafe(9)}",
            host_user_id=host_user_id,
            invite_token=token_urlsafe(24),
            invite_expires_at=datetime.now(UTC) + timedelta(minutes=invite_ttl_minutes),
            budget_minor=budget_minor,
            participant_ids=[host_user_id],
        )
        self.repo.save(session)
        return session

    def join_with_token(
        self, invite_token: str, user_id: str, *, now: datetime | None = None
    ) -> GroupOrderSession:
        group = self.repo.get_by_token(invite_token)
        if group is None:
            raise GroupError("INVITE_INVALID", "Group invitation token is invalid.")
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
            self.repo.save(group)
        return group

    def revoke_invite(self, group_id: str, actor_user_id: str) -> None:
        group = self._require_group(group_id)
        if actor_user_id != group.host_user_id:
            raise GroupError("HOST_ONLY", "Only the host can revoke the invite link.")
        group.invite_revoked = True
        self.repo.save(group)

    async def add_verified_item(
        self,
        *,
        group_id: str,
        actor_user_id: str,
        actor_label: str,
        expected_version: int,
        restaurant_id: str,
        dish_id: str,
        quantity: int,
        participant_mcp: GenieMCPClient,
    ) -> GroupOrderSession:
        """Resolve dish name, availability, diet/allergen eligibility, and price strictly via MCP.

        Never accepts participant-supplied dish names or prices as authoritative.
        """
        if not 1 <= quantity <= 20:
            raise GroupError("QUANTITY_LIMIT", "Quantity must be between 1 and 20.")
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

        # Authoritative MCP menu lookup validates restaurant availability and participant constraints.
        matched_dish = await self._lookup_dish_via_mcp(
            participant_mcp, restaurant_id=restaurant_id, dish_id=dish_id
        )
        if matched_dish is None:
            raise GroupError(
                "DISH_INELIGIBLE",
                "Dish is unavailable or incompatible with your dietary/allergen profile.",
            )

        unit_price_minor = int(matched_dish["price_minor"])
        dish_name = sanitize_untrusted_text(str(matched_dish["name"]), max_chars=120)
        projected_total = group.total_minor + unit_price_minor * quantity
        if group.budget_minor is not None and projected_total > group.budget_minor:
            raise GroupError(
                "GROUP_BUDGET_EXCEEDED", "Adding this item exceeds the group budget."
            )

        clean_label = sanitize_untrusted_text(actor_label, max_chars=40)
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
                existing.unit_price_minor = unit_price_minor
                group.version += 1
                self.repo.save(group)
                return group

        group.items.append(
            GroupItem(
                dish_id=dish_id,
                dish_name=dish_name,
                unit_price_minor=unit_price_minor,
                quantity=quantity,
                added_by_user_id=actor_user_id,
                added_by_label=clean_label,
            )
        )
        group.version += 1
        self.repo.save(group)
        return group

    async def lock_and_preview_for_host(
        self,
        *,
        group_id: str,
        actor_user_id: str,
        host_mcp: GenieMCPClient,
    ) -> dict[str, Any]:
        """Host-only lock: materialize group items into host MCP cart and return authoritative preview."""
        group = self._require_group(group_id)
        if actor_user_id != group.host_user_id:
            raise GroupError("HOST_ONLY", "Only the group host may initiate checkout.")
        if not group.items:
            raise GroupError(
                "EMPTY_GROUP_CART", "Add at least one item before checkout."
            )
        group.locked_for_checkout = True
        group.version += 1
        self.repo.save(group)

        # Aggregate quantities per dish_id and populate host's authoritative MCP cart.
        totals_by_dish: dict[str, int] = {}
        for item in group.items:
            totals_by_dish[item.dish_id] = (
                totals_by_dish.get(item.dish_id, 0) + item.quantity
            )

        clear_res, _ = await host_mcp.execute_one(
            ToolCall(
                call_id="grp_clear",
                name="add_to_cart",
                arguments={"operation": "clear"},
            )
        )
        if clear_res.is_error:
            raise GroupError(
                "HOST_CART_FAILED", "Could not clear host cart for group checkout."
            )

        for idx, (dish_id, qty) in enumerate(sorted(totals_by_dish.items())):
            add_res, _ = await host_mcp.execute_one(
                ToolCall(
                    call_id=f"grp_add_{idx}",
                    name="add_to_cart",
                    arguments={"operation": "add", "dish_id": dish_id, "quantity": qty},
                )
            )
            if add_res.is_error:
                err = add_res.payload.get("error") or {}
                raise GroupError(
                    str(err.get("code") or "HOST_CART_FAILED"),
                    str(err.get("message") or "Host policy rejected group item."),
                )

        prev_res, _ = await host_mcp.execute_one(
            ToolCall(call_id="grp_preview", name="preview_order", arguments={})
        )
        if prev_res.is_error:
            err = prev_res.payload.get("error") or {}
            raise GroupError(
                str(err.get("code") or "PREVIEW_FAILED"),
                str(err.get("message") or "Group preview validation failed."),
            )
        return dict(prev_res.payload.get("data") or {})

    async def _lookup_dish_via_mcp(
        self, mcp_client: GenieMCPClient, *, restaurant_id: str, dish_id: str
    ) -> dict[str, Any] | None:
        offset = 0
        for page in range(5):
            res, _ = await mcp_client.execute_one(
                ToolCall(
                    call_id=f"grp_menu_{page}",
                    name="get_menu",
                    arguments={
                        "restaurant_id": restaurant_id,
                        "limit": 20,
                        "offset": offset,
                    },
                )
            )
            if res.is_error:
                return None
            data = res.payload.get("data") or {}
            for dish in data.get("dishes") or []:
                if dish.get("dish_id") == dish_id and dish.get("available", False):
                    return dict(dish)
            next_offset = data.get("next_offset")
            if next_offset is None:
                return None
            offset = int(next_offset)
        return None

    def _require_group(self, group_id: str) -> GroupOrderSession:
        group = self.repo.get(group_id)
        if group is None:
            raise GroupError("NOT_FOUND", "Group order session not found.")
        return group
