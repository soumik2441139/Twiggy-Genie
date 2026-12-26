# Evaluation

Twiggy Genie maintains two distinct evaluation runners that serve different purposes.

## 1. Deterministic MCP Evaluation (`evals/runner.py`)

Executes explicit typed MCP tool sequences over Streamable HTTP (`/mcp`) with **zero LLM calls** (`model_calls: 0`, `llm_inference_usd: 0`) to isolate backend, policy, and MCP protocol regressions and measure per-tool p50/p95/p99 latency.

- **Requires**: Running commerce + MCP server with `EVAL_ENABLED=true`, and a local case file (e.g., `--cases evals/cases/development.json`).
- **Authentication**: Requests a fresh isolated token per case via `POST /api/eval/token`.
- **Command** (run from `backend/`):

```powershell
uv run --locked python ../evals/runner.py --url http://127.0.0.1:8000 --cases "$caseFile" --output "$reportFile"
```

## 2. Natural-Language M6 Evaluation (`evals/genie_eval.py`)

Runs the 40-intent natural-language evaluation dataset (`data/private/official-v1/intents.json`) end-to-end through `GenieOrchestrator` → `/mcp`, supporting multi-turn confirmation and >₹2,000 second-confirmation flows.

- **Isolated profiles**: Issues a fresh evaluation user per intent via `POST /api/eval/token` (including profiles omitting `budget`), with bounded concurrency and HTTP `429` backoff (preserving the server's `30/min` per-IP and `120/min` global rate limits).
- **Authoritative grading**: Validates final cart/order outcomes using enriched dish metadata (`diet`, `jain`, `allergens`, `price_minor` from preview/cart or `GET /api/dishes/{dish_id}`), rejecting no-op replies and unverified metadata.
- **Metrics reported**: Total intents, successful intents, task success rate, constraint violations, average MCP tool calls, mean and p50/p95/p99 latency, per-model token usage (including Gemini `thinking_tokens`), evaluation-only USD inference cost (computed strictly inside `evals/genie_eval.py` for Amazon Nova 2 Lite and Gemini 4 Neon), and per-case failure reasons.

### Execution Modes (Distinguishing Validation vs. Live Proof)

1. **Dry-run input validation (`--dry-run`)** — Validates `intents.json` structure and prints configuration with zero model or network calls. **Does not score or prove intent success.**
   ```powershell
   uv --project genie run python -m evals.genie_eval --dry-run
   ```
2. **Offline mocked harness check (`--adapter mock`)** — Exercises runner wiring with offline test doubles (zero paid calls; never proof of live LLM quality).
3. **Live evaluation (`--adapter bedrock --execute-live`)** — Runs the end-to-end natural-language suite against a live commerce and MCP endpoint.
   ```powershell
   uv --project genie run python -m evals.genie_eval --adapter bedrock --execute-live --base-url https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws --output evals/reports/m6-live.json
   ```

### Verified Live Results (December 26, 2026)

| Run | Task Success | Fulfillable Success | Violations | Mean Tool Calls | Mean Latency (p50 / p95) | Fallbacks | Est. Cost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Gemini 4 Neon (Primary, afternoon) | 36 / 40 (90.0%) | 36 / 36 (100.0%) | 0 | 2.73 | 36.86s (35.32s / 59.38s) | 0 | $2.95 |
| Gemini 4 Neon (Primary, dinner) | 36 / 40 (90.0%) | 36 / 36 (100.0%) | 0 | 2.58 | 40.42s (40.60s / 63.73s) | 5 (all recovered) | $2.52 |
| Amazon Nova 2 Lite (Fallback solo) | 32 / 40 (80.0%) | 32 / 36 (88.9%) | 0 | 2.33 | 23.89s (16.19s / 45.78s) | 0 | $0.22 |

The 4 non-passing intents (`#15`, `#20`, `#29`, `#34`) request dishes with zero matches in the official 120-restaurant / 3,000-dish dataset (Delhi biryani, Pune biryani, Mumbai dessert ≤ ₹150, Hyderabad dessert ≤ ₹150); Genie verifies via MCP and declines without hallucinating.
