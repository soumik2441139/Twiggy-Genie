# Twiggy Genie

Twiggy Genie is a six-city food commerce backend, an authenticated Streamable HTTP MCP server, and the Genie AI ordering agent built for AccioJob India AI Open 2026 (AI Engineer — Build).

- **Commerce & MCP Backend (`backend/`)**: Python 3.12, FastAPI, Pydantic v2, official Python MCP SDK (`mcp==1.30.0`), SQLAlchemy 2.x, Alembic, and PostgreSQL (Neon). REST and MCP share the same deterministic policy, cart, and transactional checkout services.
- **Genie Agent (`genie/`)**: MCP-only orchestration over Amazon Bedrock (**Amazon Nova 2 Lite** `us.amazon.nova-2-lite-v1:0` primary) + direct Google Gemini Developer API (**Gemini 4 Neon** `gemini-4-neon` secondary, thinking level `medium`; Claude Haiku 4.5 retained strictly as a disabled manual rollback) for English, Hindi, and Hinglish ordering, **Gemini Live API** (`gemini-live-1`, `v1beta`, WebRTC push-to-talk) for voice, Open-Meteo + local-time contextual suggestions, and FastAPI SSE streaming (`genie/api.py`).

## Live Production Deployment

Twiggy Genie is deployed on **Cloudflare Pages** (React 19 + Vite SPA), **AWS Lambda `twiggy-genie-stream`** (`arm64`, Python 3.12, `InvokeMode: RESPONSE_STREAM` + AWS Lambda Web Adapter `:30`), **AWS Lambda `twiggy-genie-api`** (`arm64`, Python 3.12, `InvokeMode: BUFFERED`), and **Neon PostgreSQL 16** (`us-east-1`, Alembic `0005`, 120 restaurants and 3,000 dishes, `SIMULATOR_ON_DEMAND=true`):

- **Public Frontend URL**: `https://twiggy-genie-4di.pages.dev`
- **Commerce & MCP Base URL**: `https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws`
- **Remote MCP Endpoint**: `https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws/mcp`
- **Genie Streaming Gateway URL**: `https://a77ogzgp2ckusosb4jpuzbdg7m0qxsrk.lambda-url.us-east-1.on.aws`
- **Health & Readiness**: `GET /health/live` and `GET /health/ready` on both gateways

> Deployment status: Startup health, readiness, Neon `0005` schema, CORS, 8-tool MCP discovery, durable sessions (`session_durable: true`), and Gemini Live voice (`VOICE_ENABLED=true`, `gemini-live-1`) are configured on production. Gemini 4 Neon (`gemini-4-neon`, thinking level `medium`) is wired as the secondary provider and remains gated (`GEMINI_SECONDARY_ENABLED=false`) until paid-tier billing eligibility is confirmed (cannot be verified without executing paid inference). End-to-end live inference, live voice, and M6 evaluation are scheduled for December 27, 2026.

## Evaluation Token & MCP Access

Obtain a fresh, isolated evaluation user and MCP bearer token via `POST /api/eval/token` (supports `veg`, `jain`, `eggetarian`, `nonveg`; `budget` is optional in INR rupees):

```powershell
$body = @{ diet = 'veg'; allergens = @('peanuts'); city = 'Bengaluru'; budget = 500 } | ConvertTo-Json
$eval = Invoke-RestMethod -Method Post -Uri https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws/api/eval/token -ContentType application/json -Body $body
$headers = @{ Authorization = "Bearer $($eval.token)" }
Invoke-RestMethod -Uri https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws/api/profile -Headers $headers
```

Use the same `Authorization: Bearer <token>` header against `/mcp` (Streamable HTTP, stateless JSON responses). For regular accounts, use `POST /api/auth/signup` and `POST /api/auth/login`. See [contracts/openapi.json](contracts/openapi.json) and [contracts/mcp/tools.json](contracts/mcp/tools.json).

### MCP Tools (`/mcp`)

