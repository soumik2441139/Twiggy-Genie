# MCP client setup

Enable `EVAL_ENABLED`, issue a fresh bearer using the [README request](../README.md) and connect to `/mcp` with Streamable HTTP. Send `Authorization: Bearer <token>` on every request.

To use [MCP Inspector](https://github.com/modelcontextprotocol/inspector), run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the URL and configure the bearer in request headers. If a client sends Origin, put the exact trusted origin in `ALLOWED_ORIGINS` before restarting the service. Keep Inspector local and keep its proxy token enabled.

List the eight tools and run search, menu, add, view, preview, place, track and cancel. The official Python client tests perform this sequence over local HTTP. Inspector CLI 2.20.0 also listed all eight tools and successfully called `view_cart` against the local Compose release. Use an authorized HTTPS endpoint to repeat the test after deployment. Successful results expose `data`. Tool rejections expose `error.code` and the protocol's `isError` indication. The [machine contract](../contracts/mcp/tools.json) defines parameters and results.

For a preview above ₹2,000, call `POST /api/orders/high-value-approval` with the same bearer, `confirmation_id`, and `acknowledge_high_value: true` before placement. Interactive Inspector and hosted interoperability remain release checks.

Use the HTTPS origin confirmed in the [deployment record](DEPLOYMENT.md#release-record) once hosting is verified. Comprehensive remote tool checks and Inspector sessions are scheduled for December 27, 2026. Earlier deployment evidence should come from the public health and readiness endpoints. The documented production configuration disables Swagger `/docs` while retaining the machine contracts.
