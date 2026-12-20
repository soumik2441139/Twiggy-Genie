# Threat model

| Boundary | Controls | Remaining exposure |
| --- | --- | --- |
| Client identity | Argon2id passwords, expiring opaque bearer credentials, no raw secrets in the database, refresh rotation and logout. | A stolen access token can be used until expiry or revocation. |
| Evaluation token issuance | Strict input, 32 KiB cap, PostgreSQL rate buckets, fresh immutable evaluation profiles, preview and order quotas. | Distributed callers can exhaust the global budget. Tune limits against judge traffic and monitor rejection rates. |
| Object access | Resolve identity from bearer on REST and every MCP HTTP request. Query orders and events by owner and ID. | Ownership is enforced by the application and foreign keys. Database grants matter for a compromised process. |
| Catalogue injection | Preserve descriptions as source data, flag selected patterns and omit descriptions from tool results. | Names are still untrusted data. Detection is supplementary and a model may misinterpret visible text. |
| Action safety | Revalidate profile, stricter cart limits, diet, indeterminate allergens, money, availability and confirmation at write time. | Guarantees depend on accurate source evidence and the validated taxonomy. |
| Checkout consent | Expiring scoped confirmation and additional high-value acknowledgement. | An authenticated client can still call preview and place. Independent evidence of human consent requires the future approval channel. |
| Replay and races | Unique order by confirmation, scoped idempotency keys, row locks and atomic immutable snapshots. | PostgreSQL outages prevent writes. Safe retry uses the original confirmation. |
| HTTP and telemetry | Trusted Host and Origin, TLS on AWS, parameterized SQL, bounded schemas and responses, sanitized logs and OTLP. | The custom bearer workflow lacks OAuth discovery. Protect logs and verify the ingress configuration before release. |

The current negative tests exercise malformed requests, isolation, replay and stale checkout evidence. Hosted perimeter, organizer-supplied labels and real traffic still need verification.
