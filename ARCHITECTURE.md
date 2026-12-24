# Architecture

Twiggy Genie separates authoritative commerce state from LLM orchestration. FastAPI REST and the official Python MCP SDK (`/mcp`) run inside one stateless serverless commerce service (`backend/app/`) backed by Neon PostgreSQL. The Genie agent (`genie/`) connects exclusively to `/mcp` and `/api/*` using the user's Bearer token, ensuring external AI assistants and first-party Genie obey identical server-side guardrails.

```mermaid
flowchart LR
    EXT["External MCP Client\n(Claude / Cursor / Grader)"] -->|Bearer + Streamable HTTP /mcp| LAMBDA["AWS Lambda Function URL\n(twiggy-genie-api, Python 3.12 arm64)"]
    WEB["Genie Web Client\n(Cloudflare Pages React SPA)"] -->|SSE /api/genie/*| GENIE["Genie Agent Gateway\n(twiggy-genie-stream, RESPONSE_STREAM)"]
    GENIE -->|ConverseStream Primary| BEDROCK["Amazon Bedrock\nNova 2 Lite (Primary)"]
    GENIE -->|Direct Gemini API Secondary| GEMINI_TEXT["Gemini Developer API\nGemini 4 Neon (Secondary, Medium Thinking)"]
    GENIE -->|Live Interactions v1beta| GEMINI["Gemini Live API\n(Voice, gated)"]
    GENIE -->|Bearer + Streamable HTTP /mcp| LAMBDA
    LAMBDA --> AUTH["Bearer Auth & Rate Buckets"]
    AUTH --> DOMAIN["Catalogue, Cart, Orders & Policy"]
    DOMAIN --> DB[("Neon PostgreSQL 16\n(sslmode=verify-full)")]
    DOMAIN --> LOGS["CloudWatch Structured JSON Logs"]
```

```mermaid
erDiagram
    USERS ||--o{ AUTH_SESSIONS : owns
    USERS ||--|| CARTS : owns
    USERS ||--o{ ORDERS : owns
    CARTS ||--o{ CART_ITEMS : contains
    RESTAURANTS ||--o{ DISHES : lists
    DISHES ||--o{ CART_ITEMS : references
    DATASET_INGESTION_RUNS ||--o{ DISHES : traces
    DATASET_INGESTION_RUNS ||--o{ RESTAURANTS : traces
    CARTS ||--o{ ORDER_CONFIRMATIONS : previews
    ORDER_CONFIRMATIONS ||--o| ORDERS : binds
    ORDERS ||--o{ ORDER_ITEMS : snapshots
    ORDERS ||--o{ ORDER_STATUS_HISTORY : records
    USERS ||--o{ OUTBOX_EVENTS : receives
```

## Request & Security Lifecycle

1. **HTTP Boundary (`backend/app/http_boundary.py`)**: Enforces `TrustedHostMiddleware`, a 32 KB request-body cap, duplicate `Authorization` header rejection, `/mcp` `Origin` validation, `no-store` + `nosniff` headers, and per-request CloudWatch JSON logs (`duration_ms`, `db_duration_ms`, `serialization_duration_ms`, `mcp_tool`, `cold_start`, `error_code`) via `ContextVar`s.
2. **Authentication & Isolation (`backend/app/auth.py`)**: Opaque 43-character bearer tokens are stored as SHA-256 digests in `auth_sessions`. Passwords use Argon2id. `POST /api/eval/token` creates a fresh, immutable evaluation user per call; omitted evaluation `budget` uses an internal non-null sentinel (`UNSPECIFIED_EVAL_BUDGET_MINOR`) bounded by `MAX_TRANSACTION_MINOR` (₹20,000) while reporting `budget: null` honestly on `GET /api/profile`. Distributed per-minute rate limits share state across Lambda instances via PostgreSQL `rate_buckets`.
3. **Deterministic Eligibility & Prompt-Injection Defense (`backend/app/policy.py`, `catalogue.py`)**: SQL narrows candidates by city, availability, cuisine, rating, price, diet, spice, and excluded allergens; shared Python policy verifies opening hours (`Asia/Kolkata`, including overnight windows), dish diet/Jain/allergen evidence (unknown allergen lists block orders when exclusions exist), and Haversine + prep-time ETA. Free-form restaurant `description` text is **never returned** in `search_restaurants` or `get_menu` responses, preventing catalogue prompt injections from reaching the LLM.

