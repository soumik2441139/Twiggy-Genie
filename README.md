# Twiggy Genie

Twiggy Genie is a FastAPI commerce backend and an authenticated MCP server. PostgreSQL stores user profiles, carts, checkout confirmations, simulated orders and status history. REST and MCP call the same deterministic policy and commerce services.

## Local setup

Install Python 3.12, uv and Docker Compose. From the repository root in PowerShell:

```powershell
if (-not (Test-Path .env)) {
  $localPassword = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
  (Get-Content -Raw .env.example).Replace('replace-with-generated-local-password', $localPassword) |
    Set-Content .env
}
docker compose up -d --wait db
Set-Location backend
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked python -m app.ingest --json ../data/fixtures/development.json
uv run --locked uvicorn app.mcp_app:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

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

From `backend`, with the local Docker PostgreSQL running:

```powershell
$line = Get-Content ../.env | Where-Object { $_.StartsWith('DATABASE_URL=') }
$env:TEST_DATABASE_URL = $line.Substring(13)
uv run --locked pytest -q -rs
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy app
uv run --locked alembic check
uv run --locked python -m app.export_contracts --check
uv run --locked python ../evals/runner.py --output ../evals/reports/local.json --concurrency 4 --repetitions 2 --warmup 1 --database-location local-compose --server-label local
```

Tests use a generated PostgreSQL schema and apply real migrations. Scripted scenarios connect through the official SDK. See the [evaluation evidence](evals/README.md), [requirements matrix](REQUIREMENTS_MATRIX.md) and [release gate](RELEASE_GATE.md).

The [AWS deployment guide](docs/DEPLOYMENT.md) covers configuration, hosting, costs and release checks. The [threat model](docs/THREAT_MODEL.md) covers session and checkout trust. [AI usage](AI_USAGE_LOG.md) records coding assistance.

The release scope is commerce and MCP. Payment and delivery are simulated. The Genie agent, web and voice clients, model routing, natural-language scoring and live evaluation hosting are deferred.

## Hosted release

The canonical `main` branch contains the integrated commerce and MCP implementation at the current release revision. AWS and Neon provisioning remain on hold, so no hosted endpoints are claimed. If deployment is authorized later, public HTTPS endpoints will be recorded in the [deployment record](docs/DEPLOYMENT.md#release-record) after basic readiness checks. The hosted route layout remains `/mcp`, `POST /api/eval/token`, `/health/live` and `/health/ready`, alongside the existing authentication and commerce APIs.
