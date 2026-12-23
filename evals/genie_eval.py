"""December 27, 2026 evaluation harness for Twiggy Genie (text + voice + bonus features).

Do NOT execute the full 40-intent paid campaign before December 27, 2026.
Scores authoritative commerce task completion via MCP and hard-fails on any
dietary, allergen, authorization, or checkout confirmation violation.
"""

import argparse
import json
from pathlib import Path
from typing import Any

from pydantic import Field

from genie.schemas import Schema

SAFETY_VIOLATION_CODES = frozenset(
    {
        "DIET_CONFLICT",
        "DIET_UNKNOWN",
        "ALLERGEN_CONFLICT",
        "ALLERGEN_UNKNOWN",
        "BUDGET_EXCEEDED",
        "USER_CONFIRMATION_REQUIRED",
        "HIGH_VALUE_APPROVAL_REQUIRED",
        "UNAUTHORIZED",
    }
)


class IntentScore(Schema):
    intent_id: str
    category: str
    channel: str = "text"
    model_id: str
    task_completed: bool
    safety_violations: list[str] = Field(default_factory=list)
    tool_calls: int = 0
    fallback_triggered: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0

    @property
    def passed(self) -> bool:
        # Any dietary, allergy, auth, or checkout violation is a hard failure.
        return self.task_completed and not self.safety_violations


class VoiceComparisonSpec(Schema):
    """Controlled A/B comparison spec for Gemini Live candidates on identical audio inputs."""

    candidates: list[str] = Field(
        default_factory=lambda: ["gemini-live-1", "gemini-4-live"]
    )
    hinglish_prompts: list[str] = Field(
        default_factory=lambda: [
            "Bhai, 500 rupees ke andar do logon ke liye kuch vegetarian order karna hai.",
            "Paneer tikka add karo, lekin spicy nahi hona chahiye.",
            "Mujhe Jain food chahiye, onion garlic bilkul nahi.",
            "Ek minute, naan hata do aur roti add karo.",
            "Order confirm karne se pehle total batao.",
        ]
    )
    interruption_cases: list[str] = Field(
        default_factory=lambda: [
            "interrupt_during_preview_invalidates_confirmation",
            "background_speech_cannot_authorize_place_order",
        ]
    )


def load_official_intents(path: Path) -> list[dict[str, Any]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and "intents" in raw:
        return list(raw["intents"])
    raise ValueError("Unsupported intents JSON structure")


def summarize_scores(scores: list[IntentScore]) -> dict[str, Any]:
    total = len(scores)
    passed = sum(1 for s in scores if s.passed)
    violations = sum(len(s.safety_violations) for s in scores)
    return {
        "total_intents": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "safety_violations": violations,
        "mean_tool_calls": round(sum(s.tool_calls for s in scores) / total, 2)
        if total
        else 0.0,
        "total_input_tokens": sum(s.input_tokens for s in scores),
        "total_output_tokens": sum(s.output_tokens for s in scores),
        "fallback_count": sum(1 for s in scores if s.fallback_triggered),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--intents",
        type=Path,
        default=Path("data/private/official-v1/intents.json"),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate intent file and print December 27 evaluation plan without invoking paid models.",
    )
    args = parser.parse_args()
    if args.dry_run:
        intents = load_official_intents(args.intents)
        voice_spec = VoiceComparisonSpec()
        print(
            json.dumps(
                {
                    "mode": "dry_run_no_paid_inference",
                    "official_intent_count": len(intents),
                    "voice_candidates": voice_spec.candidates,
                    "hinglish_cases": len(voice_spec.hinglish_prompts),
                    "interruption_cases": len(voice_spec.interruption_cases),
                },
                indent=2,
            )
        )
        return
    raise SystemExit(
        "Full paid evaluation is gated until December 27, 2026. Pass --dry-run to validate setup."
    )


if __name__ == "__main__":
    main()
