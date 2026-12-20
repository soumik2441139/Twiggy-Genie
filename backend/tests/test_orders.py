from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import func, select

from app.models import Dish, Event, Order, OrderHistory, Restaurant
from app.orders import Orders


@pytest.mark.parametrize(
    "dish,code",
    [
        ("dev-peanut", "ALLERGEN_CONFLICT"),
        ("dev-paneer", "ALLERGEN_CONFLICT"),
        ("dev-unknown", "ALLERGEN_UNKNOWN"),
        ("dev-unknown-diet", "DIET_UNKNOWN"),
        ("dev-closed-rice", "UNAVAILABLE"),
        ("dev-unavailable", "UNAVAILABLE"),
        ("dev-del-rice", "CITY_CONFLICT"),
        ("dev-box", "BUDGET_EXCEEDED"),
    ],
)
def test_unsafe_changes_are_atomic(client, eval_user, order_helpers, dish, code):
    headers = eval_user(allergens=["groundnuts", "dairy"])
    mutate, _, _ = order_helpers
    before = client.get("/api/cart", headers=headers).json()
    result = mutate(headers, dish_id=dish)
    assert result.status_code == 409 and result.json()["code"] == code, result.text
    assert client.get("/api/cart", headers=headers).json() == before


@pytest.mark.parametrize("quantity", [0, -1, 21, 2.0, "2", True])
def test_quantity_bounds(eval_user, order_helpers, quantity):
    result = order_helpers[0](eval_user(), dish_id="dev-rice", quantity=quantity)
    assert result.status_code == 422


def test_cart_operations_and_stale_version(client, eval_user, order_helpers):
    mutate, _, _ = order_helpers
    headers = eval_user()
    assert (
        client.post("/api/orders/preview", headers=headers).json()["code"]
        == "EMPTY_CART"
    )
    added = mutate(headers, dish_id="dev-rice").json()
    assert (
        mutate(
            headers,
            operation="set",
            dish_id="dev-rice",
            quantity=2,
            expected_version=added["version"],
        ).json()["total_minor"]
        == 24000
    )
    assert (
        mutate(
            headers,
            operation="set",
            dish_id="dev-rice",
            quantity=1,
            expected_version=added["version"],
        ).json()["code"]
        == "CART_CHANGED"
    )
    assert mutate(headers, dish_id="dev-toast").json()["code"] == "RESTAURANT_CONFLICT"
    assert (
        mutate(
            headers,
            operation="replace",
            dish_id="dev-rice",
            replace_dish_id="dev-peanut",
        ).json()["code"]
        == "ALLERGEN_CONFLICT"
    )
    replaced = mutate(
        headers, operation="replace", dish_id="dev-rice", replace_dish_id="dev-paneer"
    ).json()
    assert replaced["items"][0]["quantity"] == 2
    assert (
        mutate(headers, operation="remove", dish_id="dev-paneer").json()["items"] == []
    )
    assert (
        mutate(
            headers, dish_id="dev-paneer", constraints={"max_budget": 200}
        ).status_code
        == 200
    )
    assert (
        mutate(headers, dish_id="dev-rice", constraints={"max_budget": 500}).json()[
            "code"
        ]
        == "BUDGET_EXCEEDED"
    )
    assert (
        mutate(headers, operation="clear").json()["constraints"]["max_budget"] is None
    )


@pytest.mark.parametrize(
    "change,code",
    [
        ("expired", "CONFIRMATION_EXPIRED"),
        ("cart", "CART_CHANGED"),
        ("price", "CATALOGUE_CHANGED"),
        ("closed", "UNAVAILABLE"),
        ("different_user", "INVALID_CONFIRMATION"),
    ],
)
def test_checkout_revalidates(
    client, db, clock, eval_user, order_helpers, change, code
):
    headers = eval_user()
    mutate, preview, place = order_helpers
    confirmation = preview(headers)["confirmation_id"]
    if change == "expired":
        clock.advance(301)
    elif change == "cart":
        assert mutate(headers, dish_id="dev-rice").status_code == 200
    elif change == "different_user":
        headers = eval_user()
    else:
        with db.transaction() as session:
            if change == "price":
                session.get(Dish, "dev-rice").price_minor += 1
            else:
                session.get(Restaurant, "dev-blr-kitchen").available = False
    result = place(headers, confirmation)
    assert result.json()["code"] == code, result.text
    with db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 0


def test_profile_change_invalidates_preview(client, order_helpers):
    profile = {"diet": "veg", "allergens": [], "city": "Bangalore", "budget": 500}
    account = client.post(
        "/api/auth/signup",
        json={
            "email": "update-test@twiggy.example.org",
            "password": "SyntheticOnly!234",
            "profile": profile,
        },
    )
    headers = {"Authorization": "Bearer " + account.json()["access_token"]}
    _, preview, place = order_helpers
    pending = preview(headers)["confirmation_id"]
    assert (
        client.put(
            "/api/profile", headers=headers, json={**profile, "allergens": ["peanuts"]}
        ).status_code
        == 200
    )
    assert place(headers, pending).json()["code"] == "PROFILE_CHANGED"


