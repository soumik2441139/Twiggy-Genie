# MCP client setup

Enable `EVAL_ENABLED`, issue a fresh bearer using the [README request](../README.md) and connect to `/mcp` with Streamable HTTP. Send `Authorization: Bearer <token>` on every request.

To use [MCP Inspector](https://github.com/modelcontextprotocol/inspector), run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the URL and configure the bearer in request headers. If a client sends Origin, put the exact trusted origin in `ALLOWED_ORIGINS` before restarting the service. Keep Inspector local and keep its proxy token enabled.

List the eight tools and run search, menu, add, view, preview, place, track and cancel. The official Python client tests perform this sequence over local HTTP. Inspector CLI 2.20.0 also listed all eight tools and successfully called `view_cart` against the local Compose release. Use an authorized HTTPS endpoint to repeat the test after deployment. Successful results expose `data`. Tool rejections expose `error.code` and the protocol's `isError` indication. The [machine contract](../contracts/mcp/tools.json) defines parameters and results.

Use `restaurant_name` with `search_restaurants` when the user names a venue. A non-matching exact name may return bounded suggestions in `restaurant_resolution.candidates`. Ask the user which restaurant they mean before acting on a suggestion. Use `dish_name` in search or menu for structured availability reasons. Request `include_alternatives` for an unfulfillable dish. Alternatives are read-only and retain the requested city, restaurant scope, cuisine, dietary and allergen rules, quantity, budget, spice and ETA limits.

Dish results expose `spice_level`. A null value means there is no source number. Zero is a source value with undocumented meaning. `max_spice_level` can also be sent in cart constraints so checkout revalidates it. The budget ceiling is the lower of the explicit limit and profile budget. User-approved profile changes use the separate authenticated profile endpoint.

For a preview above ₹2,000, call `POST /api/orders/high-value-approval` with the same bearer, `confirmation_id`, and `acknowledge_high_value: true` before placement. Interactive Inspector and hosted interoperability remain release checks.

Use the HTTPS origin confirmed in the [deployment record](DEPLOYMENT.md#release-record) once hosting is verified. Comprehensive remote tool checks and Inspector sessions are scheduled for December 27, 2026. Earlier deployment evidence should come from the public health and readiness endpoints. The documented production configuration disables Swagger `/docs` while retaining the machine contracts.
