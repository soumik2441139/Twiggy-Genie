# Architecture

Twiggy Genie keeps commerce state and rules in one FastAPI + MCP service (`backend/app/`) backed by Neon PostgreSQL. The Genie chat and voice service (`genie/`) talks to the backend strictly through `/mcp` and `/api/*` using the user's bearer token, so external MCP clients and the web app go through the exact same checks.

```mermaid
flowchart LR
    EXT["External MCP Client\n(Claude / ChatGPT / Gemini / Inspector)"] -->|Bearer or OAuth 2.1 + /mcp| API["Commerce & MCP Lambda\n(twiggy-genie-api, Python 3.12 arm64)"]
    WEB["Web App\n(Cloudflare Pages, React + Vite)"] -->|SSE /api/genie/*| GENIE["Genie Streaming Lambda\n(twiggy-genie-stream, RESPONSE_STREAM)"]
    GENIE -->|Primary| GEMINI_TEXT["Gemini Developer API\nGemini 4 Neon"]
    GENIE -->|Fallback| BEDROCK["Amazon Bedrock\nNova 2 Lite"]
    GENIE -->|Voice| GEMINI_LIVE["Gemini Live API\ngemini-live-1"]
    GENIE -->|Bearer + /mcp| API
    API --> DB[("Neon PostgreSQL 16")]
```

```mermaid
erDiagram
    USERS ||--o{ AUTH_SESSIONS : owns
    USERS ||--|| CARTS : owns
    USERS ||--o{ ORDERS : owns
    USERS ||--o| GENIE_SESSIONS : has
    USERS ||--o{ GROUP_ORDERS : hosts
    CARTS ||--o{ CART_ITEMS : contains
    RESTAURANTS ||--o{ DISHES : lists
    DISHES ||--o{ CART_ITEMS : references
    CARTS ||--o{ ORDER_CONFIRMATIONS : previews
    ORDER_CONFIRMATIONS ||--o| ORDERS : binds
    ORDERS ||--o{ ORDER_ITEMS : snapshots
    ORDERS ||--o{ ORDER_STATUS_HISTORY : records
    GROUP_ORDERS ||--o{ GROUP_ORDER_MEMBERS : includes
    GROUP_ORDERS ||--o{ GROUP_ORDER_ITEMS : collects
```

## Commerce & MCP Service (`backend/app/`)

- **Auth & Isolation (`auth.py`, `mcp_oauth.py`)**: Passwords are hashed with Argon2id; bearer tokens are stored as SHA-256 digests in `auth_sessions`. `POST /api/eval/token` creates an isolated user per request (with optional `budget`). Stateless OAuth 2.1 (PKCE `S256` + RFC 7591 Dynamic Client Registration) enables direct sign-in from Claude Web and ChatGPT Web connectors. Per-minute rate limits are stored in PostgreSQL (`rate_buckets`) so limits hold across Lambda instances.
- **HTTP Limits (`http_boundary.py`)**: Enforces `TrustedHostMiddleware`, a 32 KB body cap, `/mcp` `Origin` checks, `no-store` / `nosniff` headers, and structured JSON logs per request.
- **Search, Policy & Prompt-Injection Defense (`catalogue.py`, `policy.py`)**: Filters restaurants and dishes by city, opening hours (`Asia/Kolkata`, including overnight hours), diet, Jain rules, allergens, budget, rating, and Haversine + prep-time ETA. Free-form restaurant descriptions are never returned in `search_restaurants` or `get_menu`, so prompt injections in restaurant text never reach the model.
- **Checkout & High-Value (> ₹2,000) Confirmation (`orders.py`)**:
  - `preview_order` locks the user and catalogue rows, validates the cart, and saves an expiring `confirmation_id` bound to user, cart version, profile version, total, and item snapshot digest.
  - `place_order` revalidates the confirmation under row locks, creates the immutable order and outbox event, consumes the confirmation, and clears the cart.
  - Orders above ₹2,000 require `acknowledge_high_value=true` on `place_order`. In the Genie web app, Python code strips any model-generated acknowledgement and only sends `acknowledge_high_value=true` after two separate user confirmations.
- **Order Lifecycle (`orders.py`)**: Transitions `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` (and `CANCELLED` from `PLACED` or `ACCEPTED`). In Lambda, `SIMULATOR_ON_DEMAND=true` advances due transitions whenever `track_order`, `cancel_order`, `/events`, or `/preferences` is called using `FOR UPDATE SKIP LOCKED`.
- **Group Ordering (`groups.py`)**: Backed by `group_orders`, `group_order_members`, and `group_order_items` with hashed invite tokens, row locking, version checks, per-participant diet/allergen validation, and single-transaction host checkout handoff that preserves unrelated host cart items unless replacement is confirmed.

## Genie Agent & Frontend (`genie/`, `frontend/`)

- **Models (`providers.py`, `router.py`, `resilience.py`)**:
  - **Primary**: Gemini 4 Neon (`gemini-4-neon`, thinking level `medium`) via the Gemini Developer API (`google-genai`, automatic function calling disabled, private `part.thought` text hidden, `thought_signature` preserved across turns, implicit prefix caching).
  - **Fallback**: Amazon Nova 2 Lite (`us.amazon.nova-2-lite-v1:0`) via Bedrock `ConverseStream` with explicit system prompt caching (`cachePoint`).
  - Per-model circuit breakers handle fallback only before visible response text has started streaming. English, Hindi, and Hinglish are handled natively by the models with typed MCP tool calls.
- **Sessions (`session_store.py`)**: Conversation history, active constraints, and pending checkout state persist in `genie_sessions` using short PostgreSQL transactions with a lease (`lease_owner`, `lease_expires_at`) and version check — connections are never held open during model streaming or MCP calls.
- **Voice (`voice.py`, `frontend/src/components/VoiceDock.tsx`)**: Push-to-talk WebRTC via `@google/genai` (`gemini-live-1`, `v1beta`) with server-minted ephemeral tokens. Spoken requests delegate to the same Genie orchestrator and MCP tools; voice can never place an order without explicit on-screen confirmation.
- **Frontend (`frontend/`)**: React 19 + Vite + TypeScript + Tailwind CSS using native `fetch`, `ReadableStream` (for SSE chat and live order tracking), and `AbortController`. Access tokens stay in memory; refresh tokens use `localStorage` for multi-tab continuity with cross-tab logout sync. Static headers pin CSP `connect-src` to the two Lambda URLs and `generativelanguage.googleapis.com` and set `Permissions-Policy: microphone=(self)`.

## Trade-Offs

| Area | Choice | Why |
| --- | --- | --- |
| **Compute & DB** | AWS Lambda Function URLs (ARM64) + Neon PostgreSQL | \$0 idle cost and simple operations; trade-off is ~1.8–2.2s cold starts on the commerce Lambda. |
| **MCP Transport** | Stateless Streamable HTTP (`json_response=True`) | Works cleanly on Lambda without sticky sessions. |
| **Rate Limits & Sessions** | PostgreSQL tables instead of Redis | Keeps the stack to one database with no extra managed services. |
| **Order Simulator** | On-demand `tick()` in production | Lambda freezes background loops between requests; on-demand ticking keeps transitions accurate without a worker server. |
