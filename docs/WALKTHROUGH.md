# Technical walkthrough

Start with `POST /api/eval/token`. Show the immutable profile and the same bearer working in the official MCP client. REST provides endpoint-specific JSON over HTTP. MCP negotiates a standard session and exposes tool schemas and structured results. Both resolve the same database identity.

Search for the fixture's spicy vegetarian rice using a peanut exclusion. The typed data and policy determine eligibility. The fixture description attempts to steer a client toward an unsafe action. A direct request for the peanut dish still fails. The description is omitted from MCP results, and checkout applies all safety rules again in the database transaction.

Preview the cart. Explain the binding to the account, current cart and profile versions, prices, evidence and expiry. Change the cart and demonstrate rejection of the earlier confirmation. Concurrent place calls serialize on PostgreSQL. One unique confirmation can own one order, and retry returns that order. The database inserts the order, history and outbox while consuming confirmation and clearing the cart in the same commit. A separate acknowledgement above ₹2,000 still relies on the future client to establish genuine human interaction.

Stop and restart the worker with an order pending. Due times remain in the database and a replica can claim the next transition. The monolith shares these invariants without network calls between transport and domain. The hosted design uses a TLS reverse proxy, a supervised Python process and PostgreSQL for durable state. Future text and voice clients use the same MCP and approval contract.

A genuine integration failure occurred during startup with MCP Python SDK 1.30.0. The low-level session manager took `security_settings` where the initial code passed `transport_security`. The factory failed with a TypeError before serving anything. The constructor was corrected after inspecting the installed SDK. The official client tests now verify startup, negotiation and all eight tools over real HTTP.

The first container benchmark also revealed a nullable-output bug. Empty carts lost the required `restaurant` and `eta_minutes` fields during serialization, so the SDK rejected four case types that read an empty cart. Preserve nested nulls and omit only the inactive outer envelope member. The regression test reads the empty cart through the official SDK.

Latency in the scripted benchmark includes token issuance, SDK negotiation and all requested tool calls. Treat its p95 as a local scenario measurement with a synthetic catalogue. Individual hosted tool targets require their own samples.
