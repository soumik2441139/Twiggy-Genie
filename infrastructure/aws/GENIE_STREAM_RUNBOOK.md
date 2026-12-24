# Twiggy Genie Streaming Gateway — Local Deployment & Rollback Runbook

**Status:** Prepared locally only. **Do NOT execute deployment commands without explicit owner approval.**

## 1. Verified Runtime & AWS Lambda Web Adapter Configuration

| Parameter | Value |
| --- | --- |
| Function name | `twiggy-genie-stream` |
| Region | `us-east-1` |
| Architecture | `arm64` |
| Runtime | `python3.12` |
| Handler | `run.sh` (executable Uvicorn entrypoint inside ZIP) |
| Lambda Web Adapter Layer (ARM64, verified) | `arn:aws:lambda:us-east-1:753240598075:layer:LambdaAdapterLayerArm64:30` |
| Function URL `InvokeMode` | `RESPONSE_STREAM` (`AuthType: NONE`; app enforces per-user Bearer auth) |
| Memory | `512 MB` (tune only after Dec 27 measurements) |
| Timeout | `300s` (outer Lambda cap; app turn deadline `25s`, lease TTL `45s`, order stream bounded to `120 × 2s = 240s` so cleanup always completes before timeout) |
| Provisioned Concurrency | **None** (zero fixed idle cost) |
| CloudWatch Log Retention | `14 days` |

## 2. Required Environment Variables (Placeholders Only)

```env
AWS_LAMBDA_EXEC_WRAPPER=/opt/bootstrap
AWS_LWA_INVOKE_MODE=response_stream
AWS_LWA_PORT=8080
AWS_LWA_READINESS_CHECK_PATH=/health/ready
ENVIRONMENT=production
DATABASE_URL=<neon-postgresql-connection-string>
COMMERCE_BASE_URL=https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws
MCP_URL=https://lkjmi6eeg224jugphxgqzjgeei0etdgf.lambda-url.us-east-1.on.aws/mcp
BEDROCK_REGION=us-east-1
GENIE_PRIMARY_PROVIDER=bedrock
BEDROCK_PRIMARY_MODEL=us.amazon.nova-2-lite-v1:0
GENIE_SECONDARY_PROVIDER=gemini
GEMINI_SECONDARY_MODEL=gemini-4-neon
GEMINI_SECONDARY_THINKING_LEVEL=medium
GEMINI_SECONDARY_ENABLED=false
# Manual rollback option only (never auto-routed while GENIE_SECONDARY_PROVIDER=gemini):
BEDROCK_SECONDARY_MODEL=global.anthropic.claude-haiku-4-5-20251001-v1:0
ALLOWED_ORIGINS=["https://<approved-cloudflare-pages-host>.pages.dev"]
VOICE_ENABLED=false
GEMINI_LIVE_MODEL=<awaiting-owner-approval>
GEMINI_API_KEY=<set-only-when-gemini-secondary-or-voice-approved>
```

## 3. Concurrency & Connection Discipline

- **Account concurrency note**: Each active G3 SSE order stream occupies 1 Lambda execution slot for up to 240s (or until terminal state `DELIVERED`/`CANCELLED` or client disconnect). Frontend enforces at most 1 SSE stream per non-terminal order and stops immediately on terminal state, unmount, or logout.
- **Neon connection discipline**: `PostgresSessionStore` opens short transactions ONLY for lease acquisition, state save, and release—never held during Bedrock streaming, MCP calls, or SSE delivery.

## 4. Rollback Plan

1. Preserve the prior working ZIP artifact (`dist/twiggy-genie-stream-prev.zip`) and known-good `main` commit (`c7f7288`) before any update.
2. **Fast disable (no redeploy)**: Set `GEMINI_SECONDARY_ENABLED=false` on `twiggy-genie-stream` so Nova 2 Lite operates solo cleanly. To manually roll back to Claude Haiku 4.5, set `GENIE_SECONDARY_PROVIDER=bedrock`.
3. **Artifact rollback**: Revert code via `aws lambda update-function-code --function-name twiggy-genie-stream --zip-file fileb://dist/twiggy-genie-stream-prev.zip --region us-east-1`.
4. Existing commerce Lambda (`twiggy-genie-api`) and Neon PostgreSQL remain completely independent and unaffected.
