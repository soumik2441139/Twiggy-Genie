# Deployment and cost

The selected no-domain configuration uses the [ECS Express Mode template](../infrastructure/aws/ecs-express.yml) and the non-root, pinned [Docker image](../backend/Dockerfile). Express provisions a managed ALB and a public HTTPS hostname under `ecs.us-east-1.on.aws`. The template uses one 0.5 vCPU/1 GiB Fargate task, a scoped execution role, a project database secret and a 14-day CloudWatch log group. Keep the application free of AWS credentials and use Neon for persistent storage. The [standard ECS template](../infrastructure/aws/ecs.yml) is retained for deployments that already have an approved hostname and ACM certificate. [AWS Express service setup](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-getting-started.html).

## Local container

Use the generated .env from the README. From the repository root run:

```powershell
docker compose up -d --wait db
docker compose --profile api run --rm api alembic upgrade head
docker compose --profile api up -d --build --wait api
Invoke-RestMethod http://127.0.0.1:8000/health/ready
```

Install the catalogue with the local ingestion command. The optional `API_PORT` and `POSTGRES_PORT` select loopback ports. Keep the host DSN port and the latter variable in sync. Docker connects to PostgreSQL with its internal Compose name.

## Release record

| Item | Status |
| --- | --- |
| Deployment source | Integrated `develop` revision, tagged by full Git SHA |
| Target | ECS Express Mode on Fargate, AWS-managed HTTPS hostname and dedicated Neon PostgreSQL in US East (N. Virginia) |
| Hosted backend, `/mcp`, evaluation-token and health URLs | Pending a verified HTTPS release |
| ECR image and deployed commit | Provisioning on hold at the owner's direction |
| Hosted schema and data | Migration and import pending. Alembic head is `0002`. The organizer dataset remains unavailable. |
| Preflight | Local build and health checks only, with comprehensive verification scheduled for December 27, 2026 |

When the service becomes reachable, record the observed HTTPS origin, exact ECR tag and digest, deployed commit, UTC timestamp, migrations and data source. Publish `/mcp` and `POST /api/eval/token` URLs against that same origin. Track resource identifiers and operational details in the deployment handover. Availability is required through January 31, 2027.

## Hosted release sequence

1. Obtain owner approval for recurring cost and use authorized AWS credentials. Verify two public subnets in distinct availability zones, a private immutable-tag ECR repository and a project-specific Secrets Manager secret encrypted with the AWS managed key. Do not purchase a domain, create a Route 53 zone, or change another project's DNS. Keep AWS and Neon in US East (N. Virginia) for this configuration.
2. Keep two Neon connection strings in secure operator storage. Use a direct migration role for Alembic and grant the app role SELECT, INSERT and UPDATE on its tables, DELETE where it needs cart/retention cleanup, and access to generated sequences. For Neon transaction pooling use a pooled application DSN with `sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt`. The driver disables automatic prepared statements. Put the full pooled DSN in the stack's database secret.
3. Run `alembic upgrade head` with the direct DSN against the dedicated database and confirm the recorded revision with `alembic current`. Use the same schema owner and grant default privileges for future migrations. If the organizer dataset remains unavailable, load `data/fixtures/development.json` and record it as synthetic. Never use another application's database.
4. Deploy with `aws cloudformation deploy --region us-east-1 --template-file infrastructure/aws/ecs-express.yml --stack-name twiggy-commerce-express --capabilities CAPABILITY_IAM --parameter-overrides file://deployment-parameters.json`. Install the verified digest with `ContainerImage`. Bootstrap with `PublicHostname=localhost` and `EvalEnabled=false`. Read the stack's `Endpoint` output, confirm it is the AWS-provided HTTPS URL, and inspect the managed ALB subnets and task ingress. Redeploy the same image with the exact hostname, the managed ALB subnet CIDRs in `ProxyCidrs`, and `EvalEnabled=true` for judging. Leave `AllowedOriginsJson=[]` until a trusted browser client exists. When a secret rotates, roll the service to a fresh task revision.
5. Before December 27, check TLS, `/health/live`, `/health/ready` and ECS target health from an independent client. Inspect task placement, security groups and CloudWatch startup output. On December 27, verify bearer and protocol headers end to end, run the deferred authentication, evaluation-token, SDK, streaming and simulator checks, and save redacted evidence.

### Build and publish

Use a clean checkout of the approved `develop` commit. The repository is assumed to be provisioned with immutable image tags. Export AWS credentials through the approved credential provider.

