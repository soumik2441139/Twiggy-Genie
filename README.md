# Twiggy Genie

Twiggy Genie is a FastAPI commerce backend and an authenticated MCP server. PostgreSQL stores user profiles, carts, checkout confirmations, simulated orders and status history. REST and MCP call the same deterministic policy and commerce services.

The stack uses Python 3.12, uv, FastAPI, Uvicorn, Pydantic, the official Python MCP SDK, SQLAlchemy and Alembic.

## Local setup

Install Python 3.12, uv and PostgreSQL 16 or newer. Start the native PostgreSQL service. In PowerShell, connect as the PostgreSQL administrator with `psql -h 127.0.0.1 -U postgres -d postgres` (adjust the role or port for your installation). Inside `psql`, provision a development role and database once.

```sql
CREATE ROLE twiggy LOGIN;
\password twiggy
CREATE DATABASE twiggy OWNER twiggy;
```

From the repository root in PowerShell, copy the example if you do not already have a local configuration. Set `DATABASE_URL` in `.env` to match your native database, using a URL-encoded password if it contains reserved characters. An existing `.env` may still point to port 55432 from the old setup. Update the DSN to your native listener.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Run the backend with the locked dependencies.

```powershell
Set-Location backend
uv sync --locked --python 3.12
uv run --locked alembic upgrade head
uv run --locked python -m app.ingest --json ../data/fixtures/development.json
uv run --locked uvicorn app.mcp_app:create_app --factory --reload
```

Open `http://127.0.0.1:8000/health/live` to check that the process is responding and `http://127.0.0.1:8000/health/ready` to check that PostgreSQL is reachable at the expected migration. For hosted PostgreSQL, use the provider's hostname and TLS settings in `DATABASE_URL`. Staging and production require `sslmode=verify-full`. See the [deployment guide](docs/DEPLOYMENT.md).

The development fixture has 4 synthetic restaurants and 13 dishes. See the [dataset intake guide](data/README.md) and [profile](data/PROFILE.md). `--profile-only` validates without changing PostgreSQL. The intake accepts canonical JSON and paired CSV.

## Evaluation login and MCP

Enable `EVAL_ENABLED` in the evaluation environment. This example keeps the new evaluation credential in a shell variable.

```powershell
$body = @{ diet = 'veg'; allergens = @('peanuts'); city = 'Bangalore'; budget = 300 } | ConvertTo-Json
$eval = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token -ContentType application/json -Body $body
$headers = @{ Authorization = "Bearer $($eval.token)" }
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/profile -Headers $headers
```

For a regular local login, use `POST /api/auth/signup` with your own email, password and profile. See `http://127.0.0.1:8000/docs` or the [OpenAPI contract](contracts/openapi.json). Evaluation accounts have a revocable, expiring bearer and an immutable profile. The same bearer authenticates `/mcp` over Streamable HTTP. [MCP client and Inspector setup](docs/MCP_CLIENT_SETUP.md).

| Tool | Use |
| --- | --- |
| `search_restaurants` | Find restaurants with eligible matching dishes |
| `get_menu` | Page through eligible dishes |
| `add_to_cart` | Add, set, remove, replace, clear or apply constraints |
| `view_cart` | Read items, prices, warnings and cart version |
| `preview_order` | Validate checkout and issue a confirmation |
| `place_order` | Place or replay the order bound to that confirmation |
| `track_order` | Read status and history for an owned order |
| `cancel_order` | Cancel an owned placed or accepted order |

Pass budget amounts in rupees. Results use INR minor units for prices and totals. See the [tool schemas](contracts/mcp/tools.json) and [architecture](ARCHITECTURE.md).

## Verification

Comprehensive verification is scheduled for **December 27, 2026**. Before then, use only the essential build, migration, startup and health checks in the [deployment guide](docs/DEPLOYMENT.md). The commands below are for final verification.

From `backend`, with the native PostgreSQL running:

```powershell
$line = Get-Content ../.env | Where-Object { $_.StartsWith('DATABASE_URL=') }
$env:TEST_DATABASE_URL = $line.Substring(13)
uv run --locked pytest -q -rs
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy app
uv run --locked alembic check
uv run --locked python -m app.export_contracts --check
```

Tests use a generated PostgreSQL schema and apply real migrations. For scripted evaluation, run a separate application instance against an isolated PostgreSQL database. In its PowerShell session, set `$env:DATABASE_URL` to the isolated database DSN and `$env:EVAL_ENABLED = 'true'`. Apply migrations, ingest the fixture and start the application as above. From a second shell in `backend`, run the evaluator against that instance.

```powershell
uv run --locked python ../evals/runner.py --url http://127.0.0.1:8000 --output ../data/private/native-development-eval.json --concurrency 4 --repetitions 2 --warmup 1 --database-location local-native --server-label local
```

The previous synthetic evaluation passed 40 of 40 runs across eight development cases, with zero observed constraint violations, 3.75 mean tool calls, 5,131 ms p95 scenario latency and $0 inference cost. It ran on the previous local deployment. The current milestone covers native startup checks. The scripted evaluation will be rerun on December 27. [Recorded results and environment](evals/reports/README.md).

## Submission status

Authentication and profiles, commerce, the eight MCP tools, deterministic guardrails and the scripted evaluation runner are implemented. Payment and delivery are simulated. The development fixture and scripted development scenarios are synthetic. The official v1 catalogue can be imported into a separate PostgreSQL database. Official intent evaluation is pending. [Organizer catalogue import](data/README.md#official-organizer-catalogue-v1). The future Genie agent and frontend are outside this milestone. [Requirements matrix](REQUIREMENTS_MATRIX.md) · [Release gate](RELEASE_GATE.md).

Codex assisted with backend implementation, migrations, MCP integration, tests, CI, documentation and this refactor. The scripted evaluation makes no model calls.

## Hosted release

`main` is the canonical release branch. Hosting is on hold. Public endpoints and release evidence will be recorded after an authorized deployment. [Deployment record](docs/DEPLOYMENT.md#release-record).
