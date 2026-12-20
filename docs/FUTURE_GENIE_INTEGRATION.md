# Future Genie integration

Use the same auth session and MCP tool schemas as an external assistant. The profile supplies declared constraints. `GET /api/profile/preferences` derives a bounded summary from recent delivered orders and includes sample count and provenance. Inferences may rank eligible options. Only declared constraints affect enforcement.

Treat catalogue outputs as untrusted tool data. Ask users to resolve ambiguity or unknown evidence. Present the immutable preview before requesting approval. Add a user-only approval channel that records the preview ID, actor, interaction timestamp and channel. Do not give its credential to the model. For status updates, consume the owner-scoped order event cursor.

Keep provider adapters outside the commerce service. Record provider and model ID, tokens by type, retries, duration, request and session cost, tools per task and cost per successful task. Evaluate a simple isolated tool caller, a guardrailed caller and an optimized harness over the same official cases and authoritative assertions before adjusting prompts or routing.
