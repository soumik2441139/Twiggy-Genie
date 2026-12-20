# MCP client setup

Enable `EVAL_ENABLED`, issue a fresh bearer using the [README request](../README.md) and connect to `/mcp` with Streamable HTTP. Send `Authorization: Bearer <token>` on every request.

To use [MCP Inspector](https://github.com/modelcontextprotocol/inspector), run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the URL and configure the bearer in request headers. If a client sends Origin, put the exact trusted origin in `ALLOWED_ORIGINS` before restarting the service. Keep Inspector local and keep its proxy token enabled.

List the eight tools and run search, menu, add, view, preview, place, track and cancel. The official Python client tests perform this sequence over local HTTP. Use an authorized HTTPS endpoint to repeat the test after deployment. Successful results expose `data`. Tool rejections expose `error.code` and the protocol's `isError` indication. The [machine contract](../contracts/mcp/tools.json) defines parameters and results.

For a preview above ₹2,000, call `POST /api/orders/high-value-approval` with the same bearer, `confirmation_id`, and `acknowledge_high_value: true` before placement. Manual Inspector and hosted interoperability remain release checks.
