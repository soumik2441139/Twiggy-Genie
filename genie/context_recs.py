"""Contextual food recommendations using delivery-local time of day and Open-Meteo weather.

Soft preferences only — NEVER override hard dietary, allergen, Jain, budget, or ETA constraints.
Resolves all recommendations exclusively to real, open, eligible MCP catalogue items.
Never fabricates weather data when Open-Meteo is unreachable.
"""

from datetime import UTC, datetime
from time import monotonic
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx
from pydantic import Field

from genie.mcp_client import GenieMCPClient
from genie.schemas import Schema, ToolCall

MealPeriod = Literal["breakfast", "lunch", "evening_snacks", "dinner", "late_night"]

CITY_COORDS: dict[str, tuple[float, float]] = {
    "bangalore": (12.9716, 77.5946),
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "pune": (18.5204, 73.8567),
    "chennai": (13.0827, 80.2707),
    "kolkata": (22.5726, 88.3639),
}

PERIOD_KEYWORDS: dict[MealPeriod, tuple[str, ...]] = {
    "breakfast": (
        "dosa",
        "idli",
        "poha",
        "upma",
        "paratha",
        "toast",
        "tea",
        "chai",
        "coffee",
        "cafe",
    ),
    "lunch": ("thali", "biryani", "rice", "curry", "dal", "paneer", "bowl", "roti"),
    "evening_snacks": (
        "chaat",
        "samosa",
        "pakora",
        "tikka",
        "sandwich",
        "toast",
        "momos",
        "chai",
        "cafe",
    ),
    "dinner": (
        "biryani",
        "curry",
        "paneer",
        "naan",
        "roti",
        "noodles",
        "rice",
        "kebab",
    ),
    "late_night": ("biryani", "roll", "wrap", "noodles", "rice", "burger", "pizza"),
}

WEATHER_KEYWORDS: dict[str, tuple[str, ...]] = {
    "rainy": (
        "chai",
        "tea",
        "coffee",
        "soup",
        "pakora",
        "samosa",
        "chaat",
        "hot",
        "tikka",
    ),
    "cold": ("soup", "curry", "chai", "tea", "coffee", "biryani", "tikka", "paratha"),
    "hot": ("salad", "juice", "lassi", "curd", "rice", "idli", "light", "mint"),
    "pleasant": (),
}


class WeatherSnapshot(Schema):
    temperature_c: float
    precipitation_mm: float
    humidity_pct: int | None = None
    condition: Literal["rainy", "cold", "hot", "pleasant"]
    source: Literal["open-meteo"] = "open-meteo"


class ContextualRecommendationHint(Schema):
    city: str
    timezone: str
    local_hour: int
    meal_period: MealPeriod
    weather: WeatherSnapshot | None = None
    soft_tags: list[str] = Field(default_factory=list)
    rationale: str


class GroundedDishRecommendation(Schema):
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    dish_id: str
    dish_name: str
    price_minor: int
    eta_minutes: int | None = None
    diet: str | None = None
    jain: bool | None = None
    spice_level: int | None = None
    match_reason: str


class GroundedContextualRecommendations(Schema):
    hint: ContextualRecommendationHint
    recommendations: list[GroundedDishRecommendation] = Field(default_factory=list)


def classify_meal_period(
    now_utc: datetime | None = None, timezone: str = "Asia/Kolkata"
) -> tuple[MealPeriod, int]:
    dt = (now_utc or datetime.now(UTC)).astimezone(ZoneInfo(timezone))
    hour = dt.hour
    if 6 <= hour < 11:
        return "breakfast", hour
    if 11 <= hour < 16:
        return "lunch", hour
    if 16 <= hour < 19:
        return "evening_snacks", hour
    if 19 <= hour < 23:
        return "dinner", hour
    return "late_night", hour