## Checkout & High-Value (> ₹2,000) Confirmation Boundary

```mermaid
sequenceDiagram
    Client->>Commerce: preview_order
    Commerce->>PostgreSQL: Lock user + catalogue, validate cart, persist expiring confirmation
    Commerce-->>Client: Cart snapshot, confirmation_id, requires_high_value_approval
    opt Order > ₹2,000
        Note over Client: Obtain SECOND explicit user confirmation
    end
    Client->>Commerce: place_order(confirmation_id, acknowledge_high_value?)
    Commerce->>PostgreSQL: Lock user + confirmation + catalogue; revalidate digest & versions
    Commerce->>PostgreSQL: Write immutable Order + OrderItems + Outbox; consume confirmation; clear cart
    Commerce-->>Client: Authoritative OrderView
```

- **Why `confirmation_id` lives in server code**: `order_confirmations` binds `user_id`, `cart_id`, `cart_version`, `profile_version`, `total_minor`, `snapshot_digest`, and `expires_at`. Any cart edit, price change, restaurant closure, or profile change invalidates checkout atomically under `FOR UPDATE` row locks.
- **External MCP trust boundary**: External MCP clients complete orders > ₹2,000 using the same 8 MCP tools by passing `acknowledge_high_value=true` on `place_order` (REST `POST /api/orders/high-value-approval` remains supported). As a stateless MCP server cannot independently prove a third-party assistant obtained human consent, **first-party Genie (`genie/orchestrator.py`) enforces a deterministic two-stage confirmation gate in Python code** that strips any model-generated `acknowledge_high_value` boolean, invalidates on negation/modification (*"haan, lekin order mat karo"*), and injects `acknowledge_high_value=true` only after two distinct human confirmation turns.

