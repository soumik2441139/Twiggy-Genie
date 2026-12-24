import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from unicodedata import normalize
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
FoodDiet = Literal["veg", "egg", "meat"]
Spice = Literal["mild", "medium", "hot"]
SpiceLevel = Annotated[int, Field(ge=0, le=5)]
NAMED_SPICE_LEVELS = {"mild": 2, "medium": 3, "hot": 4}
Status = Literal[
    "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
]
CatalogId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:-]{1,80}$")]
Token = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{43}$", repr=False)]
Rupees = Annotated[Decimal, Field(ge=0, le=1000000, decimal_places=2)]
# Internal non-null DB sentinel (above Rupees max 100_000_000 minor units) marking
# an evaluation profile created without an explicit user budget; bounded by MAX_TRANSACTION_MINOR.
UNSPECIFIED_EVAL_BUDGET_MINOR = 100_000_001
Allergens = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=50)]], Field(max_length=20)
]
RECOGNIZED_ALLERGENS = frozenset(
    {
        "celery",
        "egg",
        "fish",
        "gluten",
        "lupin",
        "milk",
        "mollusc",
        "mustard",
        "peanut",
        "sesame",
        "shellfish",
        "soy",
        "sulphite",
        "tree nut",
        "wheat",
    }
)
ALLERGEN_ALIASES = {
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "eggs": "egg",
    "dairy": "milk",
    "tree nuts": "tree nut",
    "tree_nut": "tree nut",
    "tree_nuts": "tree nut",
    "tree-nut": "tree nut",
    "tree-nuts": "tree nut",
    "soybeans": "soy",
    "molluscs": "mollusc",
    "sulfite": "sulphite",
    "sulfites": "sulphite",
    "sulphites": "sulphite",
}


def canonical(value: str) -> str:
    return " ".join(normalize("NFKC", value).casefold().split())


def city_keys(value: str) -> tuple[str, ...]:
    city = canonical(value)
    if city in {"bangalore", "bengaluru"}:
        return ("bangalore", "bengaluru")
    return (city,)


def allergens_key(values: list[str]) -> set[str]:
    result = {
        ALLERGEN_ALIASES.get(canonical(value), canonical(value)) for value in values
    }
    if any(
        not re.fullmatch(r"[a-z][a-z0-9 -]{0,48}[a-z0-9]|[a-z]", value)
        for value in result
    ):
        raise ValueError("Invalid allergen label")
    return result


def minor(value: Decimal) -> int:
    return int(value * 100)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProfileInput(Model):
    diet: Diet
    allergens: Allergens
    city: Annotated[str, Field(min_length=1, max_length=80)]
    budget: Rupees

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str]) -> list[str]:
        allergens_key(value)
        return value


class EvalProfileInput(Model):
    diet: Diet
    allergens: Allergens
    city: Annotated[str, Field(min_length=1, max_length=80)]
    budget: Rupees | None = None

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str]) -> list[str]:
        allergens_key(value)
        return value


class ProfileUpdate(ProfileInput):
    address: Annotated[str, Field(min_length=1, max_length=320)] | None = None
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)] | None = None
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] | None = (
        None
    )

    @model_validator(mode="after")
    def coordinate_pair(self) -> "ProfileUpdate":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Both latitude and longitude are required")
        return self


class Profile(Model):
    id: UUID
    diet: Diet
    allergens: Allergens
    city: Annotated[str, Field(min_length=1, max_length=80)]
    budget: Rupees | None = None
    address: Annotated[str, Field(min_length=1, max_length=320)] | None = None
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)] | None = None
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] | None = (
        None
    )
    version: int
    evaluation: bool


class Credentials(Model):
    email: EmailStr
    password: SecretStr = Field(min_length=12, max_length=128)


class Signup(Credentials):
    profile: ProfileUpdate


class Refresh(Model):
    refresh_token: Token


class SessionTokens(Model):
    access_token: Token
    refresh_token: Token
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class EvalToken(Model):
    token: Token


class Constraints(Model):
    diet: Diet | None = None
    allergens: Allergens = Field(default_factory=list)
    max_budget: Rupees | None = None
    max_eta_minutes: Annotated[int, Field(ge=1, le=360)] | None = None
    spice: Spice | None = None
    max_spice_level: SpiceLevel | None = None

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str]) -> list[str]:
        allergens_key(value)
        return value


class Search(Constraints):
    restaurant_name: Annotated[str, Field(min_length=1, max_length=140)] | None = None
    dish_name: Annotated[str, Field(min_length=1, max_length=140)] | None = None
    include_alternatives: bool = False
    quantity: Annotated[int, Field(ge=1, le=20)] = 1
    query: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    city: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    cuisine: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    min_rating: Annotated[float, Field(ge=0, le=5, allow_inf_nan=False)] | None = None
    limit: Annotated[int, Field(ge=1, le=20)] = 10
    offset: Annotated[int, Field(ge=0, le=1000)] = 0


class Mutation(Model):
    operation: Literal["add", "set", "remove", "replace", "clear", "constraints"] = (
        "add"
    )
    dish_id: CatalogId | None = None
    replace_dish_id: CatalogId | None = None
    quantity: Annotated[int, Field(strict=True, ge=1, le=20)] | None = None
    constraints: Constraints | None = None
    expected_version: Annotated[int, Field(strict=True, ge=1)] | None = None

    @model_validator(mode="after")
    def arguments(self) -> "Mutation":
        if (self.operation in {"add", "set", "remove", "replace"}) != (
            self.dish_id is not None
        ):
            raise ValueError("dish_id is required for item operations only")
        if (self.operation == "replace") != (self.replace_dish_id is not None):
            raise ValueError("replace_dish_id is required for replace only")
        if self.quantity is not None and self.operation not in {
            "add",
            "set",
            "replace",
        }:
            raise ValueError("quantity is only valid for add, set or replace")
        if self.operation == "set" and self.quantity is None:
            raise ValueError("quantity is required for set")
        if self.operation == "constraints" and self.constraints is None:
            raise ValueError("constraints are required")
        return self