```powershell
$revision = (git rev-parse HEAD).Trim()
$region = 'us-east-1'
$account = (aws sts get-caller-identity --query Account --output text).Trim()
$registry = "$account.dkr.ecr.$region.amazonaws.com"
$image = "${registry}/twiggy-commerce:${revision}"
docker build --platform linux/amd64 --build-arg "VCS_REF=$revision" -t $image backend
if ($LASTEXITCODE -ne 0) { throw 'Image build failed' }
aws ecr get-login-password --region $region | docker login --username AWS --password-stdin $registry
if ($LASTEXITCODE -ne 0) { throw 'ECR login failed' }
docker push $image
if ($LASTEXITCODE -ne 0) { throw 'Image upload failed' }
aws ecr describe-images --region $region --repository-name twiggy-commerce --image-ids "imageTag=$revision" --query 'imageDetails[0].imageDigest' --output text
```

Set `ContainerImage` to the repository URI plus `@sha256:…` from the verified ECR result. Before deploying a revision, preserve the previous image digest and task definition. Roll back by redeploying the previous known-good digest with the same stack parameters after checking migration compatibility. Express Mode manages health, canary rollout and recovery. Schema rollback is a separate change and must preserve user and order data.

The verification workflow is dispatch-only. No push, PR or deployment automatically launches the full suite. GitHub requires the dispatch workflow to exist on the default branch before it can dispatch against another ref. While `main` is held for release, run the [documented local commands](../README.md#verification) on December 27 or dispatch against `develop` once an approved release puts the workflow on `main`. [GitHub dispatch requirements](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow).

### Configuration

| Setting | Default or intent |
| --- | --- |
| `ENVIRONMENT` | development, test, staging or production |
| `DATABASE_URL` | required psycopg DSN, TLS hostname verification required in hosted modes |
| `DATABASE_POOL_SIZE` | 5 per process, zero overflow |
| `TRUSTED_HOSTS` | JSON array, exact hosted DNS name in production |
| `ALLOWED_ORIGINS` | JSON array of exact browser origins, empty by default |
| `UVICORN_PORT` | 8000 by default in the image. The ECS `ApplicationPort` sets the listener and target together. |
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

Budget approximately $67–70/month for Express Mode and continuously active Neon Launch under these assumptions, including a small allowance for managed rollout and CloudWatch. Express Mode does not have its own service surcharge. The estimate includes conservatively billed public IPv4s and does not depend on another service sharing its ALB. No model calls are required. [Express pricing](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-overview.html) · [Neon pricing](https://neon.com/pricing).

## AWS-provided HTTPS and MCP

| Option | Decision |
| --- | --- |
| ECS Express Mode with managed ALB | Selected pending approval. The AWS-generated certificate and hostname avoid domain and DNS work. No cache sits between viewer and app. Pass HTTP bodies, status codes, bearer authentication, `Accept`, `Content-Type`, `Origin`, `MCP-Protocol-Version`, and session or event headers as present. Keep the application's `Cache-Control: no-store`. The ALB closes idle connections under its configured timeout, so verify any long-lived streaming on the real route. |
| CloudFront default hostname with VPC origin | Viable alternative. Use an AWS-provided `cloudfront.net` hostname, private origin access, HTTPS, all HTTP methods needed by the API, managed `CachingDisabled` and an origin policy forwarding the bearer, protocol headers and query parameters. `AllViewerExceptHostHeader` forwards these headers and rewrites Host to the origin hostname, which must be the app's trusted Host. Disable compression for potentially streamed responses and use zero error caching. Verify response framing, origin timeouts and authentication. |
| Lightsail container endpoint | Lower compute cost and automatic HTTPS. Its deployment environment values lack the prepared scoped ECS runtime secret path. |
| EC2 with HTTPS edge | Lower instance-only cost, but requires an HTTPS edge or certificate strategy plus host patching, egress, logging, secret retrieval and recovery. The raw instance estimate in the table excludes those dependencies. |

The MCP server remains official, stateless Streamable HTTP and continues to use its existing JSON response mode. No custom proxy transformation or caching layer is needed for Express. This design is documented, not live-verified. [ALB idle timeout](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/edit-load-balancer-attributes.html) · [CloudFront VPC origins](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html) · [CloudFront origin headers](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/using-managed-origin-request-policies.html).

Pricing references include [Fargate](https://aws.amazon.com/fargate/pricing/), [ALB](https://aws.amazon.com/elasticloadbalancing/pricing/), [VPC](https://aws.amazon.com/vpc/pricing/), [EC2](https://aws.amazon.com/ec2/pricing/on-demand/), [EBS](https://aws.amazon.com/ebs/pricing/), [Lightsail](https://aws.amazon.com/lightsail/pricing/), [ECR](https://aws.amazon.com/ecr/pricing/), [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/), [Secrets Manager](https://aws.amazon.com/secrets-manager/pricing/) and [Neon](https://neon.com/pricing).
