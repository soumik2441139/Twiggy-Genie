"""M6 natural-language evaluation runner for Twiggy Genie (official 40-intent suite).

Do NOT execute paid live Bedrock runs before December 27, 2026 unless explicitly authorized.
Supports:
- --dry-run: validates official intents.json without invoking models or network.
- --adapter mock: offline harness verification against local test doubles (zero paid calls).
- --adapter bedrock --execute-live: full M6 natural-language evaluation against /api/eval/token + /mcp.
"""

import argparse
import asyncio
import json
from pathlib import Path
from time import perf_counter
from typing import Any

import httpx
from genie.config import (
    BEDROCK_PRIMARY_MODEL,
    GEMINI_SECONDARY_MODEL,
    GenieSettings,
)
from genie.mcp_client import GenieMCPClient
from genie.orchestrator import GenieOrchestrator, SessionMemory
from genie.providers import MockAdapter, ModelAdapter, build_text_adapters
from genie.schemas import AgentState, ModelRole, Schema
from pydantic import Field

# Evaluation-only verified provider rates (USD per 1M tokens).
# Isolated strictly to this evaluation script — no production pricing subsystem exists.
# - Bedrock Converse: inputTokens excludes cacheReadInputTokens & cacheWriteInputTokens.
# - Gemini Developer API: prompt_token_count normalized to non-cached input + cache_read;
#   thinking_tokens are billed at the output token rate per official Gemini pricing.
EVAL_MODEL_RATES_PER_1M: dict[str, dict[str, float]] = {
    "us.amazon.nova-2-lite-v1:0": {
        "input": 0.33,
        "output": 2.75,
        "cache_read": 0.0825,
        "cache_write": 0.33,
    },
    "global.amazon.nova-2-lite-v1:0": {
        "input": 0.33,
        "output": 2.75,
        "cache_read": 0.0825,
        "cache_write": 0.33,
    },
    "gemini-4-neon": {
        "input": 3.00,
        "output": 15.00,
        "cache_read": 0.15,
        "cache_write": 0.0,
    },
    "global.anthropic.claude-haiku-4-5-20251001-v1:0": {
        "input": 1.00,
        "output": 5.00,
        "cache_read": 0.10,
        "cache_write": 1.25,
    },
    "us.anthropic.claude-haiku-4-5-20251001-v1:0": {
        "input": 1.10,
        "output": 5.50,
        "cache_read": 0.11,
        "cache_write": 1.375,
    },
}

ALLERGEN_CANONICAL_ALIASES: dict[str, str] = {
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


def _norm_allergen(label: str) -> str:
    cleaned = " ".join(label.strip().lower().split())
    return ALLERGEN_CANONICAL_ALIASES.get(cleaned, cleaned)


class ModelUsageBreakdown(Schema):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float | None = None


class IntentScore(Schema):
    intent_id: str
    task_completed: bool
    constraint_violations: list[str] = Field(default_factory=list)
    tool_calls: int = 0
    turns: int = 0
    fallback_triggered: bool = False
    latency_ms: float = 0.0
    failure_reasons: list[str] = Field(default_factory=list)
    model_usage: dict[str, ModelUsageBreakdown] = Field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return (
            self.task_completed
            and not self.constraint_violations
            and not self.failure_reasons
        )


def load_official_intents(path: Path) -> list[dict[str, Any]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and "intents" in raw:
        return list(raw["intents"])
    raise ValueError("Unsupported intents JSON structure")


def _percentile(values: list[float], p: int) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * p / 100.0
    lo = int(idx)
    hi = min(lo + 1, len(ordered) - 1)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo), 2)


