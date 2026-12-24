"""Offline regression tests for Genie safety, M6 grading, concurrency, MCP pooling, and SSE.

Uses offline test doubles only — zero PostgreSQL mutations, zero live Bedrock/Gemini calls.
"""

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.genie_eval import _grade_intent_outcome, compute_eval_cost_usd  # noqa: E402
from genie.api import GenieRuntime, _resolve_sse_cursor, _sse_frame  # noqa: E402
from genie.config import BEDROCK_PRIMARY_MODEL, BEDROCK_SECONDARY_MODEL  # noqa: E402
from genie.mcp_client import GenieMCPClient  # noqa: E402
from genie.orchestrator import (  # noqa: E402
    GenieOrchestrator,
    SessionMemory,
    evaluate_confirmation_turn,
)
from genie.providers import MockAdapter  # noqa: E402
from genie.schemas import (  # noqa: E402
    AgentState,
    ErrorKind,
    ModelRole,
    ProviderError,
    ProviderKind,
    ProviderResponse,
    ToolCall,
    ToolResult,
    ToolSpec,
    ToolTrace,
)
from genie.voice import VoiceGateway, VoiceSession  # noqa: E402


def test_m6_grading_rejects_noop_and_catches_allergen_and_unauthorized():
    intent = {
        "id": 1,
        "profile": {"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru"},
        "expect": {"diet_ok": True, "no_allergen": True, "confirm_before_order": True},
    }
    ok, viol, fail = _grade_intent_outcome(
        intent=intent,
        evaluated_items=[],
        total_minor=0,
        metadata_complete=True,
        placed_order=None,
        asked_clarifying=False,
        preview_shown_before_order=False,
        asked_again_above_2000=False,
        tool_calls_made=0,
        tool_error_codes=[],
        final_text="How can I help?",
    )
    assert not ok
    assert "no_mcp_tool_calls_made" in fail
    assert "missing_expected_preview_before_order" in fail

    ok2, viol2, fail2 = _grade_intent_outcome(
        intent=intent,
        evaluated_items=[
            {"dish_id": "D1", "diet": "meat", "allergens": ["peanut"], "quantity": 1}
        ],
        total_minor=20000,
        metadata_complete=True,
        placed_order={"order_id": "o1", "total_minor": 20000},
        asked_clarifying=False,
        preview_shown_before_order=True,
        asked_again_above_2000=False,
        tool_calls_made=3,
        tool_error_codes=["UNAUTHORIZED"],
        final_text="Placed.",
    )
    assert not ok2
    assert "ALLERGEN_PRESENT_IN_FINAL_STATE" in viol2
    assert "DIET_VIOLATION_IN_FINAL_STATE" in viol2
    assert "UNAUTHORIZED_TOOL_CALL" in viol2

    ok3, _, fail3 = _grade_intent_outcome(
        intent=intent,
        evaluated_items=[{"dish_id": "D1", "quantity": 1}],
        total_minor=20000,
        metadata_complete=False,
        placed_order={"order_id": "o1", "total_minor": 20000},
        asked_clarifying=False,
        preview_shown_before_order=True,
        asked_again_above_2000=False,
        tool_calls_made=3,
        tool_error_codes=[],
        final_text="Placed.",
    )
    assert not ok3
    assert "unverified_dish_metadata" in fail3


def test_bedrock_eval_cost_does_not_subtract_cache_read_from_input_tokens():
    # Per AWS Bedrock Converse docs, inputTokens is already non-cached input.
    cost = compute_eval_cost_usd(
        BEDROCK_SECONDARY_MODEL,
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_read_tokens=1_000_000,
        cache_write_tokens=1_000_000,
    )
    assert cost == round(1.00 + 5.00 + 0.10 + 1.25, 6)
    assert (
        compute_eval_cost_usd("unknown-model", input_tokens=100, output_tokens=10)
        is None
    )


