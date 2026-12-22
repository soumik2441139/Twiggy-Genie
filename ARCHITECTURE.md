# Architecture

FastAPI REST and the official MCP SDK resolve the caller through the same bearer service. Both call shared catalogue, cart and order services. PostgreSQL owns durable state. The simulator and MCP transport share one process and can run across multiple replicas.

```mermaid
flowchart LR
    REST["REST client"] --> API["FastAPI"]
    AI["MCP client"] --> MCP["Streamable HTTP"]
    API --> AUTH["Bearer resolver"]
    MCP --> AUTH
    AUTH --> DOMAIN["Catalogue, cart, orders"]
    DOMAIN --> POLICY["Deterministic policy"]
    DOMAIN --> DB[("PostgreSQL")]
    WORKER["Persistent worker"] --> DB
    DOMAIN --> OTEL["OTLP and JSON logs"]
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

## Request lifecycle

FastAPI routes and the MCP adapter resolve the bearer before invoking user-scoped services. Catalogue reads filter candidates in PostgreSQL and apply shared policy to the result. Cart and checkout writes run inside SQLAlchemy transactions. Successful writes commit before the response is returned, and exceptions roll them back. The Uvicorn lifespan starts the order simulator and MCP session manager and releases resources on shutdown.

## Eligibility

Ingestion retains source IDs, source version, canonical checksum and catalogue provenance. SQL narrows candidates by city, availability flag, cuisine, rating, price, diet, spice and excluded allergen labels. Shared policy checks restaurant hours, feasible ETA and dish evidence. Ranking uses query match in dish name, rating, ETA and price with deterministic IDs as tie-breakers. Free-form descriptions stay out of tool results.

Jain suitability requires explicit affirmative evidence and vegetarian classification. An eggetarian profile accepts verified vegetarian or egg dishes. Null diet rejects eligibility. A null allergen list blocks orders subject to an exclusion. A known-empty list remains distinct from unknown evidence.

Opening hours use restaurant-local time, including overnight periods. The default timezone is Asia/Kolkata. Without hours an explicit true availability flag is required. The ETA is max preparation time across items plus Haversine travel time at a configurable speed, rounded up. Approximate location is the mean restaurant coordinate in the profile city when no delivery coordinate is provided. Missing inputs return an unknown ETA, and a hard ETA bound requires evidence.

## Checkout

```mermaid
sequenceDiagram
    Client->>Commerce: Preview
    Commerce->>PostgreSQL: Lock owner, validate cart, store expiring preview
    Commerce-->>Client: Snapshot and confirmation ID
    opt Above ₹2,000
        Client->>Commerce: Explicit high-value acknowledgement
    end
    Client->>Commerce: Place order with confirmation ID
    Commerce->>PostgreSQL: Lock owner, confirmation and catalogue rows
    Commerce->>PostgreSQL: Revalidate, write order and snapshots, consume preview, clear cart
    Commerce-->>Client: Authoritative order
```

A cart has one restaurant, at most 25 lines, 20 per line and 50 total units. The effective budget is the minimum of the profile limit and saved cart limit. Saved budget and ETA limits can only tighten until clearing. The confirmation binds the user, cart version, profile version, accepted amount, snapshot and expiry. The hard order cap is ₹20,000. There are no added fees. A client needs separate acknowledgement above ₹2,000 and must obtain genuine consent before calling place. Tokens alone do not prove the latter.

PostgreSQL locks serialize owner writes and hold catalogue evidence stable through commit. The unique confirmation reference prevents duplicate orders. Repeating a consumed confirmation returns its existing order. An optional idempotency key is owner-scoped and binds to one confirmation. Historical order snapshots keep accepted prices and attributes.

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

Due times and history persist across restarts. Replicas claim due rows with `FOR UPDATE SKIP LOCKED` and advance one step per claim. The worker also records expired confirmations. The transactional outbox records cart, preview, expiry, ordering and cancellation changes. Authenticated per-order cursor polling exposes order events for future clients.

JSON logs omit request payloads and bearer values. OTLP can correlate the transport, domain and database spans. See the [decision records](docs/adr/DECISIONS.md), [Deployment guide](docs/DEPLOYMENT.md), [Genie integration](docs/FUTURE_GENIE_INTEGRATION.md) and [voice design](docs/FUTURE_VOICE_ARCHITECTURE.md).

## Hosted release topology

The service runs as a supervised Python process from a locked environment. A TLS reverse proxy forwards the original hostname and MCP headers to Uvicorn on a private listener. PostgreSQL can run as a native service or be managed separately. Hosted DSNs require TLS hostname verification. A migration operator applies Alembic changes before the service starts. [Deployment runbook](docs/DEPLOYMENT.md).

Running one Python process keeps transport and business logic in the same deployment. The host supplies Python, process supervision and HTTPS. The lockfile pins Python dependencies, while the operator is responsible for maintaining the host runtime and PostgreSQL service.
