# Native deployment

Use Python 3.12 with uv and PostgreSQL 16 or newer. The same application factory serves REST and Streamable HTTP MCP. For a native development database and fixture, follow the [local setup](../README.md#local-setup).

## Release record

Hosting is on hold. No public HTTPS origin, deployed revision or hosted database migration has been verified. After an authorized deployment, record the exact Git revision, public HTTPS origin, UTC timestamp, applied migration and catalogue provenance. Publish `/mcp` and `POST /api/eval/token` on that origin after verification. Availability is required through January 31, 2027.

A local PostgreSQL server, Neon or another compatible managed provider can supply the database. With Neon, use the direct endpoint for migrations and the pooled endpoint for application traffic. SQLAlchemy caps connections per process, and psycopg disables automatic prepared statements for transaction-pooler compatibility.

## Deploy

1. Check out the approved `main` revision into a versioned release directory. From `backend`, run `uv sync --locked --no-dev --python 3.12`.
2. Provision a dedicated PostgreSQL database. Supply settings through a protected environment file outside the checkout or the host's secret store. Set `ENVIRONMENT=production`, `TRUSTED_HOSTS` to a JSON array containing the exact public hostname, and `DATABASE_URL` to the runtime `postgresql+psycopg://` DSN with `sslmode=verify-full`. Configure `sslrootcert` for the database CA as needed. Use an authenticated direct database connection with migration privileges to run `uv run --locked --no-dev alembic upgrade head`. Load the [official catalogue](../data/README.md#official-organizer-catalogue-v1) from privately supplied JSON files. Disclose fixture provenance if using synthetic data. Scope the migration DSN to the migration command and any privileged import. Start the service with its runtime DSN.
3. Run Uvicorn under the host's process supervisor as a dedicated unprivileged account, with the service working directory set to the release's `backend` directory. Enable restart on failure and capture application logs. Use the virtual environment created by uv.

   ```bash
   .venv/bin/python -m uvicorn app.mcp_app:create_app --factory --host 127.0.0.1 --port 8000 --forwarded-allow-ips 127.0.0.1 --no-access-log --timeout-graceful-shutdown 15 --limit-concurrency 128
   ```

4. Terminate public TLS at a reverse proxy. The command assumes the proxy connects from IPv4 loopback. If the proxy uses another source, restrict the listener and configure the actual trusted peer addresses. Forward the original `Host`, bearer auth, content negotiation, MCP protocol and session headers. Disable caching and response buffering for `/mcp`. Preserve streaming and set timeouts appropriate for the MCP client. Keep `EVAL_ENABLED` off until the evaluation route is approved.
5. Check `/health/live` and `/health/ready` over HTTPS. Liveness checks the process and readiness checks PostgreSQL for the expected migration. Confirm that the process supervisor keeps the service available and startup logs show no simulator errors. Defer full remote commerce, MCP and simulator checks to December 27.

Keep the previous release directory for rollback. Before switching back, verify its schema compatibility. Treat database recovery separately and preserve order and user data.

### Configuration

| Setting | Default or intent |
| --- | --- |
| `ENVIRONMENT` | development, test, staging or production |
| `DATABASE_URL` | required psycopg DSN, TLS hostname verification required in hosted modes |
| `DATABASE_POOL_SIZE` | 5 per process, zero overflow |
| `TRUSTED_HOSTS` | JSON array, exact hosted DNS name in production |
| `ALLOWED_ORIGINS` | JSON array of exact browser origins, empty by default |
| `EVAL_ENABLED` | false by default, on for judges |
| `EVAL_PER_MINUTE` / `EVAL_GLOBAL_PER_MINUTE` | 30 per source and 120 global, shared across replicas |
| `EVAL_TOKEN_SECONDS` / `ACCESS_TOKEN_SECONDS` / `REFRESH_TOKEN_SECONDS` | 3600 / 900 / 2592000 |
| `CONFIRMATION_SECONDS` | 300 |
| `SIMULATOR_ENABLED` / `SIMULATOR_POLL_SECONDS` / `SIMULATOR_STEP_SECONDS` | true / 2 / 30 |
| `DELIVERY_KMH` | 20 km/h for distance estimates |
| `OTLP_ENDPOINT` | optional collector base URL, app appends traces or metrics path |

Restrict access to application logs. Monitor HTTP errors, database connections, rate limits and simulator lag. Review the maintenance command's dry run before scheduling `uv run --locked --no-dev python -m app.maintenance --apply`.

## Verification

The [backend workflow](../.github/workflows/backend.yml) is dispatch-only and uses a native PostgreSQL cluster on the runner. Use the [local verification commands](../README.md#verification) on December 27 if the workflow is unavailable on the default branch.
