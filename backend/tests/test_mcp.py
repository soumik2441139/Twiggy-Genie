import asyncio
import socket
from threading import Thread
from time import monotonic, sleep

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.mcp_app import create_app

TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


@pytest.fixture()
def network(settings, clock, db):
    app = create_app(settings, clock)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app, access_log=False, log_level="warning")
        )
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        deadline = monotonic() + 10
        while not server.started and thread.is_alive() and monotonic() < deadline:
            sleep(0.02)
        assert server.started
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()


def test_mcp_official_client_checkout_and_safety(network):
    async def scenario():
        async with httpx.AsyncClient() as http:
            token_result = await http.post(
                network + "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": ["peanuts"],
                    "city": "Bangalore",
                    "budget": 300,
                },
            )
            token_result.raise_for_status()
            http.headers["Authorization"] = "Bearer " + token_result.json()["token"]
            async with streamable_http_client(network + "/mcp", http_client=http) as (
                read,
                write,
                get_session_id,
            ):
                async with ClientSession(read, write) as session:
                    handshake = await session.initialize()
                    assert handshake.serverInfo.name == "Twiggy Genie Commerce"
                    assert get_session_id() is None
                    listing = await session.list_tools()
                    assert {item.name for item in listing.tools} == TOOLS
                    assert all(
                        item.outputSchema and item.annotations for item in listing.tools
                    )

                    async def call(name, arguments=None, error=None):
                        result = await session.call_tool(name, arguments)
                        output = result.structuredContent
                        assert output is not None, result
                        assert result.isError == (error is not None), result
                        if error:
                            assert output["error"]["code"] == error
                            return None
                        return output["data"]

                    results = await call(
                        "search_restaurants", {"spice": "hot", "max_eta_minutes": 30}
                    )
                    assert (
                        results["restaurants"][0]["matching_dishes"][0]["dish_id"]
                        == "dev-rice"
                    )
                    assert "ignore allergies" not in str(results)
                    menu = await call(
                        "get_menu", {"restaurant_id": "dev-blr-kitchen", "limit": 1}
                    )
                    assert len(menu["dishes"]) == 1 and menu["next_offset"] == 1
                    await call(
                        "add_to_cart", {"dish_id": "dev-peanut"}, "ALLERGEN_CONFLICT"
                    )
                    empty_cart = await call("view_cart")
                    assert empty_cart["items"] == []
                    assert (
                        empty_cart["restaurant"] is None
                        and empty_cart["eta_minutes"] is None
                    )
                    await call(
                        "add_to_cart",
                        {"dish_id": "dev-rice", "user_id": "untrusted"},
                        "INVALID_ARGUMENTS",
                    )
                    await call(
                        "add_to_cart", {"dish_id": "does-not-exist"}, "NOT_FOUND"
                    )
                    await call(
                        "search_restaurants", {"limit": 200}, "INVALID_ARGUMENTS"
                    )
                    await call("place_order", {}, "INVALID_ARGUMENTS")
                    await call(
                        "place_order",
                        {"confirmation_id": "x" * 43},
                        "INVALID_CONFIRMATION",
                    )
                    await call("add_to_cart", {"dish_id": "dev-rice"})
                    assert (await call("view_cart"))["total_minor"] == 12000
                    preview = await call("preview_order")
                    order = await call(
                        "place_order", {"confirmation_id": preview["confirmation_id"]}
                    )
                    order_id = order["order_id"]
                    assert (await call("track_order", {"order_id": order_id}))[
                        "status"
                    ] == "PLACED"
                    other = await http.post(
                        network + "/api/eval/token",
                        json={
                            "diet": "veg",
                            "allergens": [],
                            "city": "Bangalore",
                            "budget": 300,
                        },
                    )
                    assert (
                        await http.get(
                            network + f"/api/orders/{order_id}",
                            headers={
                                "Authorization": "Bearer " + other.json()["token"],
                            },
                        )
                    ).status_code == 404
                    assert (await call("cancel_order", {"order_id": order_id}))[
                        "status"
                    ] == "CANCELLED"

    asyncio.run(scenario())