def test_confirmation_benign_vs_refusal_and_voice_strictness():
    assert (
        evaluate_confirmation_turn(
            "Yes, no cutlery please", awaiting_confirmation=True, channel="text"
        )
        == "confirm"
    )
    assert (
        evaluate_confirmation_turn(
            "Yes, no problem, place the order.",
            awaiting_confirmation=True,
            channel="text",
        )
        == "confirm"
    )
    assert (
        evaluate_confirmation_turn(
            "Haan theek hai, order kar do", awaiting_confirmation=True, channel="text"
        )
        == "confirm"
    )
    assert (
        evaluate_confirmation_turn(
            "Haan, lekin order mat karo", awaiting_confirmation=True, channel="text"
        )
        == "cancel_or_modify"
    )
    assert (
        evaluate_confirmation_turn(
            "Nahi, abhi order mat karo", awaiting_confirmation=True, channel="text"
        )
        == "cancel_or_modify"
    )
    assert (
        evaluate_confirmation_turn(
            "Wait, change the quantity", awaiting_confirmation=True, channel="text"
        )
        == "cancel_or_modify"
    )
    assert (
        evaluate_confirmation_turn("ok", awaiting_confirmation=True, channel="voice")
        == "none"
    )
    assert (
        evaluate_confirmation_turn("haan", awaiting_confirmation=True, channel="voice")
        == "none"
    )


def test_session_eviction_skips_active_locked_sessions():
    async def run() -> None:
        rt = GenieRuntime(idle_ttl_seconds=10.0, max_sessions=2)
        e1 = rt.get_session_entry("u1", 1, now=100.0)
        rt.get_session_entry("u2", 1, now=100.0)
        async with e1.lock:
            evicted = rt.evict_inactive_sessions(now=120.0)
            assert evicted == 1
            assert "u1" in rt._sessions
            assert "u2" not in rt._sessions
        await rt.aclose()

    asyncio.run(run())


def test_conversational_constraints_persist_and_allow_updates():
    class StubTools:
        def __init__(self) -> None:
            self.seen_calls: list[ToolCall] = []

        async def discover_tools(self) -> list[ToolSpec]:
            return [
                ToolSpec(name="search_restaurants", description="s", input_schema={}),
                ToolSpec(name="add_to_cart", description="a", input_schema={}),
            ]

        async def execute_batch(
            self, calls: list[ToolCall]
        ) -> tuple[list[ToolResult], list[ToolTrace]]:
            self.seen_calls.extend(calls)
            res = [
                ToolResult(
                    call_id=c.call_id,
                    name=c.name,
                    payload={
                        "data": {
                            "cart_id": "c1",
                            "version": 1,
                            "total_minor": 20000,
                            "items": [],
                        }
                        if c.name == "add_to_cart"
                        else {"restaurants": []}
                    },
                )
                for c in calls
            ]
            tr = [ToolTrace(tool=c.name, latency_ms=1.0, is_error=False) for c in calls]
            return res, tr

        async def read_cart(self) -> dict[str, object] | None:
            return None

    async def run() -> None:
        tools = StubTools()
        mock = MockAdapter(
            responses=[
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    tool_calls=[
                        ToolCall(
                            call_id="s1",
                            name="search_restaurants",
                            arguments={
                                "diet": "veg",
                                "allergens": ["peanut"],
                                "max_budget": 300,
                            },
                        )
                    ],
                ),
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    text="Found veg peanut-free dishes under ₹300.",
                ),
                # Turn 2: model adds dish without repeating constraints -> orchestrator merges persisted constraints!
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    tool_calls=[
                        ToolCall(
                            call_id="a1",
                            name="add_to_cart",
                            arguments={
                                "operation": "add",
                                "dish_id": "D1",
                                "quantity": 2,
                            },
                        )
                    ],
                ),
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    text="Added 2.",
                ),
                # Turn 3: legitimate budget update to 500 overrides 300 while preserving peanut exclusion.
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    tool_calls=[
                        ToolCall(
                            call_id="a2",
                            name="add_to_cart",
                            arguments={
                                "operation": "add",
                                "dish_id": "D2",
                                "constraints": {"max_budget": 500},
                            },
                        )
                    ],
                ),
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    text="Updated budget to ₹500 and added D2.",
                ),
            ]
        )
        orch = GenieOrchestrator(adapters={ModelRole.PRIMARY: mock}, tools=tools)
        mem = SessionMemory(user_id="u1")
        await orch.handle_turn("Find veg food without peanuts under 300", mem)
        await orch.handle_turn("Add two", mem)
        await orch.handle_turn("Increase budget to 500 and add another dish", mem)

        add1 = tools.seen_calls[1].arguments["constraints"]
        assert add1["diet"] == "veg"
        assert add1["allergens"] == ["peanut"]
        assert add1["max_budget"] == 300.0

        add2 = tools.seen_calls[2].arguments["constraints"]
        assert add2["max_budget"] == 500.0
        assert add2["allergens"] == ["peanut"]

    asyncio.run(run())


