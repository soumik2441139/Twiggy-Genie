from datetime import datetime, time
from math import asin, ceil, cos, radians, sin, sqrt
from zoneinfo import ZoneInfo

from app.errors import DomainError
from app.models import Dish, Restaurant, User
from app.schemas import (
    NAMED_SPICE_LEVELS,
    RECOGNIZED_ALLERGENS,
    UNSPECIFIED_EVAL_BUDGET_MINOR,
    Constraints,
    allergens_key,
    minor,
)

# A narrower request can add constraints without relaxing profile policies.
MAX_CART_LINES = 25
MAX_CART_QUANTITY = 50
MAX_TRANSACTION_MINOR = 2_000_000
HIGH_VALUE_MINOR = 200_000


def open_now(restaurant: Restaurant, now: datetime) -> bool:
    if restaurant.available is False:
        return False
    if restaurant.hours is None:
        return restaurant.available is True
    local = now.astimezone(ZoneInfo(restaurant.timezone))
    day, current = local.weekday(), local.time()
    for entry in restaurant.hours:
        start, end = (
            time.fromisoformat(entry["start"]),
            time.fromisoformat(entry["end"]),
        )
        if start < end and entry["day"] == day and start <= current < end:
            return True
        if start > end and (
            (entry["day"] == day and start <= current)
            or ((entry["day"] + 1) % 7 == day and current < end)
        ):
            return True
    return False


def compatible(dish: Dish, diet: str) -> bool:
    if diet == "jain":
        return dish.diet == "veg" and dish.jain is True
    allowed = {
        "veg": {"veg"},
        "eggetarian": {"veg", "egg"},
        "nonveg": {"veg", "egg", "meat"},
    }
    return dish.diet in allowed[diet]


def dish_policy(
    user: User,
    dish: Dish,
    restaurant: Restaurant,
    constraints: Constraints,
    now: datetime,
) -> None:
    if not open_now(restaurant, now) or dish.available is not True:
        raise DomainError("UNAVAILABLE", "This restaurant or dish is unavailable.")
    if dish.diet is None:
        raise DomainError(
            "DIET_UNKNOWN", "Dietary suitability could not be established."
        )
    if not compatible(dish, user.diet) or (
        constraints.diet and not compatible(dish, constraints.diet)
    ):
        raise DomainError(
            "DIET_CONFLICT",
            "The dish does not meet the applicable dietary requirements.",
        )
    excluded = allergens_key(user.allergens + constraints.allergens)
    if excluded:
        try:
            evidence = None if dish.allergens is None else allergens_key(dish.allergens)
        except ValueError:
            evidence = None
        if evidence is not None and excluded.intersection(evidence):
            raise DomainError(
                "ALLERGEN_CONFLICT", "The dish conflicts with an excluded allergen."
            )
        if (
            evidence is None
            or not evidence <= RECOGNIZED_ALLERGENS
            or not excluded <= RECOGNIZED_ALLERGENS
        ):
            raise DomainError(
                "ALLERGEN_UNKNOWN", "Allergen suitability could not be established."
            )
    if constraints.spice and dish.spice != constraints.spice:
        raise DomainError(
            "SPICE_CONFLICT", "The dish does not meet the requested spice level."
        )

    if constraints.max_spice_level is not None:
        level = dish.spice_level
        if level is None and dish.spice is not None:
            level = NAMED_SPICE_LEVELS.get(dish.spice)
        if level is None:
            raise DomainError(
                "SPICE_UNKNOWN", "The dish has no documented spice level."
            )
        if level > constraints.max_spice_level:
            raise DomainError(
                "SPICE_CONFLICT", "The dish exceeds the requested spice level."
            )


def budget_limit(user: User, constraints: Constraints) -> int:
    profile_cap = (
        MAX_TRANSACTION_MINOR
        if user.evaluation and user.budget_minor == UNSPECIFIED_EVAL_BUDGET_MINOR
        else user.budget_minor
    )
    if constraints.max_budget is None:
        return profile_cap
    return min(profile_cap, minor(constraints.max_budget))


def price_policy(user: User, total: int, constraints: Constraints) -> None:
    if total > MAX_TRANSACTION_MINOR:
        raise DomainError(
            "TRANSACTION_LIMIT", "The transaction exceeds the service limit."
        )
    if total > budget_limit(user, constraints):
        raise DomainError("BUDGET_EXCEEDED", "The total exceeds the applicable budget.")


def eta_policy(
    eta: int | None, constraints: Constraints, *, location_known: bool = True
) -> None:
    if constraints.max_eta_minutes is not None:
        if not location_known:
            raise DomainError(
                "LOCATION_REQUIRED", "A delivery location is needed to check the ETA."
            )
        if eta is None:
            raise DomainError("ETA_UNKNOWN", "Delivery ETA could not be established.")
        if eta > constraints.max_eta_minutes:
            raise DomainError(
                "ETA_EXCEEDED", "Delivery ETA exceeds the requested time."
            )


def estimate(
    prep: int | None,
    origin: tuple[float, float] | None,
    destination: tuple[float, float] | None,
    speed: float,
) -> int | None:
    if prep is None or origin is None or destination is None:
        return None
    lat1, lon1, lat2, lon2 = (radians(value) for value in (*origin, *destination))
    a = (
        sin((lat2 - lat1) / 2) ** 2
        + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    )
    distance_km = 2 * 6371.0088 * asin(sqrt(min(1, max(0, a))))
    return prep + ceil(distance_km * 60 / speed)
