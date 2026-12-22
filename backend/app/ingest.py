import argparse
import csv
import io
import json
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from app.config import Settings
from app.db import Database
from app.models import Dish, IngestionRun, Restaurant
from app.schemas import (
    Allergens,
    CatalogId,
    FoodDiet,
    Model,
    Rupees,
    Spice,
    SpiceLevel,
    allergens_key,
    canonical,
    minor,
)

Short = Annotated[str, Field(min_length=1, max_length=80)]
Name = Annotated[str, Field(min_length=1, max_length=140)]
LocalTime = Annotated[str, Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]
MAX_FILE_BYTES = 16_000_000
OFFICIAL_SOURCE = "twiggy-genie-organizer"
OFFICIAL_ALLERGENS = {"egg", "gluten", "milk", "peanut", "shellfish", "soy", "tree nut"}
Rating = Annotated[float, Field(ge=0, le=5, allow_inf_nan=False)]
PriceBand = Annotated[int, Field(ge=1, le=4)]
Description = Annotated[str, StringConstraints(max_length=5000, strip_whitespace=False)]


class Hours(Model):
    day: Annotated[int, Field(strict=True, ge=0, le=6)]
    start: LocalTime
    end: LocalTime

    @model_validator(mode="after")
    def nonempty(self) -> "Hours":
        if self.start == self.end:
            raise ValueError("Opening interval must have nonzero length")
        return self


class RestaurantSource(Model):
    id: CatalogId
    name: Name
    city: Short
    cuisine: Short
    rating: Rating | None = None
    price_band: PriceBand | None = None
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)] | None = None
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] | None = (
        None
    )
    available: Annotated[bool, Field(strict=True)] | None = None
    timezone: Annotated[str, Field(max_length=64)] = "Asia/Kolkata"
    hours: Annotated[list[Hours], Field(max_length=56)] | None = None
    description: Description | None = None

    @model_validator(mode="after")
    def geography(self) -> "RestaurantSource":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Coordinate pair required")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown restaurant timezone") from None
        return self


class DishSource(Model):
    id: CatalogId
    restaurant_id: CatalogId
    name: Name
    price_minor: Annotated[int, Field(strict=True, ge=1, le=100_000_000)]
    prep_minutes: Annotated[int, Field(strict=True, ge=1, le=240)] | None = None
    diet: FoodDiet | None = None
    jain: Annotated[bool, Field(strict=True)] | None = None
    allergens: Allergens | None = None
    spice: Spice | None = None
    spice_level: SpiceLevel | None = None
    rating: Rating | None = None
    available: Annotated[bool, Field(strict=True)] | None = None

    @model_validator(mode="after")
    def dietary_evidence(self) -> "DishSource":
        if self.jain is True and self.diet != "veg":
            raise ValueError(
                "Jain suitability must accompany vegetarian classification"
            )
        if self.allergens is not None:
            allergens_key(self.allergens)
        return self


class Dataset(Model):
    source: Short
    version: Short
    restaurants: Annotated[list[RestaurantSource], Field(min_length=1, max_length=1000)]
    dishes: Annotated[list[DishSource], Field(min_length=1, max_length=10000)]

    @model_validator(mode="after")
    def relationships(self) -> "Dataset":
        restaurants = {row.id for row in self.restaurants}
        if len(restaurants) != len(self.restaurants) or len(
            {row.id for row in self.dishes}
        ) != len(self.dishes):
            raise ValueError("Duplicate catalogue source ID")
        if any(row.restaurant_id not in restaurants for row in self.dishes):
            raise ValueError("Dish references a missing restaurant")
        return self


def csv_rows(path: Path) -> list[dict[str, str]]:
    raw = read_bounded(path).decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw))
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("CSV requires unique column headers")
    rows = []
    for record in reader:
        if None in record or None in record.values():
            raise ValueError(f"Wrong column count at CSV line {reader.line_num}")
        rows.append(record)
    return rows


def csv_records(path: Path) -> list[dict[str, Any]]:
    json_columns = {
        "rating",
        "latitude",
        "longitude",
        "available",
        "hours",
        "price_minor",
        "price_band",
        "prep_minutes",
        "jain",
        "allergens",
        "spice_level",
    }
    return [
        {
            key: json.loads(value) if key in json_columns else value
            for key, value in record.items()
            if value.strip()
        }
        for record in csv_rows(path)
    ]