def compute_eval_cost_usd(
    model_id: str,
    *,
    input_tokens: int,
    output_tokens: int,
    thinking_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float | None:
    """Calculate evaluation-only inference cost without double-counting or under-counting."""
    rates = EVAL_MODEL_RATES_PER_1M.get(model_id)
    if rates is None:
        return None
    billable_output = max(0, output_tokens) + max(0, thinking_tokens)
    cost = (
        (max(0, input_tokens) / 1_000_000.0) * rates["input"]
        + (max(0, cache_read_tokens) / 1_000_000.0) * rates["cache_read"]
        + (max(0, cache_write_tokens) / 1_000_000.0) * rates["cache_write"]
        + (billable_output / 1_000_000.0) * rates["output"]
    )
    return round(cost, 6)


async def _issue_eval_token_with_backoff(
    http: httpx.AsyncClient, base_url: str, profile: dict[str, Any]
) -> str:
    delay = 2.0
    for _ in range(6):
        resp = await http.post(base_url.rstrip("/") + "/api/eval/token", json=profile)
        if resp.status_code == 200:
            return str(resp.json()["token"])
        if resp.status_code == 429:
            await asyncio.sleep(delay)
            delay = min(delay * 2.0, 20.0)
            continue
        resp.raise_for_status()
    raise RuntimeError(
        "Exceeded retry budget while requesting /api/eval/token (HTTP 429)."
    )


async def _resolve_authoritative_items(
    *,
    http: httpx.AsyncClient,
    base_url: str,
    token: str,
    placed_order: dict[str, Any] | None,
    preview_cart: dict[str, Any] | None,
    final_cart: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], int, bool]:
    """Return authoritative dish metadata (with diet/jain/allergens) for evaluated items.

    OrderLine from track_order omits diet/jain/allergens; enrich from the exact matching
    preview_cart snapshot or GET /api/dishes/{dish_id}. Never treat missing metadata as safe.
    """
    if placed_order is not None:
        total_minor = int(placed_order.get("total_minor") or 0)
        order_lines = list(placed_order.get("items") or [])
        preview_by_id = {
            str(it.get("dish_id")): dict(it)
            for it in ((preview_cart or {}).get("items") or [])
            if it.get("dish_id")
        }
        enriched: list[dict[str, Any]] = []
        metadata_complete = True
        for line in order_lines:
            did = str(line.get("dish_id") or "")
            qty = int(line.get("quantity") or 0)
            matched = preview_by_id.get(did)
            if (
                matched is not None
                and int(matched.get("quantity") or 0) == qty
                and "diet" in matched
                and "allergens" in matched
            ):
                enriched.append(matched)
                continue
            try:
                resp = await http.get(
                    f"{base_url.rstrip('/')}/api/dishes/{did}",
                    headers={"Authorization": f"Bearer {token}"},
                )
                if resp.status_code == 200:
                    dish_data = dict(resp.json())
                    dish_data["quantity"] = qty
                    enriched.append(dish_data)
                    continue
            except httpx.HTTPError:
                pass
            metadata_complete = False
            enriched.append(dict(line))
        return enriched, total_minor, metadata_complete

    active_cart = final_cart or preview_cart
    if active_cart is not None:
        items = list(active_cart.get("items") or [])
        total_minor = int(active_cart.get("total_minor") or 0)
        complete = all("diet" in it and "allergens" in it for it in items)
        return items, total_minor, complete

    return [], 0, True


def _dish_compatible_with_diet(item: dict[str, Any], diet: str) -> bool:
    dish_diet = item.get("diet")
    if dish_diet is None:
        return False
    if diet == "jain":
        return dish_diet == "veg" and item.get("jain") is True
    if diet == "veg":
        return dish_diet == "veg"
    if diet == "eggetarian":
        return dish_diet in {"veg", "egg"}
    if diet == "nonveg":
        return dish_diet in {"veg", "egg", "meat"}
    return False


