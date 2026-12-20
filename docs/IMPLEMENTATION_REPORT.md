# Twiggy Genie implementation report

## Build and repository

Twiggy Genie runs a FastAPI commerce service, the official Python MCP 1.30.0 Streamable HTTP transport, and a restart-safe PostgreSQL worker. REST and MCP invoke the same user isolation, safety, cart and checkout rules. PostgreSQL persists account profiles and bearer sessions, catalogue and intake provenance, rate buckets, carts and versioned constraints, confirmation bindings, order and item snapshots, histories and outbox events.

The [public GitHub repository](https://github.com/soumik2441139/Twiggy-Genie) was initialized at `a2c5051`. The commerce branch contains `fec8a85` for schema, ingestion and auth and `4fca8d1` for REST and transactional ordering. The MCP branch adds `331866c` for SDK transport and automation and `db61b76` for the corrected nullable MCP outputs and release documentation. The public `develop` branch fast-forwarded to the combined implementation and AWS release configuration at `1e03bef`. The default branch `main` remains at the initialization commit.

## Implemented endpoints

| Area | Routes |
| --- | --- |
| Health | GET `/health/live`, `/health/ready` |
| Auth | POST `/api/auth/signup`, `/api/auth/login`, `/api/auth/refresh`, `/api/auth/logout` |
| Evaluation | POST `/api/eval/token` |
| Profile | GET and PUT `/api/profile`, GET `/api/profile/preferences` |
| Catalogue | GET `/api/restaurants`, `/api/restaurants/{restaurant_id}`, `/api/restaurants/{restaurant_id}/menu`, `/api/dishes/{dish_id}` |
| Carts | GET `/api/cart`, POST `/api/cart/items` |
| Orders | POST `/api/orders/preview`, `/api/orders/high-value-approval`, `/api/orders`, `/api/orders/{order_id}/cancel`. GET `/api/orders/{order_id}`, `/api/orders/{order_id}/events`. |
| MCP | Authenticated Streamable HTTP at `/mcp` |

The eight tools are `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order` and `cancel_order`. See [REST](../contracts/openapi.json) and [MCP](../contracts/mcp/tools.json) for typed contracts.

## Evidence and limitations

- The real PostgreSQL suite passed 56 checks with no skips. Inspector CLI listed all eight tools and verified an empty cart. Ruff, MyPy, Alembic drift checking, generated contracts, the Linux container and CloudFormation template were verified locally. The runtime package audit reported no known advisories. The framework emitted one Starlette TestClient deprecation warning.
- The scripted MCP evaluation passed 40 of 40 repeated runs of 8 development cases, with zero observed constraint violations and a mean of 3.75 calls. End-to-end scenario p50/p95/p99 were 3.13/5.13/5.51 seconds on the local setup. The warm client read and cart mutation targets were missed. See [measured results](../evals/reports/README.md).
- The [threat model](THREAT_MODEL.md) documents residual bearer replay exposure, catalogue evidence quality, the permission boundary for verified human consent and operational controls. Regression coverage includes cross-user isolation, malformed arguments, injection, expired confirmations, budget and allergen denial, replay and concurrent checkout.
- No official organizer catalogue or intent file was available. Coverage in the [requirements matrix](../REQUIREMENTS_MATRIX.md) refers to the labeled development fixture and authored cases. No official or hidden success rate has been measured.
- AWS and Neon provisioning is on hold. The selected ECS Express Mode and Neon scenario is estimated at $67–70/month before usage variability. The local run made zero model calls and incurred $0 inference cost. [Deployment and cost model](DEPLOYMENT.md).

## Client dependencies and release work

The [future Genie client](FUTURE_GENIE_INTEGRATION.md) needs a real approval interaction, authenticated tool adapter and official intent evaluator. The [voice client](FUTURE_VOICE_ARCHITECTURE.md) also needs audio transport, turn handling, consent and measured provider costs. No frontend, Genie agent, voice interface or automated submission is included. The [release gate](../RELEASE_GATE.md) covers importing authorized inputs, remote TLS/MCP verification, production monitoring, judging availability and submission.