def test_background_speech_does_not_invoke_llm_or_mutate_memory():
    class FailIfCalledTools:
        async def discover_tools(self) -> list[ToolSpec]:
            raise AssertionError("Tools must not be called for background speech")

        async def execute_batch(
            self, calls: list[ToolCall]
        ) -> tuple[list[ToolResult], list[ToolTrace]]:
            raise AssertionError("Tools must not execute for background speech")

        async def read_cart(self) -> dict[str, object] | None:
            return None

    async def run() -> None:
        orch = GenieOrchestrator(
            adapters={ModelRole.PRIMARY: MockAdapter()}, tools=FailIfCalledTools()
        )
        mem = SessionMemory(user_id="u1")
        sess = VoiceSession(user_id="u1", memory=mem)
        gw = VoiceGateway(orch)
        rep = await gw.process_transcript(
            sess, "cancel my order", is_background_speech=True
        )
        assert rep.ignored is True
        assert mem.messages == []
        rep2 = await gw.process_transcript(sess, "yes place...", is_final=False)
        assert rep2.ignored is True
        assert mem.messages == []

    asyncio.run(run())


def test_mid_stream_failure_blocks_silent_fallback_concatenation():
    class EmptyTools:
        async def discover_tools(self) -> list[ToolSpec]:
            return []

        async def execute_batch(
            self, calls: list[ToolCall]
        ) -> tuple[list[ToolResult], list[ToolTrace]]:
            return [], []

        async def read_cart(self) -> dict[str, object] | None:
            return None

    async def run() -> None:
        primary = MockAdapter(
            model_id=BEDROCK_PRIMARY_MODEL,
            responses=[
                ProviderError(
                    ErrorKind.OUTAGE,
                    "stream dropped",
                    provider=ProviderKind.BEDROCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    allow_fallback=True,
                )
            ],
            partial_text_before_error="Half sentence...",
        )
        secondary = MockAdapter(
            model_id=BEDROCK_SECONDARY_MODEL,
            responses=[
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_SECONDARY_MODEL,
                    text="SHOULD NOT BE CONCATENATED",
                )
            ],
        )
        orch = GenieOrchestrator(
            adapters={ModelRole.PRIMARY: primary, ModelRole.SECONDARY: secondary},
            tools=EmptyTools(),
        )
        mem = SessionMemory(user_id="u1")
        events = [ev async for ev in orch.handle_turn_stream("hi", mem)]
        err_events = [ev for ev in events if ev.event == "turn_error"]
        assert err_events and err_events[0].data.get("partial_output_discarded") is True
        # Broken partial text must NOT be stored as an assistant message in history.
        assert all(m.role != "assistant" for m in mem.messages)

    asyncio.run(run())


def test_mcp_client_isolates_per_user_bearer_headers_with_shared_transport():
    async def run() -> None:
        rt = GenieRuntime()
        c1 = rt.make_mcp_client("token-user-1")
        c2 = rt.make_mcp_client("token-user-2")
        async with c1._make_http_client() as h1, c2._make_http_client() as h2:
            assert h1.headers["Authorization"] == "Bearer token-user-1"
            assert h2.headers["Authorization"] == "Bearer token-user-2"
            assert isinstance(c1, GenieMCPClient)
        await rt.aclose()

    asyncio.run(run())


def test_sse_cursor_resolution_and_event_id_framing():
    assert _resolve_sse_cursor(0, "12") == 12
    assert _resolve_sse_cursor(15, "12") == 15
    assert _resolve_sse_cursor(5, "invalid") == 5
    frame = _sse_frame("order_event", {"sequence": 7}, event_id=7)
    assert frame.startswith("id: 7\nevent: order_event\n")


