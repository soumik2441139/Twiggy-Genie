from datetime import datetime
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth import Identity, owner
from app.catalogue import destination, dish_view, point, restaurant_view
from app.config import Settings
from app.db import Clock, Database
from app.errors import DomainError, missing
from app.models import Cart, CartItem, Dish, Restaurant, User
from app.policy import (
    MAX_CART_LINES,
    MAX_CART_QUANTITY,
    dish_policy,
    estimate,
    eta_policy,
    price_policy,
)
from app.schemas import (
    CartLine,
    CartView,
    Constraints,
    Mutation,
    Problem,
    allergens_key,
    city_keys,
)
from app.telemetry import event


def cart_state(session: Session, user: User) -> tuple[Cart, dict[str, int]]:
    cart = session.get(Cart, user.id)
    assert cart is not None
    items = dict(
        session.execute(
            select(CartItem.dish_id, CartItem.quantity).where(
                CartItem.user_id == user.id
            )
        )
        .tuples()
        .all()
    )
    return cart, items


def combine_constraints(current: Constraints, new: Constraints | None) -> Constraints:
    if new is None:
        return current
    if current.diet and new.diet and new.diet != current.diet:
        raise DomainError(
            "CONSTRAINT_CONFLICT",
            "Clear the cart before replacing a dietary constraint.",
        )

    def tighter[T: (int, Decimal)](a: T | None, b: T | None) -> T | None:
        values = [value for value in (a, b) if value is not None]
        return min(values) if values else None

    allergens = sorted(allergens_key(current.allergens + new.allergens))
    if len(allergens) > 20:
        raise DomainError(
            "CONSTRAINT_LIMIT",
            "The cart exceeds the supported allergen constraint count.",
        )

    return Constraints(
        diet=new.diet or current.diet,
        allergens=allergens,
        max_budget=tighter(current.max_budget, new.max_budget),
        max_eta_minutes=tighter(current.max_eta_minutes, new.max_eta_minutes),
        spice=new.spice or current.spice,
        max_spice_level=tighter(current.max_spice_level, new.max_spice_level),
    )