## Order Lifecycle & Serverless Simulation

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED
    ACCEPTED --> PREPARING
    PREPARING --> OUT_FOR_DELIVERY
    OUT_FOR_DELIVERY --> DELIVERED
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
```

Because AWS Lambda freezes background tasks between requests and Neon scales to zero when idle, production runs `SIMULATOR_ENABLED=false` and `SIMULATOR_ON_DEMAND=true`. Calling `track_order`, `cancel_order`, `/events`, or `/preferences` invokes `Orders.tick()`, which claims due rows with `FOR UPDATE SKIP LOCKED` and appends to `order_status_history` and `outbox_events`. Local development can run the background Uvicorn lifespan simulator (`SIMULATOR_ENABLED=true`).

## Genie Agent Architecture (`genie/`)

- **Models**: Amazon Bedrock **Nova 2 Lite** (`us.amazon.nova-2-lite-v1:0`) primary via `ConverseStream` + **Gemini 4 Neon** (`gemini-4-neon`, thinking level `medium`, `GEMINI_SECONDARY_ENABLED=false` until authorized live verification) secondary via the direct Google Gemini Developer API (`google-genai`, `automatic_function_calling` disabled, opaque `thought_signature` preservation, private `part.thought` text hidden). Claude Haiku 4.5 is retained strictly as a disabled manual rollback (`GENIE_SECONDARY_PROVIDER=bedrock`) and is never auto-routed. Per-model circuit breakers (`genie/resilience.py`) and minimal role selection (`genie/router.py`) govern cross-provider handoff using canonical checkpoints so completed mutations are never replayed. English, Hindi, and Hinglish understanding is delegated natively to the models using typed MCP tool schemas; structured conversational constraints persist into PostgreSQL `carts.constraints` across follow-up turns.
- **Voice (`genie/voice.py`, `POST /api/genie/voice/turn`)**: Official `google-genai` / `@google/genai` (`3.12.0`, `v1beta`) Live Interactions WebRTC push-to-talk integration with a single `run_genie_turn` delegation tool routing into the shared `VoiceGateway` → Bedrock `GenieOrchestrator` → MCP boundary. Voice remains gated until a final model is approved (`VOICE_ENABLED=false`, `GEMINI_LIVE_MODEL=None`). Spoken words can never authorize checkout—explicit UI confirmation (and two distinct UI stages above ₹2,000) is enforced server-side.
- **Durable Sessions & Streaming (`genie/session_store.py`, `genie/api.py`)**: Cross-instance conversation state, active constraints, and snapshot-bound checkout confirmations persist in `genie_sessions` (Alembic migration `0004`, not yet applied to production Neon) using short atomic `psycopg` transactions with `lease_owner`/`lease_expires_at` ownership and `state_version` compare-and-swap fencing (zero DB connections held during Bedrock streaming or MCP calls). Production streaming is prepared locally for AWS Lambda `RESPONSE_STREAM` + Lambda Web Adapter (`infrastructure/aws/GENIE_STREAM_RUNBOOK.md`) and Cloudflare Pages (`frontend/public/_redirects`, `_headers`), awaiting owner deployment approval.
- **Persistent Group Ordering (`0005_group_orders.py`, `backend/app/groups.py`, `frontend/src/components/GroupOrderDrawer.tsx`)**: Three normalized tables (`group_orders`, `group_order_members`, `group_order_items`) with hashed invite tokens (`invite_digest`), `SELECT ... FOR UPDATE` row locking, optimistic `expected_version` checks, participant-level `dish_policy` validation, atomic single-transaction host checkout handoff (protecting unrelated host cart items unless `replace_existing_cart=true`), automatic unlock/expiry reconciliation, and 5-second bounded polling. Preserves the official 8-tool MCP inventory unchanged.
- **Frontend (`frontend/`)**: React 19 + Vite + TypeScript + Tailwind CSS SPA communicating exclusively with the Commerce REST API (`GET /api/orders`, `/api/auth/*`, `/api/profile*`, `/api/cart`) and Genie SSE Gateway (`POST /api/genie/chat/stream`, `GET /api/genie/context`, `GET /api/genie/orders/{id}/stream`) via native `fetch()` + `ReadableStream` + `AbortController`. Access tokens stay in React memory; refresh tokens use same-tab `sessionStorage` with a single coordinated refresh promise (explicitly documented as accessible to injected JS, cleared on logout/expiry). Cart edits and two-stage `> ₹2,000` confirmations route through Genie so backend policy and conversational constraints stay authoritative.

## Key Architectural Trade-Offs

| Decision | Choice Made | Trade-Off |
| --- | --- | --- |
| **Serverless Lambda Function URL + Neon** | Zero-dependency ASGI adapter (`lambda_handler.py`) + `SIMULATOR_ON_DEMAND=true` | Near-$0 idle cost & Neon scale-to-zero, at the cost of cold starts (~1.8–2.2s on 512 MB ARM64) and buffered HTTP responses (no incremental SSE from the commerce Lambda URL). |
| **Stateless JSON MCP (`json_response=True`)** | Official SDK `StreamableHTTPSessionManager(stateless=True, json_response=True)` | Clean compatibility with Lambda Function URLs and horizontal replicas; avoids sticky session memory. |
| **PostgreSQL `rate_buckets` + `outbox_events`** | Single Neon PostgreSQL store instead of adding Redis/SQS | Keeps infrastructure simple and free-tier compliant; requires periodic `maintenance.py` pruning of expired sessions/buckets. |
| **Native LLM Hinglish vs. regex NLP** | Bedrock Nova 2 Lite / Haiku 4.5 + minimal checkout negation guard in `orchestrator.py` | Eliminates brittle keyword/regex maintenance while preserving deterministic backend policy and checkout confirmation safety. |
| **Evaluation-only LLM cost calculation** | Static verified Bedrock rates isolated inside `evals/genie_eval.py` | Satisfies M6 cost reporting without introducing production financial accounting complexity. |