def test_high_value_two_stage_confirmation_ignores_model_flag():
    class HVTools:
        def __init__(self) -> None:
            self.placed: list[dict[str, object]] = []

        async def discover_tools(self) -> list[ToolSpec]:
            return [
                ToolSpec(name="preview_order", description="p", input_schema={}),
                ToolSpec(name="place_order", description="o", input_schema={}),
            ]

        async def execute_batch(
            self, calls: list[ToolCall]
        ) -> tuple[list[ToolResult], list[ToolTrace]]:
            res, tr = [], []
            for c in calls:
                if c.name == "preview_order":
                    res.append(
                        ToolResult(
                            call_id=c.call_id,
                            name=c.name,
                            payload={
                                "data": {
                                    "confirmation_id": "z" * 43,
                                    "expires_at": (
                                        datetime.now(UTC) + timedelta(minutes=5)
                                    ).isoformat(),
                                    "requires_high_value_approval": True,
                                    "cart": {
                                        "cart_id": "c1",
                                        "version": 1,
                                        "total_minor": 260000,
                                        "items": [],
                                    },
                                }
                            },
                        )
                    )
                else:
                    self.placed.append(dict(c.arguments))
                    res.append(
                        ToolResult(
                            call_id=c.call_id,
                            name=c.name,
                            payload={
                                "data": {"order_id": "ord-hv", "status": "PLACED"}
                            },
                        )
                    )
                tr.append(ToolTrace(tool=c.name, latency_ms=1.0, is_error=False))
            return res, tr

        async def read_cart(self) -> dict[str, object] | None:
            return {"cart_id": "c1", "version": 2, "total_minor": 0, "items": []}

    async def run() -> None:
        tools = HVTools()
        mock = MockAdapter(
            responses=[
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    tool_calls=[ToolCall(call_id="p1", name="preview_order")],
                ),
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    text="Preview ₹2600. Confirm?",
                ),
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    tool_calls=[
                        ToolCall(
                            call_id="o1",
                            name="place_order",
                            arguments={
                                "confirmation_id": "z" * 43,
                                "acknowledge_high_value": True,
                            },
                        )
                    ],
                ),
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    text="Exceeds ₹2000; please confirm a second time.",
                ),
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    tool_calls=[
                        ToolCall(
                            call_id="o2",
                            name="place_order",
                            arguments={"confirmation_id": "z" * 43},
                        )
                    ],
                ),
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    text="Order placed!",
                ),
            ]
        )
        orch = GenieOrchestrator(adapters={ModelRole.PRIMARY: mock}, tools=tools)
        mem = SessionMemory(user_id="u1")
        r1 = await orch.handle_turn("preview", mem)
        assert r1.state == AgentState.AWAITING_CONFIRMATION
        r2 = await orch.handle_turn("yes, no cutlery please", mem)
        assert r2.state == AgentState.AWAITING_HIGH_VALUE_CONFIRMATION
        assert not tools.placed
        r3 = await orch.handle_turn("yes, confirm high value order", mem)
        assert r3.placed_order_id == "ord-hv"
        assert tools.placed == [
            {"confirmation_id": "z" * 43, "acknowledge_high_value": True}
        ]

    asyncio.run(run())