@pytest.mark.parametrize(
    "dish,approval_needed", [("dev-box", False), ("dev-box-plus", True)]
)
def test_high_value_threshold(client, eval_user, order_helpers, dish, approval_needed):
    headers = eval_user(budget=2500)
    _, preview, place = order_helpers
    result = preview(headers, dish)
    assert result["requires_high_value_approval"] is approval_needed
    confirmation = result["confirmation_id"]
    if approval_needed:
        assert (
            place(headers, confirmation).json()["code"]
            == "HIGH_VALUE_APPROVAL_REQUIRED"
        )
        assert (
            client.post(
                "/api/orders/high-value-approval",
                headers=headers,
                json={
                    "confirmation_id": confirmation,
                    "acknowledge_high_value": True,
                },
            ).status_code
            == 204
        )
    assert place(headers, confirmation).status_code == 200


def test_concurrent_placements_retry_and_immutable_snapshot(
    client, db, eval_user, order_helpers
):
    headers = eval_user()
    _, preview, place = order_helpers
    c1 = preview(headers)["confirmation_id"]
    c2 = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    gate = Barrier(4)

    def attempt(confirmation):
        gate.wait(timeout=10)
        return place(headers, confirmation, idempotency_key=confirmation[:12])

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(attempt, [c1, c1, c2, c2]))
    assert sorted(result.status_code for result in results) == [200, 200, 409, 409]
    winners = [result.json() for result in results if result.status_code == 200]
    assert winners[0]["order_id"] == winners[1]["order_id"]
    with db.transaction() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 1
        session.get(Dish, "dev-rice").price_minor += 5000
    order_id = winners[0]["order_id"]
    assert (
        client.get(f"/api/orders/{order_id}", headers=headers).json()["items"][0][
            "unit_price_minor"
        ]
        == 12000
    )
    other = eval_user()
    assert client.get(f"/api/orders/{order_id}", headers=other).status_code == 404
    assert (
        client.post(f"/api/orders/{order_id}/cancel", headers=other).status_code == 404
    )


def test_persistent_worker_progress_and_cancellation(
    client, db, app, settings, clock, eval_user, order_helpers
):
    headers = eval_user()
    _, preview, place = order_helpers
    first = place(headers, preview(headers)["confirmation_id"]).json()["order_id"]
    second = place(headers, preview(headers)["confirmation_id"]).json()["order_id"]
    assert (
        client.post(f"/api/orders/{second}/cancel", headers=headers).json()["status"]
        == "CANCELLED"
    )
    assert (
        client.post(f"/api/orders/{second}/cancel", headers=headers).json()["status"]
        == "CANCELLED"
    )
    from app.carts import Carts

    worker = Orders(db, settings, clock, Carts(db, settings, clock))
    for expected in ["ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]:
        clock.advance(30)
        with ThreadPoolExecutor(2) as pool:
            ticks = list(pool.map(lambda item: item.tick(), [worker, app.state.orders]))
        assert sum(ticks) == 1
        assert (
            client.get(f"/api/orders/{first}", headers=headers).json()["status"]
            == expected
        )
    assert (
        client.post(f"/api/orders/{first}/cancel", headers=headers).json()["code"]
        == "CANCELLATION_NOT_ALLOWED"
    )
    with db.transaction() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(OrderHistory)
                .where(OrderHistory.order_id == first)
            )
            == 5
        )
    events = client.get(f"/api/orders/{first}/events", headers=headers).json()
    assert [item["payload"]["status"] for item in events] == [
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    ]
    assert (
        client.get(f"/api/orders/{first}/events", headers=eval_user()).status_code
        == 404
    )
    preference = client.get("/api/profile/preferences", headers=headers).json()
    assert (
        preference["sample_orders"] == 1
        and preference["frequent_dishes"][0]["id"] == "dev-rice"
    )
    assert (
        client.get("/api/profile/preferences", headers=eval_user()).json()[
            "sample_orders"
        ]
        == 0
    )


def test_confirmation_expiry_event_is_recorded_once(
    db, app, clock, eval_user, order_helpers
):
    headers = eval_user()
    _, preview, place = order_helpers
    pending = preview(headers)["confirmation_id"]
    clock.advance(301)
    worker = app.state.orders
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: worker.tick(), range(2)))
    worker.tick()
    assert place(headers, pending).json()["code"] == "CONFIRMATION_EXPIRED"
    with db.transaction() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(Event)
                .where(Event.kind == "CONFIRMATION_EXPIRED")
            )
            == 1
        )
