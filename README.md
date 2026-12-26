# Twiggy Genie

Food delivery backend, remote MCP server, and conversational web app for six Indian cities.

Users can order food from any MCP client (Claude Web/Desktop, ChatGPT, Gemini, MCP Inspector) or through the Genie web app in English, Hindi, or Hinglish, with dietary, allergen, budget, and confirmation checks enforced in server code.

## Live Links

- **Web App**: https://twiggy-genie-4di.pages.dev
- **Commerce API**: https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws
- **MCP Endpoint**: https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws/mcp
- **Genie Chat & Voice Gateway**: https://a77ogzgp2ckusosb4jpuzbdg7m0qxsrk.lambda-url.us-east-1.on.aws

Health checks: `GET /health/live` and `GET /health/ready` on both services.

## Stack

- **Commerce & MCP (`backend/`)**: Python 3.12, FastAPI, SQLAlchemy 2, Alembic, official Python MCP SDK (`mcp==1.30.0`), Neon PostgreSQL 16 (120 restaurants, 3,000 dishes).
- **Genie Gateway (`genie/`)**: FastAPI with SSE streaming on AWS Lambda (`RESPONSE_STREAM` + Lambda Web Adapter), Gemini 4 Neon (primary via Gemini Developer API), Amazon Nova 2 Lite (fallback via Bedrock), and Gemini Live (`gemini-live-1`, push-to-talk WebRTC voice).
- **Frontend (`frontend/`)**: React 19, Vite, TypeScript, Tailwind CSS, hosted on Cloudflare Pages.

## Getting a Test Token & Connecting via MCP

Create an isolated user and bearer token with `POST /api/eval/token` (`diet`: `veg`, `jain`, `eggetarian`, or `nonveg`; `budget` is optional, in INR):

```powershell
$body = @{ diet = 'veg'; allergens = @('peanuts'); city = 'Bengaluru'; budget = 500 } | ConvertTo-Json
$eval = Invoke-RestMethod -Method Post -Uri https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws/api/eval/token -ContentType application/json -Body $body
$headers = @{ Authorization = "Bearer $($eval.token)" }
Invoke-RestMethod -Uri https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws/api/profile -Headers $headers
```

Pass the same `Authorization: Bearer <token>` header to `/mcp` (Streamable HTTP). Regular users can sign up and log in with `POST /api/auth/signup` and `POST /api/auth/login`. Remote web clients such as Claude Web (`claude.ai`) and ChatGPT Web can also connect directly to `/mcp` using built-in stateless **OAuth 2.1 (PKCE `S256` + Dynamic Client Registration)** via `/.well-known/oauth-protected-resource` and `/.well-known/oauth-authorization-server`. Full schemas are in [contracts/openapi.json](contracts/openapi.json) and [contracts/mcp/tools.json](contracts/mcp/tools.json).

### MCP Tools

| Tool | What it does |
| --- | --- |
| `search_restaurants` | Search open restaurants by city, cuisine, diet, Jain, allergens, budget, spice, rating, and ETA |
| `get_menu` | Browse eligible dishes for a restaurant |
| `add_to_cart` | Add, update, remove, replace, or clear cart items with server-side diet/allergen/budget checks |
| `view_cart` | View current cart items, server-calculated totals, version, and warnings |
| `preview_order` | Revalidate the cart and return an expiring `confirmation_id` and `requires_high_value_approval` flag |
| `place_order` | Place an order using `confirmation_id` (`acknowledge_high_value=true` required above ₹2,000) |
| `track_order` | Advance due order-status steps and return current status and history |
| `cancel_order` | Cancel an owned `PLACED` or `ACCEPTED` order |

## Feature Status

| Area | Status | Details |
| --- | --- | --- |
| **M1 Auth & Profile** | Live | Email/password signup & login, Argon2id hashing, opaque bearer + refresh tokens (SHA-256 hashed), per-user isolation, diet (`veg`, `jain`, `eggetarian`, `nonveg`), allergens, city, default budget |
| **M2 Commerce API** | Live | 120 restaurants, 3,000 dishes, filters + distance-based ETA, closed-restaurant blocking, simulated order lifecycle (`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED`) |
| **M3 Remote MCP Server** | Live | Streamable HTTP at `/mcp`, all 8 typed tools, Bearer auth + OAuth 2.1 (PKCE `S256` + DCR), verified in Claude Web; `place_order` requires unexpired server-issued `confirmation_id` |
| **M4 Genie Agent** | Live | Multi-turn edits, clarifying questions on ambiguous requests, mandatory preview + explicit confirmation before ordering |
| **M5 Deterministic Guardrails** | Live | Server-side allergen/diet/budget/closed-kitchen enforcement, high-value (> ₹2,000) re-confirmation, prompt-injection stripping on restaurant descriptions |
| **M6 Evaluation Suite** | Live | Reproducible 40-intent end-to-end runner (`evals/genie_eval.py`) reporting task success, constraint violations, tool calls, latency, and cost |
| **G1–G3 Streaming, Memory & Tracking** | Live | SSE token streaming + visible tool-call trace, persistent preference memory from delivered orders, live SSE order-status updates in chat |
| **Bonus: Voice, Hinglish, Group Orders, Context** | Live | Push-to-talk WebRTC voice (`gemini-live-1`), English/Hindi/Hinglish matching, shareable group order links, time-of-day + live weather suggestions |

