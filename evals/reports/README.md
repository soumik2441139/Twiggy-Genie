# Local verification evidence

The latest run used Python 3.12.10 on Windows 11 with 12 logical processors and a Linux Docker Compose API and PostgreSQL 16 on the same host. It measured 40 runs of 8 development cases at concurrency 4, following one warm-up run of each case. Token issuance, MCP negotiation and tool calls are included in the scenario elapsed time.

| Measurement | Result |
| --- | ---: |
| Successful cases | 40 / 40 |
| Observed constraint violations | 0 |
| Mean tool calls | 3.75 |
| Scenario p50 / p95 / p99 | 3,134 / 5,131 / 5,511 ms |
| Scenario throughput | 1.18 per second |
| Client p95 view cart / search | 881 / 1,485 ms |
| Client p95 add to cart | 1,322 ms |
| Client p95 preview / place | 779 / 1,096 ms |
| Models called / inference cost | 0 / $0 |

The client timings missed the proposed 250 ms warm-read and 300 ms cart mutation targets. Search and preview had five samples each. The API's local HTTP logs recorded a mixed MCP request p95 of 185 ms across 276 successful responses, including initialization and tool requests. That grouping is not a per-tool latency measure. No AWS, Neon or ALB latency was measured.

[Full run](local-compose.json) contains per-case and per-tool samples. It records the executable revision and a dirty working tree due to import-order cleanup. The [first run](local-compose-initial.json) passed 20 of 40 and exposed the nullable MCP output bug documented in the [walkthrough](../../docs/WALKTHROUGH.md).

[PostgreSQL plans](local-query-plans.json) used the small fixture and read-only EXPLAIN ANALYZE. A representative catalogue search took 0.41 ms of DB execution for four rows, due orders took 0.09 ms and expiring confirmations took 0.11 ms. These are individual query observations, not percentiles or claims about the organizer dataset.

The final local suite passed 56 pytest cases with zero skips and one Starlette TestClient deprecation warning. Contract generation, Alembic drift check, Ruff, MyPy, the Linux image build and the CloudFormation lint completed. The runtime dependency audit reported no known findings for the locked versions against its advisory source. Inspector CLI 2.20.0, run from the official container, listed all eight tools and verified that `view_cart` returned `total_minor: 0` and `restaurant: null` for a fresh evaluation account.
