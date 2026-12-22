from datetime import datetime
from typing import cast

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.auth import Identity, owner
from app.config import Settings
from app.db import Clock, Database
from app.errors import DomainError, missing
from app.models import Dish, Restaurant, User
from app.policy import dish_policy, estimate, eta_policy, open_now, price_policy
from app.schemas import (
    NAMED_SPICE_LEVELS,
    DishView,
    FoodDiet,
    Menu,
    RestaurantMatch,
    RestaurantView,
    Search,
    SearchResult,
    Spice,
    allergens_key,
    canonical,
    city_keys,
    minor,
)

Point = tuple[float, float]


def point(latitude: float | None, longitude: float | None) -> Point | None:
    if latitude is None or longitude is None:
        return None
    return latitude, longitude


def destination(session: Session, user: User, restaurant_city: str) -> Point | None:
    cities = city_keys(user.city)
    if restaurant_city not in cities:
        return None
    explicit = point(user.latitude, user.longitude)
    if explicit:
        return explicit
    row = session.execute(
        select(func.avg(Restaurant.latitude), func.avg(Restaurant.longitude)).where(
            Restaurant.city_key.in_(cities),
            Restaurant.latitude.is_not(None),
            Restaurant.longitude.is_not(None),
        )
    ).one()
    if row[0] is None or row[1] is None:
        return None
    return float(row[0]), float(row[1])


def restaurant_view(row: Restaurant, now: datetime) -> RestaurantView:
    return RestaurantView(
        restaurant_id=row.id,
        name=row.name,
        city=row.city,
        cuisine=row.cuisine,
        rating=row.rating,
        available=open_now(row, now),
    )


def dish_view(
    row: Dish, restaurant: Restaurant, now: datetime, target: Point | None, speed: float
) -> DishView:
    return DishView(
        dish_id=row.id,
        name=row.name,
        price_minor=row.price_minor,
        diet=cast(FoodDiet | None, row.diet),
        jain=row.jain,
        allergens=row.allergens,
        spice=cast(Spice | None, row.spice),
        available=row.available is True and open_now(restaurant, now),
        prep_minutes=row.prep_minutes,
        eta_minutes=estimate(
            row.prep_minutes,
            point(restaurant.latitude, restaurant.longitude),
            target,
            speed,
        ),
    )


