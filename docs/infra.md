# AWS deployment

ContractReview runs on AWS as a **"full" stack you create for a demo and destroy afterwards**,
one command each. Everything is Terraform (`infra/terraform`); the scripts in `scripts/aws`
orchestrate the steps Terraform can't (building the image, uploading the web app, seeding).

## Architecture

```
                       ┌──────────────────────── AWS (us-east-1) ─────────────────────────┐
Browser ──HTTPS──► CloudFront (dxxxx.cloudfront.net)                                       │
   │                 ├─ /        ─► S3 site bucket (React app + config.json, OAC-only)      │
   │                 └─ /api/*   ─► ALB  (only CloudFront IPs + secret header)              │
   │                                  │  public subnets                                    │
   │                                  ▼                                                     │
   │                           ECS Fargate: FastAPI  (private subnets, 1-2 tasks)           │
   │                             ├─► RDS PostgreSQL 16 + pgvector   (private)               │
   │                             ├─► S3 docs bucket (original files, SSE-KMS)  ◄ gateway endpoint
   │                             ├─► Bedrock: Titan embeddings, Claude fallback ◄ interface endpoint
   │                             ├─► Secrets Manager (API keys; RDS-managed DB password)    │
   │                             └─► NAT ─► Anthropic API, LangSmith                        │
   └──sign-in──► Cognito hosted UI (ID token checked by the API on every request)           │
                       └──────────────────────────────────────────────────────────────────┘
```

| Piece | Module | Notes |
|---|---|---|
| VPC, 2 AZs, 1 NAT, endpoints | `network` | S3 gateway endpoint (free); Bedrock interface endpoint keeps embedding text on the AWS network |
| RDS PostgreSQL 16 | `database` | pgvector is built in; password generated and stored by RDS; `rds.force_ssl` |
| API on Fargate + ALB | `ecs_service` | 1 vCPU / 4 GB (PyTorch + reranker + spaCy); circuit-breaker rollback; CPU autoscaling 1→2 |
| CloudFront + site bucket | `frontend` | Two CloudFront Functions: SPA deep links, and `/api` prefix strip |
| Cognito | `auth` | Admin-created users only; `contract-editors` group; code + PKCE |
| Documents bucket | `storage` | Versioned, private, TLS-only |
| App secret | `secrets` | Terraform creates it; the **value** is written by `put-secrets.ps1`, so keys never enter state |
| IAM | `iam` | Execution role (pull, logs, 2 secrets); task role (docs bucket prefix, Bedrock models only) |
| State bucket, GitHub roles, budget | `bootstrap` | Long-lived and free while idle; survives destroy |

### What changes in the app on AWS

The same image as local development; behaviour is switched by environment variables
(`envs/full/main.tf`):

| Setting | Local | AWS |
|---|---|---|
| `AUTH_MODE` | `off` | `cognito` |
| `FILE_STORE` | `db` | `s3` |
| `EMBEDDINGS_PROVIDER` / `EMBEDDING_DIM` | `openai` / 1536 | `bedrock` (Titan v2) / 1024 |
| `BEDROCK_FALLBACK` | `false` | `true` |
| `PROMPT_CACHE_TTL` | `5m` | `1h` |
| Database | `DATABASE_URL` | `DB_HOST` + username/password from the RDS secret |

## Why the "full" profile for this workload

- **Legal documents and personal data.** Contracts and the PII token vault belong in a private
  network with encrypted storage, a managed database and least-privilege roles - not in a
  scale-to-zero function that reaches a public database.
- **A heavy, warm process.** The API loads PyTorch, a cross-encoder and spaCy (~2.5 GB) at start.
  Cold starts would cost tens of seconds per request; a long-running Fargate task pays it once.
- **Streaming chat.** Answers stream for up to a minute (SSE). ALB + CloudFront support long-lived
  responses; most function runtimes would buffer or time out.
- **pgvector + relational data together.** Versioned clauses, chat history, matter memory and
  evaluation runs live in one PostgreSQL database with transactions - RDS is the natural home.
- **Cost is controlled by lifetime, not by architecture.** Running the full stack only for a demo
  (deploy → demo → destroy) keeps the bill to a few dollars per session.

## Cost

Estimated list prices in us-east-1 while the stack is up (excludes Claude/Bedrock usage):

| Resource | USD / hour |
|---|---|
| NAT gateway (+ USD 0.045 per GB processed) | 0.045 |
| Fargate task, 1 vCPU / 4 GB | 0.058 |
| Application Load Balancer | 0.023 |
| Bedrock interface endpoint (2 AZs) | 0.020 |
| RDS db.t4g.micro + 20 GB gp3 | 0.019 |
| Public IPv4 addresses (NAT + ALB) | 0.015 |
| Secrets Manager, CloudFront, S3, CloudWatch, Cognito | < 0.005 |
| **Total** | **≈ 0.18 (≈ USD 4.30 per day)** |

