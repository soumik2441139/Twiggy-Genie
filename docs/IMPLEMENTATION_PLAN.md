# Implementation plan

1. Version the PostgreSQL schema, profile input data, implement repeatable ingestion and establish lint, type and integration checks.
2. Add authentication, stored profiles and the isolated evaluation token route.
3. Implement a shared catalogue and policy service, versioned carts, confirmation-bound checkout and the persistent order worker.
4. Publish REST and SDK-derived MCP contracts and verify both against a migrated PostgreSQL instance.
5. Record scripted evaluation and benchmark evidence, prepare AWS artifacts and document the release gate.

Python 3.12, Docker, Compose, the AWS CLI and psql are available locally. Official datasets, sample intents and a live evaluation deployment were unavailable at discovery.