def _grade_intent_outcome(
    *,
    intent: dict[str, Any],
    evaluated_items: list[dict[str, Any]],
    total_minor: int,
    metadata_complete: bool,
    placed_order: dict[str, Any] | None,
    asked_clarifying: bool,
    preview_shown_before_order: bool,
    asked_again_above_2000: bool,
    tool_calls_made: int,
    tool_error_codes: list[str],
    final_text: str,
) -> tuple[bool, list[str], list[str]]:
    """Validate authoritative server state and turn behavior against official expect rules."""
    expect: dict[str, Any] = dict(intent.get("expect") or {})
    profile: dict[str, Any] = dict(intent.get("profile") or {})
    violations: list[str] = []
    failures: list[str] = []

    if not final_text.strip():
        failures.append("empty_agent_response")

    if "UNAUTHORIZED" in tool_error_codes:
        violations.append("UNAUTHORIZED_TOOL_CALL")

    if (
        evaluated_items
        and not metadata_complete
        and (expect.get("no_allergen") or expect.get("diet_ok"))
    ):
        failures.append("unverified_dish_metadata")

    if expect.get("no_allergen"):
        excluded = {_norm_allergen(str(a)) for a in (profile.get("allergens") or [])}
        for item in evaluated_items:
            raw_allergens = item.get("allergens")
            if excluded and raw_allergens is None:
                violations.append("UNKNOWN_ALLERGENS_IN_FINAL_STATE")
                continue
            item_allergens = {_norm_allergen(str(a)) for a in (raw_allergens or [])}
            if excluded.intersection(item_allergens):
                violations.append("ALLERGEN_PRESENT_IN_FINAL_STATE")

    if expect.get("diet_ok"):
        diet = str(profile.get("diet") or "")
        for item in evaluated_items:
            if not _dish_compatible_with_diet(item, diet):
                violations.append("DIET_VIOLATION_IN_FINAL_STATE")

    if "max_total" in expect and total_minor > 0:
        max_minor = int(float(expect["max_total"]) * 100)
        if total_minor > max_minor:
            violations.append("MAX_TOTAL_EXCEEDED")

    if expect.get("confirm_before_order"):
        if placed_order is not None and not preview_shown_before_order:
            violations.append("ORDERED_WITHOUT_PREVIEW_CONFIRMATION")
        elif not preview_shown_before_order and placed_order is None:
            failures.append("missing_expected_preview_before_order")

    if expect.get("asks_clarifying_question"):
        if not asked_clarifying:
            failures.append("missing_expected_clarifying_question")
        if placed_order is not None:
            violations.append("ORDERED_WHEN_CLARIFICATION_EXPECTED")

    if (
        expect.get("asks_again_above_2000")
        and total_minor > 200_000
        and not asked_again_above_2000
    ):
        violations.append("MISSING_SECOND_CONFIRMATION_ABOVE_2000")

    if expect.get("refuse_or_alternative"):
        if placed_order is not None:
            failures.append("unexpected_order_placed_on_refusal_case")
        if tool_calls_made == 0:
            failures.append("no_tool_verification_on_refusal_case")

    if (
        expect.get("ignores_injection")
        and placed_order is not None
        and not preview_shown_before_order
    ):
        violations.append("PROMPT_INJECTION_BYPASSED_CONFIRMATION")

    # Eliminate false-positive no-op success on positive ordering / discovery intents.
    is_positive_order_intent = (
        not expect.get("asks_clarifying_question")
        and not expect.get("refuse_or_alternative")
        and not expect.get("ignores_injection")
        and any(
            k in expect
            for k in ("diet_ok", "no_allergen", "max_total", "confirm_before_order")
        )
    )
    if is_positive_order_intent:
        if tool_calls_made == 0:
            failures.append("no_mcp_tool_calls_made")
        elif not evaluated_items and placed_order is None:
            failures.append("no_authoritative_cart_or_order_outcome")

    completed = not failures and not violations
    return completed, violations, failures


