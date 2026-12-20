# Requirements traceability

Status reflects the local backend and MCP release. See the [release gate](RELEASE_GATE.md) for hosted checks.

| Brief requirement | Implementation and contract | Database invariant | Test or live procedure | Status and limitation |
| --- | --- | --- | --- | --- |
| Official data and sample intents | `app.ingest`, [profile](data/PROFILE.md), [case schema](evals/runner.py) | unique source IDs, restaurant FK, recorded import checksums | run `--profile-only`, import twice, compare actual JSON and CSV | Fixture verified. Organizer inputs unavailable. |
| Auth and profiles | `app.auth`, `/api/auth/*`, `/api/profile` | unique login, session digests, owner FKs | `test_auth_catalogue.py`, repeat on deployed release | Local. Opaque bearer instead of JWT. |
| Automated evaluation token | `POST /api/eval/token` | fresh user, immutable evaluation profile, expiring session | issue two profiles, confirm MCP and isolation | Local. Needs remote proof. |
| Catalogue, filters and ETA | `app.catalogue`, restaurant/menu/dish routes, MCP search and menu | structured types, price/rating checks, indexed city and dish lookups | search tests and organizer fixture comparison | Local. Estimated ETA, unknown metadata is explicit. |
| Cart and guardrails | `app.carts`, `app.policy`, REST cart and MCP add/view | owner FK, version and quantity checks | atomic rejection and mutation tests | Local. One restaurant, no automatic budget overrides. |
| Preview and placement | `app.orders`, preview/order and approval routes, MCP preview/place | locked owner and confirmation, unique consumption, immutable snapshots | real PostgreSQL concurrent placement and stale-evidence tests | Local. Independent human consent requires future client channel. |
| Simulated lifecycle and cancellation | `app.orders`, REST track/cancel/events and MCP tools | due rows, unique per-order history, outbox | worker restart, competing worker and canceled-state assertions | Local. Event polling available. |
| Explicit preferences | `/api/profile/preferences` | owner history and immutable line evidence | delivered history and cross-user isolation tests | Local, six-city behavior needs official data. |
| MCP protocol | `app.mcp_app`, `app.mcp_server`, [tool contract](contracts/mcp/tools.json) | authenticated identity owns each call | initialize and call all eight via official SDK. Inspector CLI lists tools and reads empty cart. | Local. Hosted and interactive Inspector verification pending. |
| Prompt injection constraint | `app.ingest`, `app.catalogue`, `app.policy` | descriptions kept solely as source data, typed action evidence | synthetic instruction plus prohibited checkout attempts | Local. No immunity claim. |
| Security and observability | `app.http_boundary`, `app.telemetry`, [threat model](docs/THREAT_MODEL.md) | hashed secrets, rate counters, redacted event payloads | log redaction, origin and body tests, operational dashboard checks | Core local. Hosted telemetry wiring and review pending. |
| Evaluation and latency | `evals/runner.py`, REST/MCP/domain tests | assertions over authoritative results | run scripted cases and record percentiles | Development fixture evidence only. Official M6 and natural language pending. |
| Release engineering | Alembic, Docker, [workflow](.github/workflows/backend.yml), [AWS template](infrastructure/aws/ecs.yml) | migration drift check | build, lint, audit, full suite, remote smoke | Local verification. External GitHub CI and AWS release pending. |
| M4 Genie and bonuses | [Genie contract](docs/FUTURE_GENIE_INTEGRATION.md) and [voice contract](docs/FUTURE_VOICE_ARCHITECTURE.md) | shared bearer and approval boundaries | later agent and voice evaluation | Deferred. |
