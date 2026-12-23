from collections.abc import Iterator
from datetime import datetime
from heapq import nsmallest
from typing import cast

from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.orm import Session

from app.auth import Identity, owner
from app.catalogue_names import name_key, sql_name_key, suggestion_score
from app.config import Settings
from app.db import Clock, Database
from app.errors import DomainError, missing
from app.models import Dish, Restaurant, User
from app.policy import (
    budget_limit,
    dish_policy,
    estimate,
    eta_policy,
    open_now,
    price_policy,
)
from app.schemas import (
    NAMED_SPICE_LEVELS,
    Alternatives,
    Discovery,
    DishOption,
    DishView,
    FoodDiet,
    Menu,
    Problem,
    RestaurantMatch,
    RestaurantView,
    Search,
    SearchResult,
    Selection,
    Spice,
    allergens_key,
    canonical,
    city_keys,
)

Point = tuple[float, float]
RankedDish = tuple[tuple[float, ...], RestaurantView, DishView]
NAME_SUGGESTION_LIMIT = 5
FUZZY_CANDIDATE_LIMIT = 80
MAX_CENTROID_CACHE = 32
_CENTROID_CACHE: dict[tuple[str, tuple[str, ...]], Point | None] = {}


def clear_centroid_cache() -> None:
    _CENTROID_CACHE.clear()


def rank_key(match: RankedDish) -> tuple[tuple[float, ...], str, str]:
    score, restaurant, dish = match
    return score, restaurant.restaurant_id, dish.dish_id


def outside_delivery_location() -> Selection:
    return Selection(
        status="out_of_location",
        reasons=[
            Problem(
                code="CITY_CONFLICT",
                message="The requested city is outside the delivery location.",
            )
        ],
    )


def point(latitude: float | None, longitude: float | None) -> Point | None:
    if latitude is None or longitude is None:
        return None
    return latitude, longitude