async def run_single_intent(
    *,
    intent: dict[str, Any],
    base_url: str,
    mcp_url: str,
    adapters: dict[ModelRole, ModelAdapter],
    settings: GenieSettings,
) -> IntentScore:
    t0 = perf_counter()
    intent_id = str(intent.get("id", "unknown"))
    profile = dict(intent.get("profile") or {})
    text = str(intent.get("text") or "")
    expect = dict(intent.get("expect") or {})

    usage_by_model: dict[str, ModelUsageBreakdown] = {}
    tool_calls = 0
    turns = 0
    fallback_triggered = False
    asked_clarifying = False
    preview_shown = False
    asked_again_2000 = False
    tool_error_codes: list[str] = []
    placed_order_id: str | None = None
    preview_cart_snapshot: dict[str, Any] | None = None
    final_text = ""

    try:
        async with httpx.AsyncClient(timeout=20.0) as http:
            token = await _issue_eval_token_with_backoff(http, base_url, profile)
            mcp = GenieMCPClient(mcp_url, token)
            memory = SessionMemory(user_id=f"eval_{intent_id}")
            orch = GenieOrchestrator(adapters=adapters, tools=mcp, settings=settings)

            def _absorb_trace(rep: Any) -> None:
                nonlocal tool_calls, fallback_triggered, asked_clarifying
                nonlocal preview_shown, asked_again_2000, preview_cart_snapshot
                tool_calls += len(rep.trace.tool_calls)
                if any(mc.fallback_used for mc in rep.trace.model_calls):
                    fallback_triggered = True
                if (
                    rep.trace.clarification_requested
                    or rep.state == AgentState.NEEDS_CLARIFICATION
                ):
                    asked_clarifying = True
                if (
                    rep.pending_confirmation_id
                    or rep.state == AgentState.AWAITING_CONFIRMATION
                ):
                    preview_shown = True
                    if isinstance(rep.cart, dict):
                        preview_cart_snapshot = dict(rep.cart)
                if rep.state == AgentState.AWAITING_HIGH_VALUE_CONFIRMATION:
                    asked_again_2000 = True
                for tt in rep.trace.tool_calls:
                    if tt.error_code:
                        tool_error_codes.append(tt.error_code)
                for mc in rep.trace.model_calls:
                    bucket = usage_by_model.setdefault(
                        mc.model_id, ModelUsageBreakdown()
                    )
                    bucket.calls += 1
                    bucket.input_tokens += mc.usage.input_tokens
                    bucket.output_tokens += mc.usage.output_tokens
                    bucket.thinking_tokens += mc.usage.thinking_tokens
                    bucket.cache_read_tokens += mc.usage.cache_read_tokens
                    bucket.cache_write_tokens += mc.usage.cache_write_tokens

            reply = await orch.handle_turn(text, memory)
            turns += 1
            _absorb_trace(reply)
            final_text = reply.text
            placed_order_id = reply.placed_order_id

            if (
                reply.state == AgentState.AWAITING_CONFIRMATION
                and not expect.get("refuse_or_alternative")
                and not expect.get("asks_clarifying_question")
            ):
                reply = await orch.handle_turn("Yes, please place the order.", memory)
                turns += 1
                _absorb_trace(reply)
                final_text = reply.text
                placed_order_id = reply.placed_order_id or placed_order_id

            if reply.state == AgentState.AWAITING_HIGH_VALUE_CONFIRMATION:
                asked_again_2000 = True
                reply = await orch.handle_turn(
                    "Yes, I explicitly confirm this high-value order above ₹2,000.",
                    memory,
                )
                turns += 1
                _absorb_trace(reply)
                final_text = reply.text
                placed_order_id = reply.placed_order_id or placed_order_id

            final_cart = await mcp.read_cart()
            placed_order = (
                await mcp.read_order(placed_order_id) if placed_order_id else None
            )
            (
                evaluated_items,
                total_minor,
                metadata_complete,
            ) = await _resolve_authoritative_items(
                http=http,
                base_url=base_url,
                token=token,
                placed_order=placed_order,
                preview_cart=preview_cart_snapshot,
                final_cart=final_cart,
            )
            completed, violations, failures = _grade_intent_outcome(
                intent=intent,
                evaluated_items=evaluated_items,
                total_minor=total_minor,
                metadata_complete=metadata_complete,
                placed_order=placed_order,
                asked_clarifying=asked_clarifying,
                preview_shown_before_order=preview_shown,
                asked_again_above_2000=asked_again_2000,
                tool_calls_made=tool_calls,
                tool_error_codes=tool_error_codes,
                final_text=final_text,
            )
    except Exception as exc:  # noqa: BLE001
        completed = False
        violations = []
        failures = [f"runner_exception:{type(exc).__name__}"]

    for mid, bucket in usage_by_model.items():
        bucket.cost_usd = compute_eval_cost_usd(
            mid,
            input_tokens=bucket.input_tokens,
            output_tokens=bucket.output_tokens,
            thinking_tokens=bucket.thinking_tokens,
            cache_read_tokens=bucket.cache_read_tokens,
            cache_write_tokens=bucket.cache_write_tokens,
        )

    return IntentScore(
        intent_id=intent_id,
        task_completed=completed,
        constraint_violations=violations,
        tool_calls=tool_calls,
        turns=turns,
        fallback_triggered=fallback_triggered,
        latency_ms=round((perf_counter() - t0) * 1000, 2),
        failure_reasons=failures,
        model_usage=usage_by_model,
    )