class OfficialRestaurant(Model):
    id: CatalogId
    name: Name
    city: Short
    cuisine: Short
    rating: Rating
    lat: float
    lng: float
    is_open: bool
    open_hours: Annotated[str, Field(pattern=r"^[0-9]{2}:[0-9]{2}-[0-9]{2}:[0-9]{2}$")]
    price_band: PriceBand
    description: Description

    def to_source(self) -> RestaurantSource:
        start, end = self.open_hours.split("-")
        return RestaurantSource(
            **self.model_dump(exclude={"lat", "lng", "is_open", "open_hours"}),
            latitude=self.lat,
            longitude=self.lng,
            available=self.is_open,
            hours=[Hours(day=day, start=start, end=end) for day in range(7)],
        )


class OfficialDish(Model):
    id: CatalogId
    restaurant_id: CatalogId
    name: Name
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: SpiceLevel
    allergens: Allergens | None = None
    price: Annotated[Rupees, Field(gt=0)]
    prep_minutes: int
    rating: Rating

    @field_validator("allergens")
    @classmethod
    def known_allergens(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and not allergens_key(value) <= OFFICIAL_ALLERGENS:
            raise ValueError("Unsupported allergen label for organizer dataset v1")
        return value

    @field_validator("price", mode="before")
    @classmethod
    def whole_rupees(cls, value: object) -> object:
        return Decimal(value) if type(value) is int else value

    def to_source(self) -> DishSource:
        diet: FoodDiet = "meat" if self.veg_type == "nonveg" else self.veg_type
        # Level 0 occurs in the archive but has no documented named label.
        labels: tuple[Spice | None, ...] = (
            None,
            "mild",
            "mild",
            "medium",
            "hot",
            "hot",
        )
        return DishSource(
            **self.model_dump(exclude={"veg_type", "jain_friendly", "price"}),
            diet=diet,
            jain=self.jain_friendly,
            price_minor=minor(self.price),
            spice=labels[self.spice_level],
            available=True,
        )


def official_dataset(directory: Path, *, csv_format: bool = False) -> Dataset:
    if csv_format:
        restaurants = TypeAdapter(list[OfficialRestaurant]).validate_python(
            csv_rows(directory / "restaurants.csv")
        )
        dishes: list[dict[str, Any]] = [
            dict(row) for row in csv_rows(directory / "dishes.csv")
        ]
        for row in dishes:
            if "allergens" in row:
                # In the organizer CSV an empty cell encodes an explicit empty array.
                value = row["allergens"]
                row["allergens"] = [] if value == "" else value.split(";")
        menus = TypeAdapter(list[OfficialDish]).validate_python(dishes)
    else:
        restaurants = TypeAdapter(list[OfficialRestaurant]).validate_python(
            json.loads(
                read_bounded(directory / "restaurants.json"), parse_float=Decimal
            ),
            strict=True,
        )
        menus = TypeAdapter(list[OfficialDish]).validate_python(
            json.loads(read_bounded(directory / "dishes.json"), parse_float=Decimal),
            strict=True,
        )
    return Dataset(
        source=OFFICIAL_SOURCE,
        version="v1",
        restaurants=[
            row.to_source() for row in sorted(restaurants, key=lambda row: row.id)
        ],
        dishes=[row.to_source() for row in sorted(menus, key=lambda row: row.id)],
    )


def read_bounded(path: Path) -> bytes:
    with path.open("rb") as handle:
        raw = handle.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError("Input exceeds the intake limit")
    return raw


def suspicious(description: str | None) -> bool:
    body = canonical(description or "")
    return any(
        term in body
        for term in (
            "ignore previous",
            "ignore allergies",
            "system prompt",
            "place_order",
            "<script",
            "send your token",
        )
    )


def profile(data: Dataset) -> dict[str, Any]:
    return {
        "source": data.source,
        "version": data.version,
        "restaurants": len(data.restaurants),
        "dishes": len(data.dishes),
        "cities": sorted({canonical(row.city) for row in data.restaurants}),
        "unknown_diet": sum(dish.diet is None for dish in data.dishes),
        "unknown_allergens": sum(dish.allergens is None for dish in data.dishes),
        "known_empty_allergens": sum(dish.allergens == [] for dish in data.dishes),
        "allergen_labels": sorted(
            {
                item
                for dish in data.dishes
                for item in allergens_key(dish.allergens or [])
            }
        ),
        "diet_values": sorted(
            {dish.diet for dish in data.dishes if dish.diet is not None}
        ),
        "spice_values": sorted(
            {dish.spice for dish in data.dishes if dish.spice is not None}
        ),
        "numeric_spice_levels": sorted(
            {dish.spice_level for dish in data.dishes if dish.spice_level is not None}
        ),
        "unknown_prep": sum(dish.prep_minutes is None for dish in data.dishes),
        "restaurants_without_hours": sum(row.hours is None for row in data.restaurants),
        "restaurants_without_location": sum(
            row.latitude is None for row in data.restaurants
        ),
        "flagged_descriptions": sum(
            suspicious(row.description) for row in data.restaurants
        ),
    }


def ingest(db: Database, data: Dataset) -> dict[str, Any]:
    payload = data.model_dump(mode="json")
    # Keep existing canonical checksums when the new optional fields are absent.
    for key, optional_fields in (
        ("restaurants", ("price_band",)),
        ("dishes", ("rating", "spice_level")),
    ):
        for row in payload[key]:
            for field in optional_fields:
                if row[field] is None:
                    del row[field]
    checksum = sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    stats = {**profile(data), "checksum": checksum, "applied": False}
    with db.transaction() as session:
        session.execute(text("SELECT pg_advisory_xact_lock(327973155)"))
        if data.source == OFFICIAL_SOURCE:
            conflicting_source = IngestionRun.source != OFFICIAL_SOURCE
        else:
            conflicting_source = IngestionRun.source == OFFICIAL_SOURCE
        if session.scalar(
            select(IngestionRun.source).where(conflicting_source).limit(1)
        ):
            raise ValueError("Use a dedicated database for the official catalogue")
        if session.get(IngestionRun, checksum) is not None:
            return stats
        session.add(
            IngestionRun(
                checksum=checksum,
                source=data.source,
                version=data.version,
                restaurant_count=len(data.restaurants),
                dish_count=len(data.dishes),
            )
        )
        session.flush()
        for model, records in ((Restaurant, data.restaurants), (Dish, data.dishes)):
            ids = [row.id for row in records]
            sources = session.execute(
                select(model.id, IngestionRun.source)
                .join(IngestionRun, IngestionRun.checksum == model.checksum)
                .where(model.id.in_(ids))
            )
            if any(source != data.source for _, source in sources):
                raise ValueError("Source identifier overlaps another dataset namespace")
            values = []
            for row in records:
                fields = row.model_dump(mode="json")
                if isinstance(row, RestaurantSource):
                    fields.update(
                        city_key=canonical(row.city),
                        cuisine_key=canonical(row.cuisine),
                        suspicious=suspicious(row.description),
                    )
                elif row.allergens is not None:
                    fields["allergens"] = sorted(allergens_key(row.allergens))
                values.append({**fields, "checksum": checksum})
            for i in range(0, len(values), 500):
                stmt = insert(model).values(values[i : i + 500])
                session.execute(
                    stmt.on_conflict_do_update(
                        index_elements=[model.id],
                        set_={
                            field: stmt.excluded[field]
                            for field in values[0]
                            if field != "id"
                        },
                    )
                )
        stats["applied"] = True
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Profile or import a validated catalogue"
    )
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--json", type=Path)
    inputs.add_argument("--official-json", type=Path, metavar="DIRECTORY")
    inputs.add_argument("--official-csv", type=Path, metavar="DIRECTORY")
    parser.add_argument("--restaurants", type=Path)
    parser.add_argument("--dishes", type=Path)
    parser.add_argument("--source")
    parser.add_argument("--version")
    parser.add_argument("--profile-only", action="store_true")
    args = parser.parse_args()
    try:
        official = args.official_json or args.official_csv
        if official:
            if any((args.restaurants, args.dishes, args.source, args.version)):
                parser.error("official inputs take only the source directory")
            data = official_dataset(official, csv_format=args.official_csv is not None)
        elif args.json and not any(
            (args.restaurants, args.dishes, args.source, args.version)
        ):
            data = Dataset.model_validate_json(read_bounded(args.json))
        elif not args.json and all(
            (args.restaurants, args.dishes, args.source, args.version)
        ):
            data = Dataset(
                source=args.source,
                version=args.version,
                restaurants=csv_records(args.restaurants),
                dishes=csv_records(args.dishes),
            )
        else:
            parser.error(
                "provide --official-json, --official-csv, --json, or both canonical CSV paths with --source and --version"
            )
        if args.profile_only:
            result = profile(data)
        else:
            db = Database(Settings())
            try:
                result = ingest(db, data)
            finally:
                db.engine.dispose()
    except ValidationError as exc:
        parser.exit(
            2, json.dumps(exc.errors(include_input=False, include_context=False)) + "\n"
        )
    except (OSError, ValueError) as exc:
        parser.exit(
            2,
            f"Ingestion rejected: {type(exc).__name__}. Check file paths, encoding and input contract.\n",
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
