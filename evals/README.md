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

Runs the official private natural-language intent dataset (`data/private/official-v1/intents.json`, 40 intents; M6 requires ≥25) end-to-end through `GenieOrchestrator` $\rightarrow$ `/mcp`, supporting multi-turn confirmation and >₹2,000 second-confirmation flows.

- **Isolated profiles**: Issues a fresh evaluation user per intent via `POST /api/eval/token` (including profiles omitting `budget`), with bounded concurrency and HTTP `429` backoff (preserving the server's `30/min` per-IP and `120/min` global rate limits).
- **Authoritative grading**: Validates final cart/order outcomes using enriched dish metadata (`diet`, `jain`, `allergens`, `price_minor` from preview/cart or `GET /api/dishes/{dish_id}`), rejecting no-op replies and unverified metadata.
- **Metrics reported**: Total intents, successful intents, task success rate, constraint violations, average MCP tool calls, mean and p50/p95/p99 latency, per-model token usage, evaluation-only Bedrock USD inference cost (computed strictly inside `evals/genie_eval.py` using AWS Bedrock Converse non-cached `inputTokens` + `cacheReadInputTokens` + `cacheWriteInputTokens` + `outputTokens`), and per-case failure reasons.

### Execution Modes (Distinguishing Validation vs. Live Proof)

1. **Dry-run input validation (`--dry-run`)** — Validates `intents.json` structure and prints configuration with zero model or network calls. **Does not score or prove intent success.**
   ```powershell
   $env:PYTHONPATH = "."
   backend\.venv\Scripts\python.exe evals/genie_eval.py --dry-run
   ```
2. **Offline mocked harness check (`--adapter mock`)** — Exercises runner wiring with offline test doubles (zero paid calls; never proof of live LLM quality).
3. **Live M6 Bedrock evaluation (`--adapter bedrock --execute-live`)** — **Scheduled for December 27, 2026** upon explicit inference authorization. Final M6 results remain pending until executed.
   ```powershell
   $env:PYTHONPATH = "."
   backend\.venv\Scripts\python.exe evals/genie_eval.py --adapter bedrock --execute-live --base-url https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws --output evals/reports/m6-live.json
   ```