class Catalogue:
    def __init__(self, db: Database, settings: Settings, clock: Clock):
        self.db, self.settings, self.clock = db, settings, clock

    def search(self, identity: Identity, filters: Search) -> SearchResult:
        with self.db.transaction() as session:
            user = owner(session, identity)
            matches = self._eligible(session, user, filters)
            grouped: dict[str, RestaurantMatch] = {}
            for restaurant, dish in matches:
                match = grouped.get(restaurant.restaurant_id)
                if match is None:
                    match = RestaurantMatch(
                        **restaurant.model_dump(), matching_dishes=[]
                    )
                    grouped[restaurant.restaurant_id] = match
                if len(match.matching_dishes) < 3:
                    match.matching_dishes.append(dish)
            ranked = list(grouped.values())
            end = filters.offset + filters.limit
            return SearchResult(
                restaurants=ranked[filters.offset : end],
                next_offset=end if end < len(ranked) and end <= 1000 else None,
            )

    def _eligible(
        self,
        session: Session,
        user: User,
        filters: Search,
        restaurant_id: str | None = None,
    ) -> list[tuple[RestaurantView, DishView]]:
        now = self.clock()
        city = canonical(filters.city or user.city)
        budget = (
            user.budget_minor
            if filters.max_budget is None
            else min(user.budget_minor, minor(filters.max_budget))
        )
        query = (
            select(Restaurant, Dish)
            .join(Dish, Dish.restaurant_id == Restaurant.id)
            .where(
                Restaurant.city_key.in_(city_keys(city)),
                Restaurant.available.is_not(False),
                Dish.available.is_(True),
                Dish.price_minor <= budget,
                Dish.diet.is_not(None),
            )
        )
        for diet in (user.diet, filters.diet):
            if diet == "jain":
                query = query.where(Dish.diet == "veg", Dish.jain.is_(True))
            elif diet == "veg":
                query = query.where(Dish.diet == "veg")
            elif diet == "eggetarian":
                query = query.where(Dish.diet.in_(("veg", "egg")))
        exclusions = sorted(allergens_key(user.allergens + filters.allergens))
        if exclusions:
            query = query.where(
                Dish.allergens.is_not(None), ~Dish.allergens.overlap(exclusions)
            )
        if restaurant_id:
            query = query.where(Restaurant.id == restaurant_id)
        if filters.cuisine:
            query = query.where(Restaurant.cuisine_key == canonical(filters.cuisine))
        if filters.min_rating is not None:
            query = query.where(Restaurant.rating >= filters.min_rating)
        if filters.spice:
            query = query.where(Dish.spice == filters.spice)
        if filters.max_spice_level is not None:
            level = func.coalesce(
                Dish.spice_level, case(NAMED_SPICE_LEVELS, value=Dish.spice)
            )
            query = query.where(level <= filters.max_spice_level)
        target = destination(session, user, city)
        words = canonical(filters.query or "").split()
        matches: list[tuple[tuple[float, ...], RestaurantView, DishView]] = []
        query = query.order_by(Restaurant.id, Dish.id)
        for restaurant, dish in session.execute(query):
            name = canonical(dish.name)
            terms = f"{name} {canonical(restaurant.name)} {restaurant.cuisine_key}"
            if not all(word in terms for word in words):
                continue
            try:
                dish_policy(user, dish, restaurant, filters, now)
                price_policy(user, dish.price_minor, filters)
                view = dish_view(
                    dish, restaurant, now, target, self.settings.delivery_kmh
                )
                eta_policy(view.eta_minutes, filters)
            except DomainError:
                continue
            relevance = sum(word in name for word in words)
            score = (
                -relevance,
                -(restaurant.rating or 0),
                view.eta_minutes or 9999,
                view.price_minor,
            )
            matches.append((score, restaurant_view(restaurant, now), view))
        matches.sort(
            key=lambda match: (match[0], match[1].restaurant_id, match[2].dish_id)
        )
        return [
            (restaurant_view_, dish_view_)
            for _, restaurant_view_, dish_view_ in matches
        ]

    def menu(self, identity: Identity, restaurant_id: str, filters: Search) -> Menu:
        with self.db.transaction() as session:
            user = owner(session, identity)
            restaurant = session.get(Restaurant, restaurant_id)
            if restaurant is None:
                raise missing("Restaurant")
            matches = self._eligible(session, user, filters, restaurant_id)
            end = filters.offset + filters.limit
            return Menu(
                restaurant=restaurant_view(restaurant, self.clock()),
                dishes=[dish for _, dish in matches[filters.offset : end]],
                next_offset=end if end < len(matches) and end <= 1000 else None,
            )

    def restaurant(self, identity: Identity, restaurant_id: str) -> RestaurantView:
        with self.db.transaction() as session:
            owner(session, identity)
            restaurant = session.get(Restaurant, restaurant_id)
            if restaurant is None:
                raise missing("Restaurant")
            return restaurant_view(restaurant, self.clock())

    def dish(self, identity: Identity, dish_id: str) -> DishView:
        with self.db.transaction() as session:
            user = owner(session, identity)
            row = session.execute(
                select(Dish, Restaurant)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(Dish.id == dish_id)
            ).one_or_none()
            if row is None:
                raise missing("Dish")
            dish, restaurant = row
            return dish_view(
                dish,
                restaurant,
                self.clock(),
                destination(session, user, restaurant.city_key),
                self.settings.delivery_kmh,
            )