class Placement(Model):
    confirmation_id: Token
    idempotency_key: (
        Annotated[str, Field(pattern=r"^[A-Za-z0-9._:-]{1,80}$")] | None
    ) = None
    acknowledge_high_value: bool = False


class Approval(Model):
    confirmation_id: Token
    acknowledge_high_value: Literal[True]


class Problem(Model):
    allowed: Literal[False] = False
    code: str
    message: str
    retryable: bool = False


class RestaurantView(Model):
    restaurant_id: CatalogId
    name: str
    city: str
    cuisine: str
    rating: float | None
    available: bool


class DishView(Model):
    dish_id: CatalogId
    name: str
    price_minor: int
    diet: FoodDiet | None
    jain: bool | None
    allergens: list[str] | None
    spice: Spice | None
    spice_level: SpiceLevel | None = None
    available: bool
    prep_minutes: int | None
    eta_minutes: int | None


class RestaurantMatch(RestaurantView):
    matching_dishes: list[DishView]


class Selection(Model):
    status: Literal[
        "matched", "ambiguous", "not_found", "out_of_location", "unavailable"
    ]
    reasons: list[Problem] = Field(default_factory=list)
    candidates: list[RestaurantView] = Field(default_factory=list)


class DishOption(Model):
    restaurant: RestaurantView
    dish: DishView


class Alternatives(Model):
    status: Literal["available", "no_match"]
    options: list[DishOption]


class Discovery(Model):
    restaurant_resolution: Selection | None = None
    dish_resolution: Selection | None = None
    alternatives: Alternatives | None = None


class SearchResult(Discovery):
    restaurants: list[RestaurantMatch]
    next_offset: int | None = None


class Menu(Discovery):
    restaurant: RestaurantView
    dishes: list[DishView]
    next_offset: int | None = None


class CartLine(DishView):
    quantity: int
    line_total_minor: int


class CartView(Model):
    cart_id: UUID
    version: int
    restaurant: RestaurantView | None
    items: list[CartLine]
    subtotal_minor: int
    total_minor: int
    eta_minutes: int | None
    constraints: Constraints
    warnings: list[Problem] = Field(default_factory=list)


class Preview(Model):
    cart: CartView
    confirmation_id: Token
    expires_at: datetime
    requires_high_value_approval: bool


class OrderLine(Model):
    dish_id: CatalogId
    name: str
    quantity: int
    unit_price_minor: int


class StatusChange(Model):
    status: Status
    at: datetime


class OrderView(Model):
    order_id: UUID
    restaurant_id: CatalogId
    restaurant_name: str
    status: Status
    total_minor: int
    eta_minutes: int | None
    created_at: datetime
    items: list[OrderLine]
    history: list[StatusChange]
    simulated: Literal[True] = True


class EventView(Model):
    id: UUID
    sequence: int
    resource_id: UUID
    kind: str
    version: int
    at: datetime
    correlation_id: UUID | None
    payload: dict[str, str | int | bool]


class Frequency(Model):
    id: CatalogId
    order_count: int


class Preferences(Model):
    profile: EvalProfileInput
    sample_orders: int
    frequent_dishes: list[Frequency]
    frequent_restaurants: list[Frequency]
    typical_total_minor: int | None
    observed_through: datetime | None
    provenance: Literal["delivered_orders"] = "delivered_orders"


GroupStatus = Literal["OPEN", "LOCKED", "ORDERED", "CANCELLED", "EXPIRED"]


class GroupCreate(Model):
    display_label: Annotated[str, Field(min_length=1, max_length=64)] = "Host"
    budget: Rupees | None = None
    invite_ttl_minutes: Annotated[int, Field(ge=15, le=180)] = 60


class GroupJoin(Model):
    invite_token: Annotated[str, Field(min_length=16, max_length=128, repr=False)]
    display_label: Annotated[str, Field(min_length=1, max_length=64)] = "Guest"


class GroupItemAdd(Model):
    dish_id: CatalogId
    quantity: Annotated[int, Field(strict=True, ge=1, le=20)] = 1
    expected_version: Annotated[int, Field(strict=True, ge=1)]


class GroupItemUpdate(Model):
    quantity: Annotated[int, Field(strict=True, ge=1, le=20)]
    expected_version: Annotated[int, Field(strict=True, ge=1)]


class GroupCheckoutRequest(Model):
    expected_version: Annotated[int, Field(strict=True, ge=1)]
    replace_existing_cart: bool = False


class GroupMemberView(Model):
    user_id: UUID
    display_label: str
    is_host: bool
    subtotal_minor: int


class GroupItemView(Model):
    item_id: UUID
    dish_id: CatalogId
    dish_name: str
    user_id: UUID
    added_by_label: str
    quantity: int
    unit_price_minor: int
    line_total_minor: int
    available: bool


class GroupView(Model):
    group_id: UUID
    host_user_id: UUID
    is_host: bool
    status: GroupStatus
    version: int
    restaurant: RestaurantView | None
    budget_minor: int | None
    total_minor: int
    invite_expires_at: datetime
    invite_revoked: bool
    members: list[GroupMemberView]
    items: list[GroupItemView]
    order: OrderView | None = None


class GroupCreateResponse(Model):
    group: GroupView
    invite_token: Annotated[str, Field(repr=False)]


class GroupCheckoutResponse(Model):
    group: GroupView
    preview: Preview
