from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.db import utcnow


def new_id() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "diet IN ('veg','jain','eggetarian','nonveg')", name="user_diet"
        ),
        CheckConstraint(
            "budget_minor >= 0 AND version >= 1", name="user_profile_bounds"
        ),
        CheckConstraint(
            "(latitude IS NULL) = (longitude IS NULL)", name="user_location_pair"
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    evaluation: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    city: Mapped[str] = mapped_column(String(80))
    diet: Mapped[str] = mapped_column(String(12))
    allergens: Mapped[list[str]] = mapped_column(ARRAY(String(50)))
    budget_minor: Mapped[int] = mapped_column(Integer)
    address: Mapped[str | None] = mapped_column(String(320))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    version: Mapped[int] = mapped_column(Integer, default=1)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    access_digest: Mapped[str] = mapped_column(String(64), unique=True)
    refresh_digest: Mapped[str | None] = mapped_column(String(64), unique=True)
    access_expires: Mapped[datetime] = mapped_column(index=True)
    refresh_expires: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class GenieSession(Base):
    __tablename__ = "genie_sessions"
    __table_args__ = (
        CheckConstraint(
            "state_version >= 1 AND schema_version >= 1 AND profile_version >= 1",
            name="genie_session_versions",
        ),
        CheckConstraint(
            "pg_column_size(state_json) <= 131072",
            name="genie_session_state_size",
        ),
    )
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    state_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    state_version: Mapped[int] = mapped_column(Integer, default=1)
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    profile_version: Mapped[int] = mapped_column(Integer, default=1)
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(index=True)


class GroupOrder(Base):
    __tablename__ = "group_orders"
    __table_args__ = (
        CheckConstraint("version >= 1", name="group_order_version"),
        CheckConstraint(
            "budget_minor IS NULL OR budget_minor >= 0", name="group_order_budget"
        ),
        CheckConstraint(
            "status IN ('OPEN','LOCKED','ORDERED','CANCELLED','EXPIRED')",
            name="group_order_status",
        ),
        Index("ix_group_orders_host_created", "host_user_id", "created_at"),
        Index("ix_group_orders_expires", "invite_expires_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    host_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE")
    )
    restaurant_id: Mapped[str | None] = mapped_column(
        String(80), ForeignKey("restaurants.id")
    )
    invite_digest: Mapped[str] = mapped_column(String(64), unique=True)
    invite_expires_at: Mapped[datetime] = mapped_column()
    invite_revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    budget_minor: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="OPEN")
    confirmation_digest: Mapped[str | None] = mapped_column(String(64))
    order_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("orders.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)


class GroupOrderMember(Base):
    __tablename__ = "group_order_members"
    __table_args__ = (Index("ix_group_order_members_user", "user_id"),)
    group_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("group_orders.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    display_label: Mapped[str] = mapped_column(String(64))
    joined_at: Mapped[datetime] = mapped_column(default=utcnow)


class GroupOrderItem(Base):
    __tablename__ = "group_order_items"
    __table_args__ = (
        CheckConstraint("quantity BETWEEN 1 AND 20", name="group_item_quantity"),
        UniqueConstraint("group_id", "user_id", "dish_id", name="uq_group_member_dish"),
        Index("ix_group_order_items_group", "group_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    group_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("group_orders.id", ondelete="CASCADE")
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE")
    )
    dish_id: Mapped[str] = mapped_column(String(80), ForeignKey("dishes.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    added_at: Mapped[datetime] = mapped_column(default=utcnow)


class RateBucket(Base):
    __tablename__ = "rate_buckets"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    minute: Mapped[int] = mapped_column(BigInteger, primary_key=True, index=True)
    count: Mapped[int] = mapped_column(Integer)


class IngestionRun(Base):
    __tablename__ = "dataset_ingestion_runs"
    checksum: Mapped[str] = mapped_column(String(64), primary_key=True)
    source: Mapped[str] = mapped_column(String(80))
    version: Mapped[str] = mapped_column(String(80))
    imported_at: Mapped[datetime] = mapped_column(default=utcnow)
    restaurant_count: Mapped[int]
    dish_count: Mapped[int]


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 0 AND 5", name="restaurant_rating"),
        CheckConstraint(
            "(latitude IS NULL) = (longitude IS NULL)", name="restaurant_location_pair"
        ),
        CheckConstraint("price_band BETWEEN 1 AND 4", name="restaurant_price_band"),
        Index("restaurant_city_cuisine", "city_key", "cuisine_key"),
    )
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(140))
    city: Mapped[str] = mapped_column(String(80))
    city_key: Mapped[str] = mapped_column(String(96))
    cuisine: Mapped[str] = mapped_column(String(80))
    cuisine_key: Mapped[str] = mapped_column(String(96))
    rating: Mapped[float | None] = mapped_column(Float)
    price_band: Mapped[int | None]
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    available: Mapped[bool | None] = mapped_column(Boolean)
    timezone: Mapped[str] = mapped_column(String(64))
    hours: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    description: Mapped[str | None] = mapped_column(Text)
    suspicious: Mapped[bool] = mapped_column(Boolean, default=False)
    checksum: Mapped[str] = mapped_column(ForeignKey("dataset_ingestion_runs.checksum"))


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint("price_minor BETWEEN 1 AND 100000000", name="dish_price"),
        CheckConstraint("prep_minutes BETWEEN 1 AND 240", name="dish_prep"),
        CheckConstraint("diet IN ('veg','egg','meat')", name="dish_diet"),
        CheckConstraint("spice IN ('mild','medium','hot')", name="dish_spice"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="dish_rating"),
        CheckConstraint("spice_level BETWEEN 0 AND 5", name="dish_spice_level"),
        Index("dish_restaurant_price", "restaurant_id", "price_minor"),
    )
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    name: Mapped[str] = mapped_column(String(140))
    price_minor: Mapped[int]
    prep_minutes: Mapped[int | None]
    diet: Mapped[str | None] = mapped_column(String(12))
    jain: Mapped[bool | None] = mapped_column(Boolean)
    allergens: Mapped[list[str] | None] = mapped_column(ARRAY(String(50)))
    spice: Mapped[str | None] = mapped_column(String(8))
    spice_level: Mapped[int | None]
    rating: Mapped[float | None] = mapped_column(Float)
    available: Mapped[bool | None] = mapped_column(Boolean)
    checksum: Mapped[str] = mapped_column(ForeignKey("dataset_ingestion_runs.checksum"))


class Cart(Base):
    __tablename__ = "carts"
    __table_args__ = (CheckConstraint("version >= 1", name="cart_version"),)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[str] = mapped_column(String(36), unique=True, default=new_id)
    version: Mapped[int] = mapped_column(Integer, default=1)
    constraints: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        CheckConstraint("quantity BETWEEN 1 AND 20", name="cart_item_quantity"),
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("carts.user_id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]


class Confirmation(Base):
    __tablename__ = "order_confirmations"
    __table_args__ = (
        CheckConstraint("total_minor > 0", name="confirmation_total"),
        Index("confirmation_owner_expiry", "user_id", "expires_at"),
        Index(
            "confirmation_due",
            "expires_at",
            postgresql_where="consumed_at IS NULL AND expired_event_at IS NULL",
        ),
    )
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("carts.user_id", ondelete="CASCADE")
    )
    cart_id: Mapped[str] = mapped_column(String(36))
    cart_version: Mapped[int]
    profile_version: Mapped[int]
    snapshot_digest: Mapped[str] = mapped_column(String(64))
    total_minor: Mapped[int]
    issued_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    needs_approval: Mapped[bool]
    approved_at: Mapped[datetime | None]
    consumed_at: Mapped[datetime | None]
    expired_event_at: Mapped[datetime | None]


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("total_minor > 0", name="order_total"),
        CheckConstraint(
            "status IN ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED','CANCELLED')",
            name="order_status",
        ),
        UniqueConstraint("user_id", "idempotency_key", name="order_user_idempotency"),
        Index("order_owner_created", "user_id", "created_at"),
        Index(
            "order_due",
            "next_transition_at",
            postgresql_where="next_transition_at IS NOT NULL",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    confirmation_digest: Mapped[str] = mapped_column(
        ForeignKey("order_confirmations.digest", ondelete="CASCADE"),
        unique=True,
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    restaurant_name: Mapped[str] = mapped_column(String(140))
    status: Mapped[str] = mapped_column(String(20))
    total_minor: Mapped[int]
    eta_minutes: Mapped[int | None]
    created_at: Mapped[datetime]
    next_transition_at: Mapped[datetime | None]


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint(
            "quantity BETWEEN 1 AND 20 AND unit_price_minor > 0",
            name="order_item_bounds",
        ),
    )
    order_id: Mapped[str] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(140))
    quantity: Mapped[int]
    unit_price_minor: Mapped[int]
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB)


class OrderHistory(Base):
    __tablename__ = "order_status_history"
    order_id: Mapped[str] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(20), primary_key=True)
    at: Mapped[datetime]


class Event(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (Index("event_owner_cursor", "user_id", "sequence"),)
    sequence: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    id: Mapped[str] = mapped_column(String(36), unique=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    resource_id: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(32))
    version: Mapped[int] = mapped_column(Integer, default=1)
    at: Mapped[datetime]
    correlation_id: Mapped[str | None] = mapped_column(String(36))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