| Tool | Purpose |
| --- | --- |
| `search_restaurants` | Find open restaurants with eligible dishes (city, cuisine, diet, Jain, allergens, budget, spice, rating, ETA) |
| `get_menu` | Page through eligible dishes for a restaurant |
| `add_to_cart` | Add, set, remove, replace, clear, or apply cart constraints with server-side policy enforcement |
| `view_cart` | Read current items, authoritative INR minor-unit totals, cart version, and warnings |
| `preview_order` | Revalidate cart and issue a short-lived `confirmation_id` and `requires_high_value_approval` flag |
| `place_order` | Place (or idempotently replay) the order bound to `confirmation_id` (`acknowledge_high_value=true` required above ₹2,000) |
| `track_order` | Advance due on-demand simulator transitions and read authoritative order status + history |
| `cancel_order` | Cancel an owned `PLACED` or `ACCEPTED` order |

## Local Setup

1. Install Python 3.12, `uv`, and PostgreSQL 16+. Create a local `twiggy` role and database.
2. Copy `.env.example` to `.env` and fill in your local `DATABASE_URL` (and AWS Bedrock / `GEMINI_API_KEY` locally if running Genie). Never commit populated `.env` files.
3. Run the commerce + MCP backend:

```powershell
Set-Location backend
uv sync --locked --python 3.12
uv run --locked alembic upgrade head
uv run --locked python -m app.ingest --official-json "$catalogueDir"
uv run --locked uvicorn app.mcp_app:create_app --factory --reload
```

4. Run the local Genie SSE streaming gateway (separate process talking strictly to `/mcp` and `/api/*`):

```powershell
uvicorn genie.api:create_genie_app --factory --port 8001 --reload
```

## Verification & Evaluation

Comprehensive testing and the paid 40-intent M6 evaluation campaign are scheduled for **December 27, 2026**.

```powershell
Set-Location backend
uv run --locked ruff check . ../genie ../evals
uv run --locked ruff format --check . ../genie ../evals
uv run --locked mypy app ../genie ../evals/genie_eval.py
uv run --locked alembic check
uv run --locked python -m app.export_contracts --check
# Synthetic regression suite (isolated PostgreSQL test DB via TEST_DATABASE_URL):
uv run --locked pytest
```

- **Deterministic MCP regression/latency runner**: `evals/runner.py` (zero LLM calls).
- **M6 natural-language evaluation runner**: `evals/genie_eval.py` (`--dry-run` validates all 40 official intents without paid calls; `--adapter bedrock --execute-live` runs end-to-end on Dec 27 and reports task success, constraint violations, average MCP tool calls, latency percentiles, and evaluation-only LLM cost).

### M6 Evaluation Results

*Pending December 27, 2026 authorized live execution. No results are fabricated.*

## Feature Status

| Requirement | Status | Notes |
| --- | --- | --- |
| **M1** Auth, profiles, `/api/eval/token` | Deployed (`main`) | Startup verified; optional eval budget live |
| **M2** Commerce API, filters, ETA, simulator | Deployed (`main`) | Startup verified; 120 restaurants / 3,000 dishes on Neon (`0005`) |
| **M3** Remote Streamable HTTP MCP (8 tools) | Deployed (`main`) | Startup verified; 8 official tools + high-value `acknowledge_high_value` live |
| **M4** Genie agent & web app | Deployed (`main`) | Frontend on Cloudflare Pages + `twiggy-genie-stream` (`RESPONSE_STREAM`); live inference verification Dec 27 |
| **M5** Deterministic code guardrails | Deployed (`main`) | Server-side policy + Genie two-stage >₹2,000 confirmation + UI-only voice checkout gate |
| **M6** 25+ intent end-to-end evals | Runner ready | Live execution scheduled Dec 27, 2026 |
| **G1** Streaming replies & visible tool trace | Deployed (`main`) | `RESPONSE_STREAM` + LWA `:30` + `fetch` `ReadableStream` SSE; live inference verification Dec 27 |
| **G2** Past-order preference memory | Deployed (`main`) | Backed by `GET /api/profile/preferences` |
| **G3** Live order tracking stream | Deployed (`main`) | Authenticated SSE (`Last-Event-ID`) + `GET /api/orders` active-order recovery |
| **Bonus: Hinglish** | Deployed (`main`) | Delegated natively to Bedrock Nova 2 Lite (primary) / Gemini 4 Neon (secondary, gated until live verification) |
| **Bonus: Voice** | Deployed (`main`) | Push-to-talk WebRTC (`@google/genai` `3.12.0`, `gemini-live-1`, `VOICE_ENABLED=true`) with UI-only checkout confirmation; live audio test Dec 27 |
| **Bonus: Contextual recs** | Deployed (`main`) | Open-Meteo + local time grounded via MCP `search_restaurants` |
| **Bonus: Group ordering** | Deployed (`main`) | Neon `0005` (`group_orders`, `group_order_members`, `group_order_items`), atomic host checkout, and `GroupOrderDrawer` UI |