class Carts:
    def __init__(self, db: Database, settings: Settings, clock: Clock):
        self.db, self.settings, self.clock = db, settings, clock

    def snapshot(
        self,
        session: Session,
        user: User,
        cart: Cart,
        items: dict[str, int],
        constraints: Constraints,
        now: datetime,
        *,
        enforce: bool,
        lock_catalogue: bool = False,
    ) -> CartView:
        if not items:
            return CartView(
                cart_id=cart.id,
                version=cart.version,
                restaurant=None,
                items=[],
                subtotal_minor=0,
                total_minor=0,
                eta_minutes=None,
                constraints=constraints,
            )
        if len(items) > MAX_CART_LINES or sum(items.values()) > MAX_CART_QUANTITY:
            raise DomainError("CART_LIMIT", "The cart exceeds the item limit.")
        if any(not 1 <= quantity <= 20 for quantity in items.values()):
            raise DomainError(
                "QUANTITY_LIMIT", "The line quantity must be between 1 and 20."
            )
        dish_query = select(Dish).where(Dish.id.in_(sorted(items))).order_by(Dish.id)
        restaurants = set(
            session.scalars(
                select(Dish.restaurant_id).where(Dish.id.in_(sorted(items)))
            )
        )
        if len(restaurants) > 1:
            raise DomainError(
                "RESTAURANT_CONFLICT",
                "The cart can contain dishes from one restaurant.",
            )
        if not restaurants:
            raise missing("Dish")
        restaurant = session.get(
            Restaurant,
            restaurants.pop(),
            with_for_update={"read": True} if lock_catalogue else None,
        )
        if restaurant is None:
            raise missing("Restaurant")
        if lock_catalogue:
            dish_query = dish_query.with_for_update(read=True)
        dishes = list(session.scalars(dish_query))
        if len(dishes) != len(items):
            raise missing("Dish")
        if any(dish.restaurant_id != restaurant.id for dish in dishes):
            raise DomainError(
                "CATALOGUE_CHANGED",
                "Dish availability changed. Review the cart again.",
                retryable=True,
            )
        target = destination(
            session, user, restaurant.city_key, catalogue_checksum=restaurant.checksum
        )
        now = self.clock() if lock_catalogue else now
        eta = None
        prep_values = [
            dish.prep_minutes for dish in dishes if dish.prep_minutes is not None
        ]
        if len(prep_values) == len(dishes):
            eta = estimate(
                max(prep_values),
                point(restaurant.latitude, restaurant.longitude),
                target,
                self.settings.delivery_kmh,
            )
        lines: list[CartLine] = []
        warnings: list[Problem] = []

        def handle(error: DomainError) -> None:
            if enforce:
                raise error
            problem = error.problem
            if all(warning.code != problem.code for warning in warnings):
                warnings.append(problem)

        if restaurant.city_key not in city_keys(user.city):
            handle(
                DomainError(
                    "CITY_CONFLICT", "The restaurant is outside the profile city."
                )
            )
        for dish in dishes:
            try:
                dish_policy(user, dish, restaurant, constraints, now)
            except DomainError as error:
                handle(error)
            view = dish_view(dish, restaurant, now, target, self.settings.delivery_kmh)
            lines.append(
                CartLine(
                    **view.model_dump(),
                    quantity=items[dish.id],
                    line_total_minor=dish.price_minor * items[dish.id],
                )
            )
        total = sum(line.line_total_minor for line in lines)
        try:
            price_policy(user, total, constraints)
            eta_policy(eta, constraints, location_known=target is not None)
        except DomainError as error:
            handle(error)
        return CartView(
            cart_id=cart.id,
            version=cart.version,
            restaurant=restaurant_view(restaurant, now),
            items=lines,
            subtotal_minor=total,
            total_minor=total,
            eta_minutes=eta,
            constraints=constraints,
            warnings=warnings,
        )

    def view(self, identity: Identity) -> CartView:
        with self.db.transaction() as session:
            user = owner(session, identity, lock=True)
            cart, items = cart_state(session, user)
            return self.snapshot(
                session,
                user,
                cart,
                items,
                Constraints.model_validate(cart.constraints),
                self.clock(),
                enforce=False,
            )

    def mutate(self, identity: Identity, command: Mutation) -> CartView:
        try:
            with self.db.transaction() as session:
                user = owner(session, identity, lock=True)
                cart, items = cart_state(session, user)
                if (
                    command.expected_version is not None
                    and command.expected_version != cart.version
                ):
                    raise DomainError(
                        "CART_CHANGED",
                        "The cart version changed. Read the cart and retry.",
                    )
                constraints = combine_constraints(
                    Constraints.model_validate(cart.constraints), command.constraints
                )
                op, dish_id = command.operation, command.dish_id
                if op == "clear":
                    items.clear()
                    constraints = Constraints()
                if dish_id is not None:
                    if op == "add":
                        items[dish_id] = items.get(dish_id, 0) + (command.quantity or 1)
                    elif dish_id not in items:
                        raise missing("Cart item")
                    elif op == "set":
                        assert command.quantity is not None
                        items[dish_id] = command.quantity
                    elif op == "remove":
                        items.pop(dish_id)
                    elif op == "replace":
                        quantity = items.pop(dish_id)
                        target = command.replace_dish_id
                        assert target is not None
                        items[target] = items.get(target, 0) + (
                            command.quantity or quantity
                        )
                cart.version += 1
                now = self.clock()
                result = self.snapshot(
                    session,
                    user,
                    cart,
                    items,
                    constraints,
                    now,
                    enforce=True,
                    lock_catalogue=True,
                )
                cart.constraints = constraints.model_dump(mode="json")
                session.execute(delete(CartItem).where(CartItem.user_id == user.id))
                session.add_all(
                    [
                        CartItem(user_id=user.id, dish_id=key, quantity=value)
                        for key, value in items.items()
                    ]
                )
                event(
                    session,
                    user.id,
                    cart.id,
                    "CART_UPDATED",
                    now,
                    {"version": cart.version},
                )
                return result
        except DomainError as error:
            with self.db.transaction() as session:
                user = owner(session, identity, lock=True)
                persisted = session.get(Cart, user.id)
                if persisted is not None:
                    event(
                        session,
                        user.id,
                        persisted.id,
                        "CART_VALIDATION_FAILED",
                        self.clock(),
                        {"code": error.problem.code},
                    )
            raise