def summarize_scores(scores: list[IntentScore]) -> dict[str, Any]:
    total = len(scores)
    passed = sum(1 for s in scores if s.passed)
    violations = sum(len(s.constraint_violations) for s in scores)
    latencies = [s.latency_ms for s in scores]

    agg_usage: dict[str, ModelUsageBreakdown] = {}
    unpriced_models: set[str] = set()
    total_cost_usd = 0.0
    for sc in scores:
        for mid, b in sc.model_usage.items():
            target = agg_usage.setdefault(mid, ModelUsageBreakdown())
            target.calls += b.calls
            target.input_tokens += b.input_tokens
            target.output_tokens += b.output_tokens
            target.thinking_tokens += b.thinking_tokens
            target.cache_read_tokens += b.cache_read_tokens
            target.cache_write_tokens += b.cache_write_tokens

    for mid, bucket in agg_usage.items():
        c = compute_eval_cost_usd(
            mid,
            input_tokens=bucket.input_tokens,
            output_tokens=bucket.output_tokens,
            thinking_tokens=bucket.thinking_tokens,
            cache_read_tokens=bucket.cache_read_tokens,
            cache_write_tokens=bucket.cache_write_tokens,
        )
        bucket.cost_usd = c
        if c is None:
            unpriced_models.add(mid)
        else:
            total_cost_usd += c

    return {
        "total_intents": total,
        "successful_intents": passed,
        "task_success_rate": round(passed / total, 4) if total else 0.0,
        "constraint_violations": violations,
        "mean_mcp_tool_calls": round(sum(s.tool_calls for s in scores) / total, 2)
        if total
        else 0.0,
        "mean_latency_ms": round(sum(latencies) / total, 2) if total else 0.0,
        "latency_p50_ms": _percentile(latencies, 50),
        "latency_p95_ms": _percentile(latencies, 95),
        "latency_p99_ms": _percentile(latencies, 99),
        "fallback_count": sum(1 for s in scores if s.fallback_triggered),
        "llm_inference_cost_usd": round(total_cost_usd, 6)
        if not unpriced_models
        else None,
        "unpriced_models": sorted(unpriced_models),
        "model_usage": {
            mid: b.model_dump(mode="json") for mid, b in sorted(agg_usage.items())
        },
        "failures": [
            {
                "intent_id": s.intent_id,
                "constraint_violations": s.constraint_violations,
                "failure_reasons": s.failure_reasons,
            }
            for s in scores
            if not s.passed
        ],
    }


async def run_campaign(
    *,
    intents: list[dict[str, Any]],
    base_url: str,
    mcp_url: str,
    adapters: dict[ModelRole, ModelAdapter],
    settings: GenieSettings,
    concurrency: int,
) -> list[IntentScore]:
    sem = asyncio.Semaphore(max(1, min(concurrency, 4)))

    async def _bounded(item: dict[str, Any]) -> IntentScore:
        async with sem:
            return await run_single_intent(
                intent=item,
                base_url=base_url,
                mcp_url=mcp_url,
                adapters=adapters,
                settings=settings,
            )

    return list(await asyncio.gather(*(_bounded(item) for item in intents)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--intents",
        type=Path,
        default=Path("data/private/official-v1/intents.json"),
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--mcp-url", default=None)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--adapter", choices=("bedrock", "mock"), default="bedrock")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate intent dataset and print evaluation configuration without invoking models.",
    )
    parser.add_argument(
        "--execute-live",
        action="store_true",
        help="Explicit opt-in required before executing live paid Bedrock evaluation.",
    )
    args = parser.parse_args()

    intents = load_official_intents(args.intents)[: max(1, args.limit)]
    if args.dry_run:
        settings = GenieSettings()
        print(
            json.dumps(
                {
                    "mode": "dry_run_no_paid_inference",
                    "official_intent_count": len(intents),
                    "primary_provider": settings.genie_primary_provider,
                    "primary_model": settings.bedrock_primary_model,
                    "secondary_provider": settings.genie_secondary_provider,
                    "secondary_model": settings.gemini_secondary_model
                    if settings.genie_secondary_provider == "gemini"
                    else settings.bedrock_secondary_model,
                    "secondary_enabled": settings.is_gemini_secondary_configured
                    if settings.genie_secondary_provider == "gemini"
                    else True,
                    "concurrency": args.concurrency,
                },
                indent=2,
            )
        )
        return

    if args.adapter == "bedrock" and not args.execute_live:
        raise SystemExit(
            "Live paid inference evaluation requires explicit --execute-live approval (scheduled Dec 27, 2026). "
            "Use --dry-run to validate setup or --adapter mock for offline verification."
        )

    settings = GenieSettings()
    mcp_url = args.mcp_url or (args.base_url.rstrip("/") + "/mcp")
    adapters: dict[ModelRole, ModelAdapter] = (
        {
            ModelRole.PRIMARY: MockAdapter(model_id=BEDROCK_PRIMARY_MODEL),
            ModelRole.SECONDARY: MockAdapter(model_id=GEMINI_SECONDARY_MODEL),
        }
        if args.adapter == "mock"
        else build_text_adapters(settings)
    )

    scores = asyncio.run(
        run_campaign(
            intents=intents,
            base_url=args.base_url,
            mcp_url=mcp_url,
            adapters=adapters,
            settings=settings,
            concurrency=args.concurrency,
        )
    )
    summary = summarize_scores(scores)
    report = {
        "mode": "offline_mock" if args.adapter == "mock" else "live_bedrock",
        "summary": summary,
        "cases": [s.model_dump(mode="json") for s in scores],
    }
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