Usage on top: seeding embeds the 48-document library with Titan (a few cents); each answered
question is a few Claude calls (see the token report in `docs/eval-results.md`).
The bootstrap stack costs nothing while idle. A monthly AWS Budget alert (default USD 30) is the
safety net - set `TF_VAR_budget_email` when bootstrapping.

## Runbook

All commands from the repository root, in PowerShell (`make <target>` runs the same scripts).
Set the AWS profile first: `$env:AWS_PROFILE = "<your profile>"`.

### One time

```powershell
$env:TF_VAR_budget_email = "<you@example.com>"   # optional: budget alerts
./scripts/aws/bootstrap.ps1                       # state bucket, GitHub OIDC roles, budget
```

For CI deploys, `./scripts/aws/github-secrets.ps1` copies the bootstrap outputs and the API keys
into GitHub repository secrets (`AWS_PLAN_ROLE_ARN`, `AWS_DEPLOY_ROLE_ARN`, `TF_STATE_BUCKET`,
`ANTHROPIC_API_KEY`, `LANGSMITH_API_KEY`) with `gh secret set`, without printing them. GitHub
Free has no environments for private repos, so the deploy role trusts workflow runs on `main`.

### Deploy → demo → destroy

```powershell
./scripts/aws/plan.ps1                          # what will be created (no changes)
./scripts/aws/deploy.ps1                        # ~20 min: image, infra, web app, sample library
./scripts/aws/add-user.ps1 -Email <you> -Editor # Cognito emails a temporary password
./scripts/aws/smoke.ps1                         # end-to-end check as a temporary editor
# ... demo at the printed https://dxxxx.cloudfront.net ...
./scripts/aws/destroy.ps1                       # removes everything, then checks for leftovers
```

`deploy.ps1` steps: ECR repository → build and push the API image (Docker Desktop, or Docker in
WSL) → create the app secret and write its value from `.env` → apply the stack → build the web
app and upload it → wait for the service to be healthy → run the migration task
(`scripts/migrate.py --seed`: pgvector, tables, sample library).

`destroy.ps1` ends with `leftovers.ps1`, which checks the tag index **and** queries the
expensive-if-forgotten resources directly (NAT, Elastic IP, RDS, ALB, ECS, CloudFront).

### From GitHub

- Every pull request runs `terraform plan` with the read-only role (once the secrets exist).
- **Actions → AWS → Run workflow** (branch `main`) → choose deploy / destroy and type it again to
  confirm; the job runs the same scripts, and deploy finishes with the smoke test.

## Security notes

| Control | How |
|---|---|
| No AWS keys in GitHub | OIDC roles; plan role read-only; deploy role trusted only for runs on `main` (PRs can't assume it) |
| No secrets in Terraform state | App secret value written out-of-band; DB password managed by RDS |
| API only reachable through CloudFront | ALB security group = CloudFront prefix list; listener requires the `X-Origin-Verify` header |
| Private data plane | Tasks and RDS in private subnets; S3 buckets private, TLS-only, encrypted |
| Who may do what | Cognito sign-in; editors-only library changes; matter membership for chats and memory |
| Personal data | PII redaction before every Claude call; embeddings stay in AWS (Titan via VPC endpoint) |

### Deliberate demo trade-offs

`checkov` passes with every exception written next to the resource (`#checkov:skip=…:reason`).
The main ones, and what production would add:

| Demo choice | Production |
|---|---|
| CloudFront → ALB over HTTP (no custom domain) | Custom domain, ACM certificate on the ALB, HTTPS origin |
| No WAF | AWS WAF managed rule groups on CloudFront |
| Single-AZ RDS, no deletion protection, no final snapshot | Multi-AZ, deletion protection, snapshots |
| One NAT gateway | One per AZ |
| No access logs / VPC flow logs | Log bucket for ALB, CloudFront and S3 access logs; flow logs |
| AWS-managed keys | Customer-managed KMS keys with key policies |

### Known limits

- **Bedrock fallback covers single calls** (`/ask`, `/compare`, helpers), not streaming chat turns:
  a chat history carries thinking blocks bound to the account that produced them.
- **The first Claude call through Bedrock** may need a one-time Anthropic use-case form in the
  Bedrock console; Titan needs nothing.
- **Cost estimates in the token report assume 5-minute cache writes**; with `PROMPT_CACHE_TTL=1h`
  the real write price is 2x input instead of 1.25x.