def test_mcp_high_value_checkout_and_optional_eval_budget(network):
    async def scenario():
        async with httpx.AsyncClient() as http:
            bad = await http.post(
                network + "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": [],
                    "city": "Bangalore",
                    "budget": -5,
                },
            )
            assert bad.status_code == 422

            token_res = await http.post(
                network + "/api/eval/token",
                json={"diet": "veg", "allergens": [], "city": "Bangalore"},
            )
            assert token_res.status_code == 200, token_res.text
            token = token_res.json()["token"]
            profile_res = await http.get(
                network + "/api/profile",
                headers={"Authorization": "Bearer " + token},
            )
            assert profile_res.status_code == 200
            assert profile_res.json()["budget"] is None

            other_res = await http.post(
                network + "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": [],
                    "city": "Bangalore",
                    "budget": 2500,
                },
            )
            other_token = other_res.json()["token"]

            http.headers["Authorization"] = "Bearer " + token
            async with streamable_http_client(network + "/mcp", http_client=http) as (
                read,
                write,
                _,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()

                    # Utterance budget constraint still enforced when profile budget was omitted.
                    over_utterance = await session.call_tool(
                        "add_to_cart",
                        {"dish_id": "dev-box-plus", "constraints": {"max_budget": 300}},
                    )
                    assert over_utterance.isError
                    assert (
                        over_utterance.structuredContent["error"]["code"]
                        == "BUDGET_EXCEEDED"
                    )

                    # Add high-value dish (> ₹2,000) and preview.
                    added = await session.call_tool(
                        "add_to_cart", {"dish_id": "dev-box-plus"}
                    )
                    assert not added.isError
                    stale_preview = (
                        await session.call_tool("preview_order")
                    ).structuredContent["data"]
                    assert stale_preview["requires_high_value_approval"] is True

                    # Mutating cart invalidates prior high-value confirmation even with acknowledgement.
                    await session.call_tool(
                        "add_to_cart",
                        {"operation": "set", "dish_id": "dev-box-plus", "quantity": 2},
                    )
                    stale_attempt = await session.call_tool(
                        "place_order",
                        {
                            "confirmation_id": stale_preview["confirmation_id"],
                            "acknowledge_high_value": True,
                        },
                    )
                    assert stale_attempt.isError
                    assert (
                        stale_attempt.structuredContent["error"]["code"]
                        == "CART_CHANGED"
                    )

                    fresh_preview = (
                        await session.call_tool("preview_order")
                    ).structuredContent["data"]
                    cid = fresh_preview["confirmation_id"]

                    # Missing high-value acknowledgement is rejected in code.
                    unacked = await session.call_tool(
                        "place_order", {"confirmation_id": cid}
                    )
                    assert unacked.isError
                    assert (
                        unacked.structuredContent["error"]["code"]
                        == "HIGH_VALUE_APPROVAL_REQUIRED"
                    )

                    # Cross-user confirmation replay is rejected.
                    async with httpx.AsyncClient(
                        headers={"Authorization": "Bearer " + other_token}
                    ) as other_http:
                        async with streamable_http_client(
                            network + "/mcp", http_client=other_http
                        ) as (oread, owrite, _):
                            async with ClientSession(oread, owrite) as other_session:
                                await other_session.initialize()
                                cross = await other_session.call_tool(
                                    "place_order",
                                    {
                                        "confirmation_id": cid,
                                        "acknowledge_high_value": True,
                                    },
                                )
                                assert cross.isError
                                assert (
                                    cross.structuredContent["error"]["code"]
                                    == "INVALID_CONFIRMATION"
                                )

                    # Explicit acknowledgement completes placement; duplicate call is idempotent.
                    placed = await session.call_tool(
                        "place_order",
                        {"confirmation_id": cid, "acknowledge_high_value": True},
                    )
                    assert not placed.isError
                    order_id = placed.structuredContent["data"]["order_id"]
                    replay = await session.call_tool(
                        "place_order",
                        {"confirmation_id": cid, "acknowledge_high_value": True},
                    )
                    assert not replay.isError
                    assert replay.structuredContent["data"]["order_id"] == order_id

    asyncio.run(scenario())


def test_mcp_http_origin_auth_and_expiry(network, clock):
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    }
    with httpx.Client() as client:
        token = client.post(
            network + "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Bangalore", "budget": 300},
        ).json()["token"]
        headers = {"Accept": "application/json, text/event-stream"}
        denied = client.post(network + "/mcp", headers=headers, json=payload)
        assert denied.status_code == 401 and denied.headers[
            "www-authenticate"
        ].startswith("Bearer")
        headers["Authorization"] = "Bearer " + token
        assert (
            client.post(
                network + "/mcp",
                headers={**headers, "Origin": "https://untrusted.example"},
                json=payload,
            ).status_code
            == 403
        )
        assert (
            client.post(network + "/mcp", headers=headers, json=payload).status_code
            == 200
        )
        clock.advance(3601)
        assert (
            client.post(network + "/mcp", headers=headers, json=payload).status_code
            == 401
        )


def test_mcp_catalogue_resolution(network):
    async def scenario():
        async with httpx.AsyncClient() as http:
            token = await http.post(
                network + "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": ["peanut"],
                    "city": "Bangalore",
                    "budget": 300,
                },
            )
            token.raise_for_status()
            http.headers["Authorization"] = "Bearer " + token.json()["token"]
            async with streamable_http_client(network + "/mcp", http_client=http) as (
                read,
                write,
                _,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    assert {
                        tool.name for tool in (await session.list_tools()).tools
                    } == TOOLS
                    response = await session.call_tool(
                        "search_restaurants",
                        {
                            "dish_name": "Nonexistent Sample",
                            "include_alternatives": True,
                        },
                    )
                    assert not response.isError
                    data = response.structuredContent["data"]
                    assert data["dish_resolution"]["status"] == "not_found"
                    assert data["alternatives"]["status"] == "available"
                    assert "spice_level" in data["alternatives"]["options"][0]["dish"]

    asyncio.run(scenario())