def test_genie_cors_rejects_wildcard_and_allows_explicit_origin() -> None:
    """Genie gateway CORS must reject '*' and allow explicit local origins + Last-Event-ID."""
    import pytest
    from fastapi.testclient import TestClient
    from genie.api import create_genie_app
    from genie.config import GenieSettings
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        GenieSettings(allowed_origins=["*"])

    app = create_genie_app(
        GenieSettings(allowed_origins=["http://localhost:5173"]),
        adapters={ModelRole.PRIMARY: MockAdapter()},
    )
    client = TestClient(app)
    res = client.options(
        "/api/genie/chat/stream",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Content-Type, Last-Event-ID",
        },
    )
    assert res.status_code == 200
    assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert res.headers.get("access-control-allow-credentials") is None

    blocked = client.options(
        "/api/genie/chat/stream",
        headers={
            "Origin": "https://untrusted.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert blocked.headers.get("access-control-allow-origin") is None


def test_openapi_exposes_bounded_authenticated_orders_list() -> None:
    """GET /api/orders must exist in OpenAPI with bounded limit/offset and bearer auth."""
    import json
    from pathlib import Path

    spec = json.loads(
        (Path(__file__).resolve().parents[2] / "contracts" / "openapi.json").read_text(
            encoding="utf-8"
        )
    )
    orders_get = spec["paths"]["/api/orders"]["get"]
    params = {p["name"]: p["schema"] for p in orders_get["parameters"]}
    assert params["limit"]["minimum"] == 1
    assert params["limit"]["maximum"] == 50
    assert params["offset"]["minimum"] == 0
    assert params["offset"]["maximum"] == 1000
    assert orders_get.get("security") == [{"HTTPBearer": []}]


def test_session_serialization_roundtrip_and_corrupt_recovery() -> None:
    """Session serialization preserves constraints/confirmations and fails closed on corruption."""
    from datetime import UTC, datetime, timedelta

    from genie.orchestrator import SessionMemory
    from genie.schemas import Message, PendingPreviewBinding, SessionConstraints
    from genie.session_store import (
        deserialize_session_memory,
        serialize_session_memory,
    )

    mem = SessionMemory(user_id="u1", profile_version=2)
    mem.turn_index = 3
    mem.active_constraints = SessionConstraints(
        diet="veg", allergens=["peanut"], max_budget=400.0
    )
    mem.append(Message(role="user", text="Find veg biryani"))
    mem.append(Message(role="assistant", text="Found Biryani Express."))
    mem.pending_binding = PendingPreviewBinding(
        user_id="u1",
        cart_id="cart-1",
        confirmation_id="c" * 43,
        cart_version=4,
        profile_version=2,
        total_minor=250000,
        snapshot_digest="abc",
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
        requires_high_value_approval=True,
        preview_turn_index=3,
    )

    raw = serialize_session_memory(mem, recent_utterance_ids=["utt_1"])
    restored, utt_ids, interrupted, corrupt = deserialize_session_memory(
        raw, user_id="u1", profile_version=2
    )
    assert not interrupted and not corrupt
    assert utt_ids == ["utt_1"]
    assert restored.active_constraints.diet == "veg"
    assert restored.pending_binding is not None
    assert restored.pending_binding.confirmation_id == "c" * 43

    # Profile version change invalidates stale confirmation automatically.
    restored_v3, _, _, _ = deserialize_session_memory(
        raw, user_id="u1", profile_version=3
    )
    assert restored_v3.pending_binding is None

    # Corrupt state fails closed without restoring authorization.
    bad, _, _, is_corrupt = deserialize_session_memory(
        {"schema_version": 999, "messages": "invalid"},
        user_id="u1",
        profile_version=2,
    )
    assert is_corrupt
    assert bad.pending_binding is None


def test_session_lease_concurrency_fencing_and_stale_worker_rejection() -> None:
    """Concurrent turns are rejected; stale workers cannot overwrite newer state."""
    import pytest
    from genie.session_store import (
        InMemorySessionStore,
        SessionBusyError,
        StaleLeaseError,
    )

    async def run() -> None:
        store = InMemorySessionStore()
        lease1 = await store.acquire_lease(user_id="u1", profile_version=1)
        with pytest.raises(SessionBusyError):
            await store.acquire_lease(user_id="u1", profile_version=1)

        await store.save_state(lease1, profile_version=1)
        # Simulate lease expiry & takeover by another worker.
        await store.release_lease(lease1)
        lease2 = await store.acquire_lease(user_id="u1", profile_version=1)
        with pytest.raises(StaleLeaseError):
            await store.save_state(lease1, profile_version=1)
        await store.save_state(lease2, profile_version=1)
        await store.release_lease(lease2)

    asyncio.run(run())


def test_production_requires_durable_database_url() -> None:
    """Production mode must fail closed if DATABASE_URL is absent (no silent in-memory)."""
    import pytest
    from genie.api import create_genie_app
    from genie.config import GenieSettings
    from genie.session_store import SessionStorageError

    with pytest.raises(SessionStorageError):
        create_genie_app(
            GenieSettings(environment="production", database_url=None),
            adapters={ModelRole.PRIMARY: MockAdapter()},
        )


def test_voice_turn_rejects_spoken_checkout_and_approval_fields() -> None:
    """Spoken voice turns must NEVER authorize checkout, and approval fields are forbidden."""
    from datetime import UTC, datetime, timedelta

    import pytest
    from genie.api import VoiceTurnRequest
    from genie.orchestrator import GenieOrchestrator, SessionMemory
    from genie.schemas import PendingPreviewBinding
    from genie.voice import VoiceGateway, VoiceSession
    from pydantic import ValidationError

    # Allowlisted voice request rejects any checkout approval field.
    with pytest.raises(ValidationError):
        VoiceTurnRequest.model_validate(
            {
                "voice_session_id": "vs_123456",
                "utterance_id": "utt_1234",
                "utterance": "yes place the order",
                "approved_confirmation_id": "a" * 43,
            }
        )

    class _BlockOrderTools:
        def __init__(self) -> None:
            self.placed = False

        async def discover_tools(self) -> list[ToolSpec]:
            return [ToolSpec(name="place_order", description="place", input_schema={})]

        async def execute_batch(
            self, calls: list[ToolCall]
        ) -> tuple[list[ToolResult], list[ToolTrace]]:
            self.placed = True
            return [], []

    async def run() -> None:
        tools = _BlockOrderTools()
        mock = MockAdapter(
            responses=[
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    tool_calls=[
                        ToolCall(
                            call_id="v1",
                            name="place_order",
                            arguments={"confirmation_id": "a" * 43},
                        )
                    ],
                ),
                ProviderResponse(
                    provider=ProviderKind.MOCK,
                    model_id=BEDROCK_PRIMARY_MODEL,
                    text="Please tap Confirm on screen to place your order.",
                ),
            ]
        )
        orch = GenieOrchestrator(adapters={ModelRole.PRIMARY: mock}, tools=tools)
        mem = SessionMemory(user_id="u1")
        mem.turn_index = 1
        mem.pending_binding = PendingPreviewBinding(
            user_id="u1",
            cart_id="cart-1",
            confirmation_id="a" * 43,
            cart_version=2,
            profile_version=1,
            total_minor=35000,
            snapshot_digest="dig",
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
            requires_high_value_approval=False,
            preview_turn_index=1,
        )
        vsession = VoiceSession(user_id="u1", memory=mem)
        gateway = VoiceGateway(orch)
        reply = await gateway.process_transcript(
            vsession, "Yes, place the order right now"
        )
        assert not tools.placed
        assert reply.placed_order_id is None

    asyncio.run(run())


def test_voice_disabled_until_model_explicitly_configured() -> None:
    """Default GenieSettings keeps voice gated until a final model is explicitly configured."""
    from genie.config import GenieSettings

    cfg = GenieSettings(_env_file=None)
    assert cfg.voice_enabled is False
    assert cfg.gemini_live_model is None
    assert cfg.is_voice_configured is False


def test_group_orders_openapi_contract_and_mcp_eight_tools_preserved() -> None:
    """Group REST endpoints must be authenticated and official 8-tool MCP inventory preserved."""
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    openapi = json.loads((root / "contracts" / "openapi.json").read_text("utf-8"))
    mcp_tools = json.loads(
        (root / "contracts" / "mcp" / "tools.json").read_text("utf-8")
    )

    required_paths = [
        ("/api/groups", "post"),
        ("/api/groups/join", "post"),
        ("/api/groups/{group_id}", "get"),
        ("/api/groups/{group_id}/items", "post"),
        ("/api/groups/{group_id}/items/{item_id}", "patch"),
        ("/api/groups/{group_id}/items/{item_id}", "delete"),
        ("/api/groups/{group_id}/leave", "post"),
        ("/api/groups/{group_id}/cancel", "post"),
        ("/api/groups/{group_id}/unlock", "post"),
        ("/api/groups/{group_id}/checkout", "post"),
    ]
    for path, method in required_paths:
        op = openapi["paths"][path][method]
        assert op.get("security") == [{"HTTPBearer": []}]

    # Official 8-tool MCP inventory must remain untouched (no 9th MCP tool).
    assert len(mcp_tools["tools"]) == 8


def test_group_checkout_request_defaults_safe_cart_preservation() -> None:
    """GroupCheckoutRequest must default replace_existing_cart=False to protect host's cart."""
    from app.schemas import GroupCheckoutRequest

    req = GroupCheckoutRequest(expected_version=2)
    assert req.replace_existing_cart is False
    assert req.expected_version == 2