## Local Development

### 1. Commerce & MCP Backend

1. Install Python 3.12, `uv`, and PostgreSQL 16+.
2. Copy `.env.example` to `.env` and fill in `DATABASE_URL` (and Bedrock / `GEMINI_API_KEY` if running Genie locally).
3. Start the backend:

```powershell
cd backend
uv sync --locked --python 3.12
uv run --locked alembic upgrade head
uv run --locked python -m app.ingest --official-json "<path-to-catalogue>"
uv run --locked uvicorn app.mcp_app:create_app --factory --reload
```

### 2. Genie Streaming Gateway

```powershell
uvicorn genie.api:create_genie_app --factory --port 8010 --reload
```

### 3. Frontend

```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

Frontend `.env` only holds public API URLs (`VITE_COMMERCE_API_URL`, `VITE_GENIE_API_URL`) — never put secrets in `VITE_*` variables.

## Checks & Evaluation

```powershell
cd backend
uv run --locked ruff check . ../genie ../evals
uv run --locked ruff format --check . ../genie ../evals
uv run --locked mypy app ../genie ../evals/genie_eval.py
uv run --locked alembic check
uv run --locked python -m app.export_contracts --check
uv run --locked pytest
```

```bash
cd frontend
npm run typecheck
npm run test:unit
npm run build
```

Evaluation runners (see [evals/README.md](evals/README.md)):
- `evals/runner.py`: Direct MCP flow and latency checks (no LLM calls).
- `evals/genie_eval.py`: End-to-end natural-language evaluation across the 40 sample intents (`--dry-run` validates inputs; `--execute-live` runs the live suite).

### Evaluation Results (40-Intent Live Suite)

Executed end-to-end against the deployed production `/api/eval/token` and `/mcp` endpoints on December 26, 2026 (`concurrency=2`):

| Model Configuration | Task Success | Fulfillable Success | Constraint Violations | Mean Tool Calls | Mean Latency (p50 / p95) | Fallbacks | Est. Total Cost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Gemini 4 Neon** (Primary — afternoon run) | **36 / 40 (90.0%)** | **36 / 36 (100.0%)** | **0** | 2.73 | 36.86s (35.32s / 59.38s) | 0 | $2.95 |
| **Gemini 4 Neon** (Primary — dinner run, live failover) | **36 / 40 (90.0%)** | **36 / 36 (100.0%)** | **0** | 2.58 | 40.42s (40.60s / 63.73s) | 5 (all recovered) | $2.52 |
| **Amazon Nova 2 Lite** (Fallback solo) | **32 / 40 (80.0%)** | **32 / 36 (88.9%)** | **0** | 2.33 | 23.89s (16.19s / 45.78s) | 0 | $0.22 |

**Notes on the 4 non-passing intents (`#15`, `#20`, `#29`, `#34`):**
- All 4 request items that have **0 matching dishes in the official 120-restaurant / 3,000-dish dataset**: `#15` (biryani in Delhi), `#29` (biryani in Pune), `#20` (dessert ≤ ₹150 in Mumbai), and `#34` (dessert ≤ ₹150 in Hyderabad). Genie correctly inspects the catalogue via MCP and declines without hallucinating dishes or breaking constraints.

**Key eval-driven fix (`30/40` → `36/40`):**
- On the first live Gemini 4 Neon run (`30/40`), 6 intents (`#2`, `#3`, `#5`, `#7`, `#14`, `#19`) failed with empty responses because Gemini thinking tokens counted against `max_output_tokens=512`, exhausting the budget before emitting text or tool calls. Raising the Gemini output-token floor to `2048` and adding empty-response fallback handling in `genie/providers.py` resolved all 6 failures on the next run (`36/40`, `100%` of fulfillable intents, `0` constraint violations).