## Local Frontend Setup (`frontend/`)

Stack: **React 19 + Vite + TypeScript + Tailwind CSS + Lucide React** (native `fetch`, `ReadableStream`, `AbortController`; zero client-side AI SDKs or global state libraries).

```bash
cd frontend
cp .env.example .env
npm install
npm run dev          # http://localhost:5173
```

Environment variables (`frontend/.env.example`, public URLs only — never place secrets in `VITE_*`):
- `VITE_COMMERCE_API_URL` (default `http://127.0.0.1:8000`)
- `VITE_GENIE_API_URL` (default `http://127.0.0.1:8010`)

Static & offline checks:
```bash
cd frontend
npm run typecheck    # tsc --noEmit
npm run test:unit    # Node native SSE parser unit tests
npm run build        # tsc -b && vite build
```

**Production Deployment Artifacts (Live on `main`):**
- **Durable Genie sessions (`0004_genie_sessions.py`, `genie/session_store.py`)**: Applied on Neon `0005`; PostgreSQL-backed `genie_sessions` table with short-transaction execution leases (`lease_owner`, `lease_expires_at`), monotonic `state_version` fencing, bounded `JSONB` state (`<= 128 KB`), interrupted-turn cart reconciliation, and `maintenance.py` cleanup. Production fails closed if `DATABASE_URL` is absent.
- **Dedicated Genie Streaming Lambda (`infrastructure/aws/GENIE_STREAM_RUNBOOK.md`)**: Deployed as `twiggy-genie-stream` (`arm64`, Python 3.12, `LambdaAdapterLayerArm64:30`, `InvokeMode: RESPONSE_STREAM`, least-privilege Bedrock IAM policy).
- **Cloudflare Pages static frontend (`frontend/public/_redirects`, `_headers`)**: Deployed to `https://twiggy-genie-4di.pages.dev` with exact CSP `connect-src` origins and `Permissions-Policy: microphone=(self)`.
- **Push-to-talk voice (`genie/voice.py`, `POST /api/genie/voice/turn`, `frontend/src/components/VoiceDock.tsx`)**: Lazy-loaded `@google/genai` (`3.12.0`) `InteractionWebRTCTransport` (`gemini-live-1`, `VOICE_ENABLED=true`) with server-enforced UI-only checkout confirmation (spoken approval never authorizes checkout).

## AI Usage Log

- **Codex**: Assisted with initial FastAPI commerce backend, Alembic migrations `0001–0003`, official MCP SDK integration, deterministic policy engine, synthetic pytest suite, and contract exporter.
- **Antigravity**: Assisted with AWS Lambda Function URL + Neon deployment (`main`), M4.1 performance optimization, backend/MCP audit, high-value MCP checkout & optional eval budget fixes, OTel/ALB/Lambda-packaging cleanup, Genie orchestration (`genie/`), M6 evaluation runner (`evals/genie_eval.py`), restricted CORS & `GET /api/orders`, and the React + Vite + TypeScript frontend (`frontend/`).
- All architecture decisions, model approvals, security boundaries, and deployment/spending gates are controlled by the repository owner.
