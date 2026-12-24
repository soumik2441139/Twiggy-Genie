import logging

import pytest


def test_auth_session_rotation_revocation_and_expiry(client, clock):
    profile = {
        "diet": "veg",
        "allergens": ["peanuts"],
        "city": "Bangalore",
        "budget": 400,
        "address": "Synthetic test address",
    }
    credentials = {
        "email": "test-user@twiggy.example.org",
        "password": "SyntheticOnly!234",
    }
    created = client.post("/api/auth/signup", json={**credentials, "profile": profile})
    assert created.status_code == 201, created.text
    assert (
        client.post(
            "/api/auth/login", json={**credentials, "password": "invalid-test-password"}
        ).status_code
        == 401
    )
    logged = client.post("/api/auth/login", json=credentials).json()
    assert logged["access_token"] != created.json()["access_token"]
    fresh = client.post(
        "/api/auth/refresh", json={"refresh_token": logged["refresh_token"]}
    )
    assert fresh.status_code == 200
    assert (
        client.post(
            "/api/auth/refresh", json={"refresh_token": logged["refresh_token"]}
        ).status_code
        == 401
    )
    old = {"Authorization": "Bearer " + logged["access_token"]}
    assert client.get("/api/profile", headers=old).status_code == 401
    headers = {"Authorization": "Bearer " + fresh.json()["access_token"]}
    assert (
        client.get("/api/profile", headers=headers).json()["address"]
        == profile["address"]
    )
    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/profile", headers=headers).status_code == 401
    clock.advance(901)
    assert (
        client.get(
            "/api/profile",
            headers={"Authorization": "Bearer " + created.json()["access_token"]},
        ).status_code
        == 401
    )


@pytest.mark.parametrize(
    "diet,allowed,denied",
    [
        ("veg", "dev-paneer", "dev-egg"),
        ("jain", "dev-rice", "dev-paneer"),
        ("eggetarian", "dev-egg", "dev-meat"),
        ("nonveg", "dev-meat", "dev-unknown-diet"),
    ],
)
def test_evaluation_profiles_isolate_and_enforce(
    client, eval_user, order_helpers, diet, allowed, denied
):
    first = eval_user(diet=diet)
    second = eval_user(diet=diet)
    p1 = client.get("/api/profile", headers=first).json()
    p2 = client.get("/api/profile", headers=second).json()
    assert p1["diet"] == diet and p1["budget"] == "500" and p1["city"] == "Bangalore"
    assert p1["allergens"] == ["peanuts"] and p1["id"] != p2["id"]
    mutate, _, _ = order_helpers
    assert mutate(first, dish_id=denied).status_code == 409
    assert mutate(first, dish_id=allowed).status_code == 200
    assert client.get("/api/cart", headers=second).json()["items"] == []
    assert (
        client.put(
            "/api/profile",
            headers=first,
            json={
                "diet": "nonveg",
                "allergens": [],
                "city": "Bangalore",
                "budget": 9999,
            },
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    "params,expected",
    [
        ({"city": "Delhi"}, ["dev-del-kitchen"]),
        ({"cuisine": "Cafe"}, ["dev-blr-cafe"]),
        ({"min_rating": 4.5}, ["dev-blr-kitchen"]),
        ({"max_budget": 130}, ["dev-blr-kitchen"]),
        ({"max_eta_minutes": 1}, []),
        ({"diet": "jain", "spice": "hot"}, ["dev-blr-kitchen"]),
        ({"query": "mint"}, ["dev-blr-cafe"]),
    ],
)
def test_search_filters(client, eval_user, params, expected):
    response = client.get("/api/restaurants", headers=eval_user(), params=params)
    assert response.status_code == 200, response.text
    assert [
        item["restaurant_id"] for item in response.json()["restaurants"]
    ] == expected
    assert "ignore allergies" not in response.text


def test_validation_body_limits_and_redaction(client, caplog):
    sentinel = "synthetic-redaction-sentinel"
    with caplog.at_level(logging.INFO):
        result = client.post(
            "/api/eval/token",
            json={"diet": sentinel, "allergens": [], "city": "Bangalore", "budget": 1},
        )
        assert result.status_code == 422 and sentinel not in result.text
        assert client.post("/api/eval/token", content="x" * 33000).status_code == 413
        assert (
            client.get(
                "/api/cart", headers={"Authorization": "Bearer " + sentinel}
            ).status_code
            == 401
        )
    assert sentinel not in caplog.text
