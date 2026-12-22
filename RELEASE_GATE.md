# Release gate

Local checks cover PostgreSQL migration and drift, development ingestion and idempotency, auth and user isolation, the isolated evaluation-token endpoint, all eight MCP tools using the official client, deterministic ordering rules, expiration and replay, concurrent placement, order snapshots, simulator recovery and cancellation. These are historical results. The native release still requires verification on the selected host.

Before publishing a judged release:

1. Obtain and profile the organizer catalogue and cases. Verify allergens, diet tags, and input units against source documentation and obtain distribution permission before publishing any source material.
2. Repeat the protocol and safety tests using the authorized data. Verify official sample intents when the Genie exists and record any unsupported cases.
3. Confirm authorization and a cost cap for hosting. Deploy the verified image, verify the HTTPS endpoint independently, exercise restart recovery and capture Inspector and official-client evidence.
4. Configure hosted alerting and retention. Run the CI suite on the published revision and verify availability for the required judging period.
5. Complete the separate Genie, natural-language evaluation and submission workflow.

The backend and MCP implementation is integrated into `main`. Hosted provisioning remains on hold.

## December 27 verification gate

Before December 27, 2026, deployment checks are dependency installation, image build, schema migration, startup, health and reachability only. Local historical test results do not certify a hosted environment. The GitHub verification job is manual-only. It retains the full suite for the scheduled date. The [deployment record](docs/DEPLOYMENT.md#release-record) distinguishes the integrated revision from any deployed revision.
