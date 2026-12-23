"""Contextual food recommendations using delivery-local time of day and Open-Meteo weather.

Soft preferences only — NEVER override hard dietary, allergen, Jain, budget, or ETA constraints.
Never fabricates weather data when Open-Meteo is unreachable.
"""

from datetime import UTC, datetime
from time import monotonic
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from pydantic import Field

from genie.schemas import Schema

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
    """Zero-key, bounded-cache Open-Meteo weather client with graceful None fallback."""

    def __init__(
        self, *, timeout_seconds: float = 3.0, ttl_seconds: float = 900.0
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.ttl_seconds = ttl_seconds
        self._cache: dict[str, tuple[float, WeatherSnapshot]] = {}

    async def get_weather(
        self, city: str, *, coords: tuple[float, float] | None = None
    ) -> WeatherSnapshot | None:
        key = city.strip().lower()
        cached = self._cache.get(key)
        now_m = monotonic()
        if cached is not None and (now_m - cached[0]) < self.ttl_seconds:
            return cached[1]

        lat_lon = coords or CITY_COORDS.get(key)
        if lat_lon is None:
            return None
        lat, lon = lat_lon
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
            self._cache[key] = (now_m, snap)
            return snap
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            # Never fabricate weather when Open-Meteo is unavailable.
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
