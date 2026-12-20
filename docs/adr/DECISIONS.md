# Architecture decisions

| Decision | Context and alternatives | Rationale, consequence and revisit trigger |
| --- | --- | --- |
| 01 Modular monolith | Separate transport services introduce network and release coordination. | Share a deployable service with independent transport and domain modules. Split after measured scaling divergence. |
| 02 PostgreSQL | SQLite and document stores are alternatives for durable state. | Relational invariants, row locks and schema migrations fit commerce. Reassess the pool when connection or latency data warrants. |
| 03 Deterministic guardrails | Prompt-only enforcement depends on model behavior. | Enforce declared constraints in shared code at each action. Review label mappings against organizer data. |
| 04 MCP transport | Legacy SSE, custom RPC and OAuth were considered. | Use the official SDK over stateless Streamable HTTP with judge-compatible bearer. Add OAuth only with a verified client requirement. |
| 05 Confirmation | An immediate write hides the accepted total. | Require expiring preview binding and an additional high-value acknowledgement. Add independent consent with an authenticated client. |
| 06 Idempotency | Retries and concurrent requests can duplicate orders. | PostgreSQL owner locks, atomic placement and unique confirmation references support replicas. Revisit granularity if owner contention is measured. |
| 07 Persistent simulator | In-memory timers lose state and a broker adds cost. | Persist due times and claim bounded batches. Consider scheduled workers if polling dominates Neon compute. |
| 08 Retrieval | Organizer menus are structured and modest in size. | Apply SQL and deterministic eligibility filters before ranking. Measure relevance with official cases. |
| 09 AWS | TLS, a continuous worker and remote MCP are required. | Prepare ECS Fargate, ALB, Neon and managed secrets. Prefer a cheaper tier only after equivalent remote and lifecycle checks. |
| 10 Bedrock and voice | Provider behavior and costs can change. | Keep provider integration in future client layers. Benchmark before selecting defaults. |
| 11 Vector search | Structured hard filters have authoritative evidence. | Defer vectors until lexical recall gaps are measurable. Semantic scores may rank eligible rows only. |
| 12 Provider independence | REST and MCP share the same transaction rules across models. | Keep typed, provider-neutral contracts. Isolate provider-specific retries and metrics in the client runtime. |
