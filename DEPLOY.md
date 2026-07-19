# Deployment Guide — Price Monitoring Bot

## What Was Fixed Before This Guide

Two bugs in `template.yaml` were corrected:

1. **`CommonLayer` was missing `Metadata: BuildMethod: python3.12`** — without it, `sam build` skips installing the Python packages and the layer is empty at runtime.
2. **`BotHandler` was missing a DynamoDB policy for `MonitoringsTable`** — the `/my_monitorings` command, `create_monitoring`, and `delete_monitoring` flows all write/read this table, so the function would have thrown `AccessDeniedException` errors.

---

## Prerequisites

| Tool | Minimum version | Install |
|------|----------------|---------|
| AWS CLI | v2 | https://docs.aws.amazon.com/cli/latest/userguide/install-cliv2.html |
| SAM CLI | 1.100+ | https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html |
| Docker | any recent | Required to build the `DailyMonitor` Docker image |
| Python | 3.12 | Only needed to run tests locally; Lambda uses its own runtime |

---

## Required AWS Permissions

The deploying IAM user/role needs at minimum:

- `cloudformation:*` — SAM deploys via CloudFormation
- `lambda:*` — create/update Lambda functions and layers
- `dynamodb:*` — create DynamoDB tables
- `apigateway:*` — create HTTP API (API Gateway v2)
- `ecr:*` — create ECR repository and push Docker image for DailyMonitor
- `s3:*` — SAM uploads deployment artifacts to S3
- `iam:CreateRole`, `iam:AttachRolePolicy`, `iam:PassRole` — SAM creates execution roles
- `scheduler:*` — EventBridge Scheduler for the daily 05:00 UTC trigger

---

## Environment Variables / Parameters

### CloudFormation Parameters (passed at deploy time)

| Parameter | Required | NoEcho | Description |
|-----------|----------|--------|-------------|
| `BotToken` | Yes | Yes | Telegram Bot API token from @BotFather |
| `WebhookSecretToken` | Yes | Yes | Secret token set on the Telegram webhook (any random string, e.g. 32-char hex) |

### Lambda Environment Variables (set by SAM automatically)

| Variable | Set by | Description |
|----------|--------|-------------|
| `DYNAMODB_TABLE_PREFIX` | SAM (`!Ref AWS::StackName`) | Prefix for all DynamoDB table names; equals the CloudFormation stack name |
| `DAILY_MONITOR_FUNCTION_NAME` | SAM (`!Ref DailyMonitor`) | ARN of the DailyMonitor Lambda; used by BotHandler to invoke it for `/check_now` |
| `BOT_TOKEN` | CloudFormation parameter | Telegram token, injected into both Lambda functions |
| `WEBHOOK_SECRET_TOKEN` | CloudFormation parameter | Webhook secret, injected into BotHandler only |
| `SCRAPE_CONCURRENCY` | Hardcoded in template (`10`) | Max parallel scrape workers in DailyMonitor |

### Optional Runtime Tuning (not in template — add to SAM Globals if needed)

| Variable | Default | Description |
|----------|---------|-------------|
| `MANUAL_CHECK_COOLDOWN_MINUTES` | `10` | Minimum minutes between manual `/check_now` calls per item |

---

## AWS Resources Created by the Stack

| Resource | Type | Notes |
|----------|------|-------|
| `<stack>-users` | DynamoDB table | User registry; GSI on `username` |
| `<stack>-items` | DynamoDB table | Monitored items per user; GSI on `item_id` |
| `<stack>-monitorings` | DynamoDB table | Per-shop price+availability; GSI on `telegram_user_id` |
| `<stack>-shops` | DynamoDB table | Domain → shop_id registry |
| `<stack>-conversation_state` | DynamoDB table | FSM state; TTL of 30 min |
| `<stack>-price_history` | DynamoDB table | Price change log |
| `<stack>-common` | Lambda Layer | Shared Python packages (httpx, pydantic, boto3, etc.) |
| `BotHandler` | Lambda (zip) | Receives Telegram webhook POSTs; 256 MB, 30s timeout |
| `DailyMonitor` | Lambda (Docker/ECR) | Daily price scraping; 1024 MB, 5-min timeout |
| HTTP API | API Gateway v2 | `POST /webhook` endpoint for Telegram |
| EventBridge Scheduler | Schedule | Triggers DailyMonitor at 05:00 UTC every day |
| ECR Repository | Elastic Container Registry | Stores the DailyMonitor Docker image |
| IAM Execution Roles | IAM | One per Lambda, with least-privilege DynamoDB + invoke policies |

---

## First Deploy

```bash
# 1. Build everything (Lambda zip + Docker image for DailyMonitor + Layer packages)
sam build

# 2. Deploy interactively — SAM will prompt for all parameters and create samconfig.toml
sam deploy --guided
```

SAM will ask:

```
Stack Name [price-monitoring-bot]:        # choose a stack name (used as table prefix)
AWS Region [us-east-1]:                   # target region
Parameter BotToken []:                    # paste the Telegram bot token
Parameter WebhookSecretToken []:          # paste/generate a secret token
Confirm changes before deploy [y/N]: y
Allow SAM CLI IAM role creation [Y/n]: Y
Save arguments to configuration file [Y/n]: Y  # creates samconfig.toml for future deploys
```

After successful deploy, SAM prints the `WebhookUrl` output:

```
Outputs
---------------------------------------------------------------
Key    WebhookUrl
Value  https://<api-id>.execute-api.<region>.amazonaws.com/webhook
```

---

## Post-Deploy: Register the Telegram Webhook

This is a one-time manual step. Run the following (replace placeholders):

```bash
BOT_TOKEN="<your-bot-token>"
WEBHOOK_URL="https://<api-id>.execute-api.<region>.amazonaws.com/webhook"
SECRET_TOKEN="<your-webhook-secret-token>"

curl -s "https://api.telegram.org/bot${BOT_TOKEN}/setWebhook" \
  --data-urlencode "url=${WEBHOOK_URL}" \
  --data-urlencode "secret_token=${SECRET_TOKEN}"
```

Expected response: `{"ok":true,"result":true,"description":"Webhook was set"}`

Verify with:

```bash
curl "https://api.telegram.org/bot${BOT_TOKEN}/getWebhookInfo"
```

---

## Subsequent Deploys

After the first deploy, `samconfig.toml` is created. Future deploys are:

```bash
make deploy          # runs: sam build && sam deploy --guided
# OR, non-interactively using saved config:
sam build && sam deploy
```

---

## Local Development

See [local/docker-compose.yml](local/docker-compose.yml) for a local DynamoDB instance.

```bash
# Start local DynamoDB
docker-compose -f local/docker-compose.yml up -d

# Create tables locally
python local/scripts/create_tables.py

# Run tests (uses moto to mock DynamoDB in-process — no Docker needed)
pytest
```

Local `.env` file (gitignored):

```env
BOT_TOKEN=<telegram-bot-token>
WEBHOOK_SECRET_TOKEN=<any-string>
DYNAMODB_ENDPOINT=http://localhost:8000
DYNAMODB_TABLE_PREFIX=local
```

---

## DynamoDB Table Name Pattern

All table names follow: `<stack-name>-<table>`, e.g. with stack name `price-bot`:

- `price-bot-users`
- `price-bot-items`
- `price-bot-monitorings`
- `price-bot-shops`
- `price-bot-conversation_state`
- `price-bot-price_history`
