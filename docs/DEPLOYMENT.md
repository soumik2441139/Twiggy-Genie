# Deployment and cost

The repository contains a non-root, pinned [Docker image definition](../backend/Dockerfile) and an [ECS Fargate CloudFormation template](../infrastructure/aws/ecs.yml). The template uses a TLS ALB, a rolling deployment circuit breaker, one 0.5 vCPU/1 GiB task by default, a scoped task execution role, Secrets Manager, and a 14-day CloudWatch log group. Tasks accept application traffic only from the ALB security group. They use public subnet egress without a NAT gateway, and the database resides in Neon. The app needs no task role because it calls no AWS APIs.

## Local container

Use the generated .env from the README. From the repository root run:

```powershell
docker compose up -d --wait db
docker compose --profile api run --rm api alembic upgrade head
docker compose --profile api up -d --build --wait api
Invoke-RestMethod http://127.0.0.1:8000/health/ready
```

Install the catalogue with the local ingestion command. The optional `API_PORT` and `POSTGRES_PORT` select loopback ports. Keep the host DSN port and the latter variable in sync. Docker connects to PostgreSQL with its internal Compose name.

## Hosted release sequence

1. Use approved AWS credentials and a project budget alarm. Choose the AWS/Neon regions together. Prepare a VPC with two public ALB subnets, DNS, an ACM certificate, a private ECR repository and a Secrets Manager secret encrypted with the AWS managed key. Push the verified image and use its digest in the stack.
2. Keep two Neon connection strings in secure operator storage. Use a direct migration role for Alembic and grant the app role SELECT, INSERT and UPDATE on its tables, DELETE where it needs cart/retention cleanup, and access to generated sequences. For Neon transaction pooling use a pooled application DSN with `sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt`. The driver disables automatic prepared statements. Put the full pooled DSN in the stack's database secret.
3. Run `alembic upgrade head` and `alembic check` with the direct DSN against the intended database. Run profile and import for the authorized dataset. Use same schema owner and grant default privileges for future migrations as appropriate.
4. Deploy the stack with `aws cloudformation deploy --template-file infrastructure/aws/ecs.yml --stack-name twiggy-commerce --capabilities CAPABILITY_IAM --parameter-overrides file://deployment-parameters.json`. The local CLI file contains the named parameters from the template. Use the ALB subnet CIDRs for `ProxyCidrs` and provide the deployed hostname in `PublicHostname`. Set `EvalEnabled=true` on the judge environment. Point DNS to the ALB and wait for matching healthy targets. If a secret is rotated, force a new ECS deployment.
5. From an independent client verify TLS, readiness, auth, `POST /api/eval/token`, negotiation through the real SDK, list and call all eight tools and run authorized evaluation cases. Exercise one restart against a pending order and confirm status progression. Save only redacted evidence. Before any rollback, check database compatibility with the last image. ECS rolls back unhealthy task revisions, while database migrations require separate change control.

### Configuration

| Setting | Default or intent |
| --- | --- |
| `ENVIRONMENT` | development, test, staging or production |
| `DATABASE_URL` | required psycopg DSN, TLS hostname verification required in hosted modes |
| `DATABASE_POOL_SIZE` | 5 per process, zero overflow |
| `TRUSTED_HOSTS` | JSON array, exact hosted DNS name in production |
| `ALLOWED_ORIGINS` | JSON array of exact browser origins, empty by default |
| `EVAL_ENABLED` | false by default, on for judges |
| `EVAL_PER_MINUTE` / `EVAL_GLOBAL_PER_MINUTE` | 30 per source and 120 global, shared across replicas |
| `EVAL_TOKEN_SECONDS` / `ACCESS_TOKEN_SECONDS` / `REFRESH_TOKEN_SECONDS` | 3600 / 900 / 2592000 |
| `CONFIRMATION_SECONDS` | 300 |
| `SIMULATOR_ENABLED` / `SIMULATOR_POLL_SECONDS` / `SIMULATOR_STEP_SECONDS` | true / 2 / 30 |
| `DELIVERY_KMH` | 20 km/h for distance estimates |
| `OTLP_ENDPOINT` | optional collector base URL, app appends traces or metrics path |

Use actual trusted proxies in `--forwarded-allow-ips`. Keep CloudWatch JSON logs restricted. With an OTLP collector, export to your configured X-Ray or CloudWatch-compatible backend. Alarm on 5xx, rate-limit saturation, target health and database connection pressure. Measure simulator lag with due timestamps. Schedule `python -m app.maintenance --apply` daily with approved database permissions after reviewing its dry run. It prunes synthetic accounts after seven days, expired sessions and old rate windows. Regular account/order retention belongs to the project's data policy.

### Monthly comparison

Illustrative USD in US East (N. Virginia), 730 hours, before tax, DNS, credits and traffic overages. Reprice the actual deployment region before provisioning.

| Option | Estimate | Assumptions |
| --- | ---: | --- |
| ECS Fargate + ALB | about $47 AWS, plus Neon | ~$18.02 task, ~$16.43 ALB hours, ~$0.58 at 0.1 LCU average, ~$10.95 for two ALB IPv4 addresses and one task IPv4, ~$0.40 one secret, ~$0.10 1 GB ECR and ~$0.50 for 1 GB logs |
| EC2 t4g.micro + gp3 | about $11 AWS, plus Neon | ~$6.13 instance, $3.65 IPv4, ~$0.80 for 10 GB disk, plus logs and secrets. Requires ARM image, host patching and TLS administration. |
| Lightsail container Small | about $15 AWS, plus Neon | one 0.5 shared vCPU/1 GB node with bundled HTTPS, plus any external logs or excess transfer. Verify remote MCP behavior. |
| Neon Free / Launch | $0 within limits, or about $19.70 for Launch | 182.5 CU-hours for a continuously active 0.25 CU database at $0.106 per CU-hour plus 1 GB storage at $0.35. The free allocation is 100 CU-hours per project. Persistent polling can keep a compute active. |

Fargate and ALB give direct health probes and revision rollback with a well-supported long-lived container model. A task public IP with restricted ingress avoids a NAT gateway's illustrative $32.85 monthly base charge per gateway, plus processing. To reduce cost, measure polling and Neon active compute, share existing ingress only if authorized, or validate Lightsail remotely. Cold hosting can delay both commands and worker recovery and should be measured separately. AWS credit coverage is unverified. This phase makes zero inference calls and incurs zero LLM cost. Future Bedrock and voice costs depend on provider and measured token or audio usage.

Pricing references include [Fargate](https://aws.amazon.com/fargate/pricing/), [ALB](https://aws.amazon.com/elasticloadbalancing/pricing/), [VPC](https://aws.amazon.com/vpc/pricing/), [EC2](https://aws.amazon.com/ec2/pricing/on-demand/), [EBS](https://aws.amazon.com/ebs/pricing/), [Lightsail](https://aws.amazon.com/lightsail/pricing/), [ECR](https://aws.amazon.com/ecr/pricing/), [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/), [Secrets Manager](https://aws.amazon.com/secrets-manager/pricing/) and [Neon](https://neon.com/pricing).