def destination(
    session: Session,
    user: User,
    restaurant_city: str,
    *,
    catalogue_checksum: str | None = None,
) -> Point | None:
    cities = city_keys(user.city)
    if restaurant_city not in cities:
        return None
    explicit = point(user.latitude, user.longitude)
    if explicit:
        return explicit
    cache_key = (catalogue_checksum, cities) if catalogue_checksum is not None else None
    if cache_key is not None and cache_key in _CENTROID_CACHE:
        return _CENTROID_CACHE[cache_key]
    row = session.execute(
        select(func.avg(Restaurant.latitude), func.avg(Restaurant.longitude)).where(
            Restaurant.city_key.in_(cities),
            Restaurant.latitude.is_not(None),
            Restaurant.longitude.is_not(None),
        )
    ).one()
    result = (
        None if row[0] is None or row[1] is None else (float(row[0]), float(row[1]))
    )
    if cache_key is not None:
        if len(_CENTROID_CACHE) >= MAX_CENTROID_CACHE:
            _CENTROID_CACHE.clear()
        _CENTROID_CACHE[cache_key] = result
    return result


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
        spice_level=row.spice_level,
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
            now = self.clock()
            city = canonical(filters.city or user.city)
            if filters.dish_name and not set(city_keys(city)).intersection(
                city_keys(user.city)
            ):
                return SearchResult(
                    restaurants=[],
                    dish_resolution=outside_delivery_location(),
                )
            restaurant, resolution = self._resolve_restaurant(
                session, user, filters, now
            )
            if resolution is not None and restaurant is None:
                return SearchResult(restaurants=[], restaurant_resolution=resolution)
            restaurant_id = restaurant.id if restaurant is not None else None
            rejected: dict[str, Problem] = {}
            target = destination(
                session,
                user,
                city,
                catalogue_checksum=restaurant.checksum
                if restaurant is not None
                else None,
            )
            grouped: dict[str, list[RankedDish]] = {}
            for match in self._ranked(
                session, user, filters, target, now, restaurant_id, rejected
            ):
                best = grouped.setdefault(match[1].restaurant_id, [])
                best[:] = nsmallest(3, [*best, match], key=rank_key)
            end = filters.offset + filters.limit
            page = nsmallest(
                end + 1, grouped.values(), key=lambda group: rank_key(group[0])
            )
            results = [
                RestaurantMatch(
                    **group[0][1].model_dump(),
                    matching_dishes=[dish for _, _, dish in group],
                )
                for group in page[filters.offset : end]
            ]
            discovery = self._dish_discovery(
                session,
                user,
                filters,
                target,
                now,
                restaurant_id,
                sum(len(group) for group in grouped.values()),
                rejected,
            )
            return SearchResult(
                restaurants=results,
                next_offset=end if end < len(page) and end <= 1000 else None,
                restaurant_resolution=resolution,
                dish_resolution=discovery.dish_resolution,
                alternatives=discovery.alternatives,
            )

    def _resolve_restaurant(
        self, session: Session, user: User, filters: Search, now: datetime
    ) -> tuple[Restaurant | None, Selection | None]:
        if filters.restaurant_name is None:
            return None, None
        requested = name_key(filters.restaurant_name)
        city = city_keys(filters.city or user.city)
        normalized = sql_name_key(Restaurant.name)
        base = select(Restaurant).order_by(Restaurant.id)
        local = base.where(Restaurant.city_key.in_(city))
        if not requested:
            return None, Selection(
                status="not_found",
                reasons=[
                    Problem(code="NOT_FOUND", message="A restaurant name is required.")
                ],
            )
        exact = base.where(normalized == requested)
        matches = list(
            session.scalars(
                exact.where(Restaurant.city_key.in_(city)).limit(NAME_SUGGESTION_LIMIT)
            )
        )
        if not set(city).intersection(city_keys(user.city)) or not matches:
            elsewhere = list(session.scalars(exact.limit(NAME_SUGGESTION_LIMIT)))
            if elsewhere:
                return None, Selection(
                    status="out_of_location",
                    reasons=[
                        Problem(
                            code="CITY_CONFLICT",
                            message="The restaurant is outside the delivery location.",
                        )
                    ],
                    candidates=[restaurant_view(row, now) for row in elsewhere],
                )
        if len(matches) == 1:
            row = matches[0]
            if open_now(row, now):
                return row, Selection(
                    status="matched", candidates=[restaurant_view(row, now)]
                )
            return None, Selection(
                status="unavailable",
                reasons=[
                    Problem(
                        code="RESTAURANT_CLOSED",
                        message="The requested restaurant is closed.",
                    )
                ],
                candidates=[restaurant_view(row, now)],
            )
        if len(matches) > 1:
            return None, Selection(
                status="ambiguous",
                reasons=[
                    Problem(
                        code="AMBIGUOUS_SELECTION",
                        message="Multiple restaurants have this name.",
                    )
                ],
                candidates=[restaurant_view(row, now) for row in matches],
            )

        # Keep the shortlist city-scoped and bounded before Python similarity scoring.
        hints = [word[:3] for word in requested.split() if len(word) >= 3][:4]
        suggestions = []
        if hints and set(city).intersection(city_keys(user.city)):
            shortlist = local.where(
                or_(*(normalized.contains(hint, autoescape=True) for hint in hints))
            ).limit(FUZZY_CANDIDATE_LIMIT)
            for row in session.scalars(shortlist):
                score = suggestion_score(requested, name_key(row.name))
                if score:
                    suggestions.append((-score, not open_now(row, now), row.id, row))
        best = nsmallest(NAME_SUGGESTION_LIMIT, suggestions, key=lambda item: item[:3])
        return None, Selection(
            status="ambiguous" if best else "not_found",
            reasons=[
                Problem(
                    code="AMBIGUOUS_SELECTION" if best else "NOT_FOUND",
                    message="Confirm a suggested restaurant."
                    if best
                    else "No matching restaurant was found.",
                )
            ],
            candidates=[restaurant_view(row, now) for _, _, _, row in best],
        )

    def _ranked(
        self,
        session: Session,
        user: User,
        filters: Search,
        target: Point | None,
        now: datetime,
        restaurant_id: str | None,
        rejected: dict[str, Problem],
        *,
        alternatives: bool = False,
    ) -> Iterator[RankedDish]:
        city = city_keys(filters.city or user.city)
        requested_dish = name_key(filters.dish_name or "")
        exact = filters.dish_name is not None and not alternatives
        query = (
            select(Restaurant, Dish)
            .join(Dish, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.city_key.in_(city))
        )
        if restaurant_id is not None:
            query = query.where(Restaurant.id == restaurant_id)
        if exact:
            if not requested_dish:
                return
            # Diagnose exact hits even when their availability or constraints fail.
            query = query.where(sql_name_key(Dish.name) == requested_dish)
        else:
            query = self._prefilter(query, user, filters)
            if alternatives:
                query = query.where(sql_name_key(Dish.name) != requested_dish)
        words = canonical(filters.query or "").split()
        requested_words = set(requested_dish.split())
        for restaurant, dish in session.execute(query.execution_options(yield_per=100)):
            name = canonical(dish.name)
            terms = f"{name} {canonical(restaurant.name)} {restaurant.cuisine_key}"
            if not exact and not all(word in terms for word in words):
                continue
            try:
                if exact and not open_now(restaurant, now):
                    raise DomainError(
                        "RESTAURANT_CLOSED",
                        "The restaurant serving this dish is closed.",
                    )
                dish_policy(user, dish, restaurant, filters, now)
                price_policy(user, dish.price_minor * filters.quantity, filters)
                if exact and (
                    (
                        filters.cuisine
                        and restaurant.cuisine_key != canonical(filters.cuisine)
                    )
                    or (
                        filters.min_rating is not None
                        and (
                            restaurant.rating is None
                            or restaurant.rating < filters.min_rating
                        )
                    )
                    or not all(word in terms for word in words)
                ):
                    raise DomainError(
                        "FILTER_CONFLICT",
                        "The dish does not meet the requested catalogue filters.",
                    )
                view = dish_view(
                    dish, restaurant, now, target, self.settings.delivery_kmh
                )
                eta_policy(view.eta_minutes, filters, location_known=target is not None)
            except DomainError as exc:
                if exact:
                    rejected.setdefault(exc.problem.code, exc.problem)
                continue
            if alternatives:
                score = (
                    -len(requested_words.intersection(name_key(dish.name).split())),
                    view.eta_minutes or 9999,
                    -(
                        dish.rating
                        if dish.rating is not None
                        else restaurant.rating or 0
                    ),
                    view.price_minor,
                )
            else:
                score = (
                    -sum(word in name for word in words),
                    -(restaurant.rating or 0),
                    view.eta_minutes or 9999,
                    view.price_minor,
                )
            yield score, restaurant_view(restaurant, now), view

    @staticmethod
    def _prefilter(
        query: Select[tuple[Restaurant, Dish]], user: User, filters: Search
    ) -> Select[tuple[Restaurant, Dish]]:
        query = query.where(
            Restaurant.available.is_not(False),
            Dish.available.is_(True),
            Dish.price_minor <= budget_limit(user, filters) // filters.quantity,
            Dish.diet.is_not(None),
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
        return query

    def _dish_discovery(
        self,
        session: Session,
        user: User,
        filters: Search,
        target: Point | None,
        now: datetime,
        restaurant_id: str | None,
        matches: int,
        rejected: dict[str, Problem],
    ) -> Discovery:
        if filters.dish_name is None:
            return Discovery()
        if matches == 1:
            return Discovery(dish_resolution=Selection(status="matched"))
        if matches > 1:
            return Discovery(
                dish_resolution=Selection(
                    status="ambiguous",
                    reasons=[
                        Problem(
                            code="AMBIGUOUS_SELECTION",
                            message="Multiple eligible dishes have this name.",
                        )
                    ],
                )
            )
        elsewhere = False
        if not rejected and restaurant_id is None:
            elsewhere = (
                session.scalar(
                    select(Dish.id)
                    .where(sql_name_key(Dish.name) == name_key(filters.dish_name))
                    .limit(1)
                )
                is not None
            )
        if rejected:
            selection = Selection(
                status="unavailable",
                reasons=[rejected[code] for code in sorted(rejected)],
            )
        elif elsewhere:
            selection = Selection(
                status="out_of_location",
                reasons=[
                    Problem(
                        code="CITY_CONFLICT",
                        message="No restaurant in the requested city lists this dish.",
                    )
                ],
            )
        else:
            selection = Selection(
                status="not_found",
                reasons=[
                    Problem(
                        code="NOT_FOUND", message="The requested dish was not found."
                    )
                ],
            )
        alternatives = None
        if filters.include_alternatives:
            options = nsmallest(
                5,
                self._ranked(
                    session,
                    user,
                    filters,
                    target,
                    now,
                    restaurant_id,
                    {},
                    alternatives=True,
                ),
                key=rank_key,
            )
            alternatives = Alternatives(
                status="available" if options else "no_match",
                options=[
                    DishOption(restaurant=row, dish=dish) for _, row, dish in options
                ],
            )
        return Discovery(dish_resolution=selection, alternatives=alternatives)

    def menu(self, identity: Identity, restaurant_id: str, filters: Search) -> Menu:
        with self.db.transaction() as session:
            user = owner(session, identity)
            restaurant = session.get(Restaurant, restaurant_id)
            if restaurant is None:
                raise missing("Restaurant")
            now = self.clock()
            view = restaurant_view(restaurant, now)
            city = canonical(filters.city or user.city)
            if filters.dish_name and restaurant.city_key not in city_keys(user.city):
                return Menu(
                    restaurant=view,
                    dishes=[],
                    dish_resolution=outside_delivery_location(),
                )
            if restaurant.city_key not in city_keys(city):
                return Menu(
                    restaurant=view,
                    dishes=[],
                    restaurant_resolution=Selection(
                        status="out_of_location",
                        reasons=[
                            Problem(
                                code="CITY_CONFLICT",
                                message="The restaurant is outside the requested location.",
                            )
                        ],
                    ),
                )
            if filters.restaurant_name and name_key(
                filters.restaurant_name
            ) != name_key(restaurant.name):
                return Menu(
                    restaurant=view,
                    dishes=[],
                    restaurant_resolution=Selection(
                        status="not_found",
                        reasons=[
                            Problem(
                                code="NOT_FOUND",
                                message="The restaurant ID does not match the requested name.",
                            )
                        ],
                    ),
                )
            if not view.available:
                return Menu(
                    restaurant=view,
                    dishes=[],
                    restaurant_resolution=Selection(
                        status="unavailable",
                        reasons=[
                            Problem(
                                code="RESTAURANT_CLOSED",
                                message="The requested restaurant is closed.",
                            )
                        ],
                    ),
                )
            target = destination(
                session, user, city, catalogue_checksum=restaurant.checksum
            )
            rejected: dict[str, Problem] = {}
            end = filters.offset + filters.limit
            page = nsmallest(
                end + 1,
                self._ranked(
                    session,
                    user,
                    filters,
                    target,
                    now,
                    restaurant_id,
                    rejected,
                ),
                key=rank_key,
            )
            discovery = self._dish_discovery(
                session,
                user,
                filters,
                target,
                now,
                restaurant_id,
                len(page),
                rejected,
            )
            return Menu(
                restaurant=view,
                dishes=[dish for _, _, dish in page[filters.offset : end]],
                next_offset=end if end < len(page) and end <= 1000 else None,
                restaurant_resolution=Selection(status="matched")
                if filters.restaurant_name
                else None,
                dish_resolution=discovery.dish_resolution,
                alternatives=discovery.alternatives,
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
                destination(
                    session,
                    user,
                    restaurant.city_key,
                    catalogue_checksum=restaurant.checksum,
                ),
                self.settings.delivery_kmh,
            )