class OpenMeteoWeatherClient:
    """Zero-key, coordinate-keyed cache Open-Meteo client with graceful None fallback."""

    def __init__(
        self, *, timeout_seconds: float = 3.0, ttl_seconds: float = 900.0
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.ttl_seconds = ttl_seconds
        self._cache: dict[str, tuple[float, WeatherSnapshot]] = {}

    async def get_weather(
        self, city: str, *, coords: tuple[float, float] | None = None
    ) -> WeatherSnapshot | None:
        city_norm = city.strip().lower()
        lat_lon = coords or CITY_COORDS.get(city_norm)
        if lat_lon is None:
            return None
        lat, lon = lat_lon
        cache_key = f"{city_norm}:{lat:.3f}:{lon:.3f}"
        cached = self._cache.get(cache_key)
        now_m = monotonic()
        if cached is not None and (now_m - cached[0]) < self.ttl_seconds:
            return cached[1]

        url = (
            f"https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,relative_humidity_2m,precipitation"
        )
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.get(url)
            if resp.status_code != 200:
                return None
            cur = resp.json().get("current") or {}
            temp = float(cur["temperature_2m"])
            precip = float(cur.get("precipitation") or 0.0)
            hum_raw = cur.get("relative_humidity_2m")
            hum = int(hum_raw) if hum_raw is not None else None
            if precip > 0.2:
                cond: Literal["rainy", "cold", "hot", "pleasant"] = "rainy"
            elif temp <= 18.0:
                cond = "cold"
            elif temp >= 32.0:
                cond = "hot"
            else:
                cond = "pleasant"
            snap = WeatherSnapshot(
                temperature_c=round(temp, 1),
                precipitation_mm=round(precip, 2),
                humidity_pct=hum,
                condition=cond,
            )
            if len(self._cache) >= 32:
                self._cache.clear()
            self._cache[cache_key] = (now_m, snap)
            return snap
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return None


async def build_contextual_hint(
    city: str,
    *,
    timezone: str = "Asia/Kolkata",
    now_utc: datetime | None = None,
    weather_client: OpenMeteoWeatherClient | None = None,
    coords: tuple[float, float] | None = None,
) -> ContextualRecommendationHint:
    period, hour = classify_meal_period(now_utc, timezone)
    weather = (
        await weather_client.get_weather(city, coords=coords)
        if weather_client is not None
        else None
    )
    tags: list[str] = [period]
    reasons: list[str] = [
        f"Local time in {city} ({timezone}) is {hour:02d}:00 ({period.replace('_', ' ')})"
    ]
    if weather is not None:
        if weather.condition == "rainy":
            tags.extend(["hot_snacks", "chai_coffee", "pakora_samosa", "warm_comfort"])
            reasons.append(
                f"rainy ({weather.temperature_c}°C, {weather.precipitation_mm} mm)"
            )
        elif weather.condition == "cold":
            tags.extend(["warm_meals", "soup", "hot_beverages"])
            reasons.append(f"cool weather ({weather.temperature_c}°C)")
        elif weather.condition == "hot":
            tags.extend(["light_meals", "cool_beverages", "salads"])
            reasons.append(f"warm weather ({weather.temperature_c}°C)")
        else:
            reasons.append(f"pleasant weather ({weather.temperature_c}°C)")
    return ContextualRecommendationHint(
        city=city,
        timezone=timezone,
        local_hour=hour,
        meal_period=period,
        weather=weather,
        soft_tags=tags,
        rationale="; ".join(reasons)
        + ". Soft preference only; all hard constraints still apply.",
    )


async def recommend_contextual_dishes(
    mcp_client: GenieMCPClient,
    *,
    city: str,
    diet: str | None = None,
    allergens: list[str] | None = None,
    max_budget_inr: int | None = None,
    max_spice_level: int | None = None,
    max_eta_minutes: int | None = None,
    timezone: str = "Asia/Kolkata",
    now_utc: datetime | None = None,
    weather_client: OpenMeteoWeatherClient | None = None,
    coords: tuple[float, float] | None = None,
    limit: int = 5,
) -> GroundedContextualRecommendations:
    """Resolve time-of-day and weather suggestions strictly through MCP search_restaurants."""
    hint = await build_contextual_hint(
        city,
        timezone=timezone,
        now_utc=now_utc,
        weather_client=weather_client,
        coords=coords,
    )
    search_args: dict[str, Any] = {"limit": 20}
    if diet is not None:
        search_args["diet"] = diet
    if allergens:
        search_args["allergens"] = list(allergens)
    if max_budget_inr is not None:
        search_args["max_budget"] = max_budget_inr
    if max_spice_level is not None:
        search_args["max_spice_level"] = max_spice_level
    if max_eta_minutes is not None:
        search_args["max_eta_minutes"] = max_eta_minutes

    res, _ = await mcp_client.execute_one(
        ToolCall(
            call_id="ctx_search_restaurants",
            name="search_restaurants",
            arguments=search_args,
        )
    )
    if res.is_error:
        return GroundedContextualRecommendations(hint=hint, recommendations=[])

    restaurants = (res.payload.get("data") or {}).get("restaurants") or []
    period_kw = PERIOD_KEYWORDS[hint.meal_period]
    weather_kw = (
        WEATHER_KEYWORDS.get(hint.weather.condition, ()) if hint.weather else ()
    )

    scored: list[tuple[tuple[int, int, int, str], GroundedDishRecommendation]] = []
    for rest in restaurants:
        if not rest.get("available", False):
            continue
        r_id = str(rest.get("restaurant_id", ""))
        r_name = str(rest.get("name", ""))
        cuisine = str(rest.get("cuisine", ""))
        for dish in rest.get("matching_dishes") or []:
            if not dish.get("available", True):
                continue
            d_id = str(dish.get("dish_id", ""))
            d_name = str(dish.get("name", ""))
            haystack = f"{d_name} {cuisine} {r_name}".lower()
            p_hits = sum(1 for kw in period_kw if kw in haystack)
            w_hits = sum(1 for kw in weather_kw if kw in haystack)
            reasons = [hint.meal_period.replace("_", " ")]
            if w_hits and hint.weather:
                reasons.append(
                    f"{hint.weather.condition} ({hint.weather.temperature_c}°C)"
                )
            eta = dish.get("eta_minutes")
            price = int(dish.get("price_minor", 0))
            rec = GroundedDishRecommendation(
                restaurant_id=r_id,
                restaurant_name=r_name,
                cuisine=cuisine,
                dish_id=d_id,
                dish_name=d_name,
                price_minor=price,
                eta_minutes=int(eta) if isinstance(eta, int) else None,
                diet=dish.get("diet"),
                jain=dish.get("jain"),
                spice_level=dish.get("spice_level"),
                match_reason=f"Open now for {', '.join(reasons)}",
            )
            rank = (
                -(p_hits + 2 * w_hits),
                eta if isinstance(eta, int) else 9999,
                price,
                d_id,
            )
            scored.append((rank, rec))

    scored.sort(key=lambda pair: pair[0])
    return GroundedContextualRecommendations(
        hint=hint,
        recommendations=[rec for _, rec in scored[: max(1, min(limit, 10))]],
    )
