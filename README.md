# ContractReview — Contract Analysis & Legal Research Workbench

**Cited answers about a whole contract library in seconds, every claim fact-checked against the clause it quotes. Questions that take a lawyer hours of reading get answered with a link to the exact wording, and no personal name ever reaches the model provider.**

A contract-review workbench for an in-house legal team: Python with FastAPI, LangChain and Claude on the back end, React on the front end. It runs locally with Docker, or as a full AWS stack that a GitHub Actions pipeline deploys and destroys.

> **Stack:** Python 3.12 · FastAPI · LangChain LCEL · Anthropic Claude · PostgreSQL + pgvector · BM25 · cross-encoder reranking · Presidio · LangSmith · React + Vite + TypeScript · Docker · Terraform on AWS (ECS Fargate, RDS, CloudFront, Cognito, Bedrock)

## Contents

[Business case study](#business-case-study) · [Project metrics](#project-metrics) · [See it working](#see-it-working) · [Tech stack](#tech-stack) · [Run it locally](#run-it-locally) · [Deploy to AWS](#deploy-to-aws) · [API](#api) · [Tests](#tests) · [Cost](#cost) · [Architecture](#architecture) · [How it works](#how-it-works) · [Hardening backlog](#hardening-backlog) · [Repository layout](#repository-layout)

## Business case study

> Corvane Industries is fictional and every contract here is synthetic. Business figures are illustrative assumptions for a mid-sized legal team; the **measured** results are real.

**Situation.** Six lawyers manage about 400 contracts (MSAs, NDAs, employment agreements), many changed by amendments. A **lookup** ("What's our liability cap with Northwind?") takes 30–60 minutes; a **comparison** against the firm's playbook takes half a day; **matter context** is rebuilt from scattered notes every time. Every answer must cite the exact clause, an amendment may change only the clauses it names, and personal data can't go to a model provider as it is.

**Task.** Answer questions about the whole library in plain language with a citation behind every statement; refuse rather than guess; keep full version history; compare parties against the playbook; remember each matter for its members only; keep personal data away from the model; and prove every retrieval stage with measurements.

**Action.**

- **Versioned clause store:** PDF, DOCX and Markdown are split at clause headings with stable IDs (`MSA-SKYLARK-001::v2::c0`), so an amendment supersedes only its clauses and the old wording stays queryable.
- **Hybrid search, kept only where measured:** vector + BM25, fused with RRF, then a cross-encoder rerank.
- **Cited, fact-checked answers:** every `[doc N]` maps to a clause; Chain-of-Verification (CoVe) checks each claim and rewrites the answer if one isn't supported. A click on a citation opens the original PDF with the clause highlighted, and every earlier wording of that clause.
- **Comparisons:** one sub-question per party, answered as one cited table assessed against the playbook.
- **Matter memory:** with Claude's Memory Tool the model keeps notes per matter, across sessions, visible only to members.
- **Personal data stays home:** Presidio swaps names, emails and phones for tokens before every model call and restores them, even mid-stream.
- **Measured, deployable, disposable:** a 30-question golden set scores retrieval and answers with token-level cost; Terraform builds a 71-resource AWS stack that the pipeline deploys, smoke-tests and destroys.

**Result: measured.**

| Measure | Result |
|---|---|
| Answer quality (golden set, live, every task on Claude Opus 5.5) | **97% accuracy** (29/30), **99% faithfulness** |
| Retrieval | right clause **#1 for 85%** and **in the top 5 for 100%** of questions (vector alone: 65% and 87%) |
| Fact-checking in a live 10-turn matter chat (Opus 5.5) | CoVe flagged **2 of 77 claims**, both genuine errors |
| Long chats | a live 4-turn chat re-read the whole history from the prompt cache (13,071 → 15,607 tokens at 1/20 of the input price), writing only each turn's new part |
| Cost | **~$0.05 per question**; a full eval run (271 calls) ~$3 |
| Privacy | exactly the **23 real people** in the library are tokenised, with no contract words mistaken for names |
| Delivery | **~16 min** pipeline deploy, browser smoke test, destroy with nothing billable left; **230 automated tests** |

**Projected impact (targets for a pilot):** lookups from 30–60 minutes to **under a minute**; playbook comparisons from half a day to **minutes** for a cited first draft; lawyer time on routine requests **cut by half or more**; **no** personal data sent to the model.

**Lessons learned.**

- **Measure every retrieval stage:** BM25 alone made results slightly *worse*; it paid off only once the reranker re-sorted its hits. Fusion weights and rerank depth changed because of the benchmark.
- **Give the fact-checker a lawyer's context:** it first flagged 8 claims with only 1 real error, because it didn't know Corvane is "the Customer". Fixed, it flagged 2 of 77, both genuine.
- **Test PII redaction on real wording:** spaCy tagged "Deliverables" and "Financial Controller" as people; name-shaped filtering and a known-signatory list fixed it.
- **Make observability fail loudly:** tracing first recorded nothing and LangChain's spans leaked names. The app now refuses to start with a bad tracing key, and every span is scrubbed.
- **Before production:** rate limiting, alarms, a narrower deploy role and evals in CI (see the [Hardening backlog](#hardening-backlog)), then a pilot to measure the targets.

## Project metrics

<!-- project-metrics:start -->
<!-- Generated from docs/metrics.json by the jassalcorp plugin (assess-metrics). Edit the JSON, then re-run. -->

| Metric | Value | Why |
|---|---|---|
| **Difficulty** | Advanced (4/5) | Model-quality and data-safety constraints shape the architecture: a versioned clause store where an amendment changes only its clause, retrieval stages kept only where a benchmark proved them, Chain-of-Verification before answers ship, and PII tokenised before any model call (including streamed output and embeddings). |
| **Depth** | Moderate (3/5) | Refusal guards, deterministic and idempotent chunk IDs, PII edge cases, auth and matter membership on every request, Claude timeouts and retries with a Bedrock fallback, and an eval token cap, each with tests. Short of Deep: streaming chat turns have no fallback or partial-failure handling, and nothing tests prompt injection. |
| **Maturity** | Hardened demo (3/5) | CI on every push, LangSmith tracing with cost per call, timeouts and retries on every Claude client, and PII, refusal and CoVe guardrails meet Hardened demo, on top of a reproducible, pinned setup and a scored eval. Pre-production is blocked by a single environment, no load test with the real model, no evals in CI and no prompt-injection tests. |
| **Scope** | 9 agents · 1 tool · 19 endpoints · ~6.6k lines Python + ~1.2k front end · ~1.5k lines Terraform (71 resources) | A RAG application with a web UI, deployed as a full AWS stack through the pipeline. Also ~2.7k lines of tests. Endpoints: 17 API routes + /me + /health. Resources from terraform plan of envs/full (bootstrap adds 11). |
| **Cost & build time** | ~$0.05 per question · ~16 min to stand up | Claude inference is the cost per question; the full eval run is USD 2.93. Running on AWS adds about USD 0.18 an hour (NAT, Fargate, ALB, Bedrock endpoint, RDS), estimated from list prices and not yet measured. Locally, docker compose build plus seeding is estimated at ~15 min (not timed). |
| **Data sensitivity** | Synthetic contracts; PII redacted | Real use would hold confidential contracts and signatory names; names are tokenised before any model call and embeddings stay in AWS on the deployed stack. |

Type: LLM / agent app · Scored with [`docs/project-metrics.md`](docs/project-metrics.md) on 2026-11-28 at `0100579`.
<!-- project-metrics:end -->

<!-- project-maturity:start -->
<!-- Generated from docs/maturity.json by the jassalcorp plugin (assess-maturity). Edit the JSON, then re-run. -->
**Maturity: Hardened demo (3/5)**, the weighted average over 7 areas (2.9) rounded to the nearest level, focused on LLM / agents. A cited-RAG contract workbench that installs from a clean clone with pinned dependencies, passes its offline tests, sets timeouts on every model call and has been load-tested and deployed, smoke-tested and destroyed on AWS, held back by no evals in CI, no prompt-injection tests, an admin-level deploy role and a personal email in commit identities.

| Area | Weight | Level | Held back by |
|---|---|---|---|
| **LLM / agents** (focus) | 30% | ●●●○○ 3/5 | Evals run in CI as a regression gate, Prompt-injection tests |
| **Infrastructure** | 10% | ●●○○○ 2/5 | Alarms on the failure signals, Retries and a DLQ on async paths |
| **App / API** | 10% | ●●○○○ 2/5 | Auth and rate limiting, Error tracking |
| **Data** | 10% | ●○○○○ 1/5 | Schema documented |
| **Works** | 20% | ●●●●● 5/5 | all gates met |
| **Quality** | 10% | ●●●●○ 4/5 | Test coverage measured with a threshold in CI, Versioned releases (tags and a changelog) |
| **Security** | 10% | ●○○○○ 1/5 | prepublish-scan clean: no secrets, account IDs or local paths in files or history |

Fixes that raise the overall score most, biggest first:

| Fix | Area |
|---|---|
| Evals run in CI as a regression gate, Prompt-injection tests | LLM / agents → 4/5 |
| prepublish-scan clean: no secrets, account IDs or local paths in files or history | Security → 2/5 |
| Schema documented | Data → 2/5 |

Not applicable: ML model. Scored with [docs/project-maturity.md](docs/project-maturity.md) on 2026-11-28 at `0100579`; every assessment is kept as a `maturity/*` git tag.
<!-- project-maturity:end -->

## See it working

From the full stack deployed to AWS by the pipeline, then destroyed. The signed-in email is replaced with a placeholder.

| | |
|---|---|
| <img src="docs/screenshots/01-sign-in.png" alt="Cognito hosted sign-in page asking for email and password" width="420"><br>**1. Sign in:** Cognito's hosted page; only invited users get in. | <img src="docs/screenshots/02-library.png" alt="Contract library listing 40 contracts with counterparty, type, effective date, version and clause count" width="420"><br>**2. Library:** 40 seeded contracts; editors upload, amend or delete. |
| <img src="docs/screenshots/03-chat.png" alt="Chat page for the northwind-renewal matter, showing the session, matter memory and members panel" width="420"><br>**3. Chat per matter:** sessions, memory notes and members; only members can open it. | <img src="docs/screenshots/04-compare.png" alt="Compare page: limitation of liability for Blue Harbor Logistics and Copperline Hardware, as a cited table with a playbook assessment and the clauses side by side" width="420"><br>**4. Compare:** one sub-question per party; every cell cited and fact-checked, assessed against the playbook, clauses side by side. |

## Tech stack

| Layer | Technology |
|---|---|
| Models | Claude: Sonnet 5.5 answers, Haiku 5.5 helpers, Opus 5.5 checks; Claude on Bedrock as the fallback |
| RAG | LangChain LCEL, `anthropic` SDK (citations, CoVe, Memory Tool, prompt caching) |
| Retrieval | PostgreSQL 16 + pgvector, BM25, RRF, cross-encoder `ms-marco-MiniLM-L-6-v2` |
| Embeddings | OpenAI `text-embedding-3-small` locally, Bedrock Titan v2 on AWS, a hashing embedder offline |
| Privacy · Observability | Microsoft Presidio + spaCy · LangSmith (tokens and USD per call) |
| API · Front end | FastAPI with Server-Sent Events · React 18, TypeScript, Vite, react-pdf, Recharts |
| Infrastructure · CI/CD | Terraform: CloudFront, Cognito, ALB, ECS Fargate, RDS, S3, Secrets Manager, Bedrock (71 resources) · GitHub Actions with OIDC |
| Tooling | pytest, pgserver, Vitest, Playwright, Locust, ruff, Docker Compose, uv (lockfile) |

## Run it locally

**Needs:** Python 3.12 (`requires-python >=3.12,<3.13`), Node.js 22+, ~3 GB disk (CPU PyTorch, reranker, spaCy). Anthropic and OpenAI keys for real answers; without them an offline mode uses a scripted model and a hashing embedder. LangSmith is optional. No key is needed for the tests.

**Option A: Docker Compose** (Docker Desktop or Docker in WSL; keep a WSL terminal open, or WSL stops Docker):

```powershell
Copy-Item .env.example .env   # then fill in ANTHROPIC_API_KEY and OPENAI_API_KEY
```

```powershell
docker compose up -d --build
```

```powershell
.\.venv\Scripts\python backend\scripts\seed.py
```

Open http://localhost:8080: nginx serves the React build and forwards `/api` to the API. The API image (~2.9 GB, mostly CPU PyTorch) bakes in the reranker model; an ONNX reranker would make it much smaller (planned).

**Option B: no Docker.** `pgserver` runs PostgreSQL + pgvector from pip; `-c backend/requirements.lock` installs the exact versions CI and the image use:

```powershell
py -3.12 -m venv .venv
```

```powershell
.\.venv\Scripts\python -m pip install -c backend/requirements.lock torch --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple
```

```powershell
.\.venv\Scripts\python -m pip install -c backend/requirements.lock -e "backend[dev,rerank]"
```

```powershell
.\.venv\Scripts\python -c "import pgserver; print(pgserver.get_server('.pgdata', cleanup_mode=None).get_uri())"
```

Put the printed URI in `.env` as `DATABASE_URL`, then start the API and the web app (Vite forwards `/api` to port 8000; `API_TARGET` changes that):

```powershell
cd backend; ..\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

```powershell
cd frontend; npm install; npm run dev
```

No keys? Set `LLM_PROVIDER=fake`, `EMBEDDINGS_PROVIDER=hashing`, `RERANKER=none`: answers are canned, but ingestion, versioning, retrieval and citations are real. Or run a throwaway server with the library loaded and use `npm run dev` with `API_TARGET=http://localhost:8765`:

```powershell
.\.venv\Scripts\python backend\scripts\e2e_server.py --port 8765 --seed
```

**Try it:** with real keys, `demo_matter.py` runs a scripted 10-turn matter chat plus a recall question in a new session, and exits non-zero if any answer is uncited.

```powershell
.\.venv\Scripts\python backend\scripts\demo_matter.py
```

## Deploy to AWS

The pipeline is the normal way to deploy. Only a one-time bootstrap runs from a PC (the pipeline can't sign in before its roles exist). It needs an AWS profile, Terraform 1.11+ and the GitHub CLI. Runbook, costs and security notes: [`docs/infra.md`](docs/infra.md).

**1. Once, from a PC:** create the state bucket and GitHub plan/deploy roles, then copy role ARNs and API keys into GitHub secrets without printing them. `ADMIN_EMAIL` (optional) is invited as a contract editor on every deploy.

```powershell
$env:AWS_PROFILE = "<your profile>"
```

```powershell
./scripts/aws/bootstrap.ps1
```

```powershell
./scripts/aws/github-secrets.ps1
```

```powershell
gh secret set ADMIN_EMAIL
```

**2. Then GitHub → Actions → AWS → Run workflow** on `main`, retyping the action in `confirm`:

| Action | What it does |
|---|---|
| `deploy` | build and push the image, apply Terraform (71 resources), upload the web app, wait until healthy, load the library, invite `ADMIN_EMAIL`, smoke-test. ~16 min |
| `smoke` | API checks through CloudFront plus browser tests |
| `add-user` | invite an email, optionally as a contract editor |
| `destroy` | `terraform destroy`, then prove nothing billable is left. ~7 min |

Every pull request gets a `terraform plan` comment; the app URL is the CloudFront domain printed by `deploy`.

## API

Interactive docs at http://localhost:8000/docs. On AWS every call except `/health` needs a Cognito ID token (`Authorization: Bearer …`).

| Endpoint | Purpose |
|---|---|
| `POST /documents` | upload a contract (v1) or amendment (v2+); optional form fields override the parsed header |
| `GET /documents` · `/documents/{id}` · `DELETE /documents/{id}` | list · versions and chunks · delete |
| `GET /documents/{id}/clauses` · `GET /documents/{id}/file?version=n` | clauses with every version's wording · the original file |
| `POST /ask` · `POST /compare` | cited, verified answer (comparisons decomposed) · always a comparison table |
| `POST /chat` | one turn as Server-Sent Events: `session`, `context`, `token`…, `memory`, `verified`, `done`; `matter_id` starts, `session_id` continues |
| `POST /sessions` · `GET /sessions/{id}` | create a session · its turns and memory files |
| `GET /matters` · `GET /matters/{matter_id}/members` | your matters · a matter's members |
| `POST /matters/{matter_id}/members` · `DELETE /matters/{matter_id}/members/{email}` | add or remove a member (owner only) |
| `GET /matters/{matter_id}/memory` | what the model remembers about a matter |
| `POST /eval/run` · `GET /eval/runs` · `GET /eval/runs/{id}` · `GET /eval/golden` | start an evaluation (editors only) · past runs · the golden questions |
| `GET /me` · `GET /health` | the signed-in user and editor flag · database, providers, retrieval, reranker, PII, tracing |

`/ask`, `/compare` and `/chat` accept overrides: `mode` (`vector`/`hybrid`), `rerank`, `multi_query`, `parent`, `verify`, `k`, and filters `contract_id`, `vendor`, `doc_type`. Locally (`AUTH_MODE=off`):

```powershell
curl.exe -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{\"question\": \"Which contract has escrow deposit reference 8197?\"}'
```

```powershell
curl.exe -X POST http://localhost:8000/compare -H "Content-Type: application/json" -d '{\"question\": \"Compare the indemnity caps of Northwind and Skylark\"}'
```

```powershell
curl.exe -N -X POST http://localhost:8000/chat -H "Content-Type: application/json" -d '{\"matter_id\": \"northwind-renewal\", \"question\": \"Remember that the client risk appetite is low.\"}'
```

## Tests

```powershell
cd backend; ..\.venv\Scripts\python -m pytest -m "not live"
```

```powershell
cd frontend; npm test; npx playwright test
```

| Suite | What it proves | Needs |
|---|---|---|
| unit (146) | chunk IDs, splits, amendments, citations · Claude client timeouts, retries and Bedrock fallback · RRF, BM25, clause merging · decomposition (incl. "which … or …"), multi-query, follow-up rewrite · 12 skill-router fixtures · CoVe · PII recognizers, token determinism, no false positives on contract words, streaming restore, redacting wrapper · tracing fails loudly and scrubs payloads · metrics with nDCG cross-checked against scikit-learn | nothing |
| `db` (60) | versioned CRUD · hybrid retrieval, filters (vendor spelling-insensitive), rerank, parents, BM25 rebuild · Memory Tool · `/chat`, `/compare` · **no signatory name reaches the LLM or the stored history** · original files and clause history · eval runs through the API, one at a time; skill A/B and optimisation round | pgserver or `TEST_DATABASE_URL` |
| `live` (13), `pytest -m live` | Phase 1 smoke · identifiers · follow-ups · prompt cache · memory across sessions · `/compare` · eval gate: **hybrid + rerank beats vector-only on recall@5**, identifiers ranked first, decomposition completes comparisons | OpenAI + Anthropic keys |
| Vitest (8) | citation markers become clickable chips (single, grouped, invalid, memory), Markdown tables keep their chips, SSE parsing across chunk boundaries | nothing |
| Playwright (1) | upload a PDF → ask in chat → click the citation → the original PDF opens with the clause highlighted | runs its own offline backend |
| Playwright deployed (2) | against the AWS stack: a visitor without a session is sent to Cognito sign-in; a signed-in editor uses the library, viewer and upload end to end | a deployed stack (`smoke.ps1 -Ui`) |

CI runs gitleaks, ruff, the backend tests against pgvector, type-check, Vitest, build, Playwright, terraform validate, tflint, checkov, and checks `requirements.lock` matches `pyproject.toml`. Tests never touch `DATABASE_URL`.

**Load test.** Locust drives `/ask`, `/compare`, library reads and streamed chat at 1, 5, 10 and 20 users against an offline server with the **real** retrieval, reranker, PII redaction and Postgres but a scripted model: the app's own cost per request, no keys, no spend:

```powershell
.\.venv\Scripts\python -m pip install -c backend/requirements.lock -e "backend[load]"
```

```powershell
.\.venv\Scripts\python backend\scripts\load_test.py
```

| Users | Requests/s | Failed | `/ask` p95 without the model | Library reads p95 |
|---|---|---|---|---|
| 1 · 5 · 10 · 20 | 0.4 · 1.6 · 2.5 · 2.2 | 0 | 1.1 s · 3.3 s · 5.6 s · 16 s | 81 · 330 · 370 · 920 ms |

One API process saturates at about 2.5 questions/s, CPU-bound (reranker and PII detection). Full tables: [`docs/load-results.md`](docs/load-results.md); targets and fixes: [`docs/slo.md`](docs/slo.md). `--host <api>` with `LOAD_TOKEN` runs it against a deployed stack with real Claude calls.

## Cost

| What | Cost |
|---|---|
| One question | **~USD 0.05** (Claude; measured on the all-Opus eval, the current model split should be cheaper) |
| Full evaluation run | **~USD 3**: 271 calls, 1.28M tokens, mostly cache reads; capped by `EVAL_MAX_TOKENS` (2M) |
| AWS stack while deployed | **~USD 0.18/hour** (~4.30/day; NAT, Fargate, ALB, Bedrock endpoint, RDS; [breakdown](docs/infra.md#cost)) |
| After `destroy` · tests and CI | **USD 0** (only the free bootstrap remains) · **free** (no paid model calls) |

To spend less: prompt caching already bills the ~6K-token playbook at 1/20 on repeats; move tasks to cheaper models with `ANTHROPIC_TASK_MODELS`; turn off `VERIFY_ANSWERS` or `MULTI_QUERY` for drafts; destroy the stack after demos.

## Architecture

<p align="center"><img src="docs/architecture.png" alt="A lawyer signs in with Cognito and opens the React app through CloudFront, which serves it from S3 and forwards /api calls to an ALB in front of a FastAPI service on ECS Fargate. The service searches clauses in RDS PostgreSQL with pgvector, keeps contract files in S3, embeds with Bedrock Titan, answers with Claude (Bedrock as fallback) and sends traces to LangSmith; GitHub Actions pushes the image to ECR." width="900"></p>

The deployed stack ([light](docs/architecture.html) and [dark](docs/architecture-dark.html) interactive versions; spec [`docs/architecture.json`](docs/architecture.json)).

**One chat turn** ([`chat.py`](backend/app/agents/chat.py)). Solid arrows are requests, dashed arrows replies. Names are replaced by tokens before anything reaches Claude.

```mermaid
sequenceDiagram
    autonumber
    actor L as Lawyer
    participant API as ContractReview API
    participant DB as PostgreSQL + pgvector
    participant C as Claude

    L->>API: asks a question
    API->>DB: load chat history, RAG search with the question's embedding
    DB-->>API: history + clauses with the closest embeddings
    API->>C: RAG prompt: question + clauses (names hidden)
    C-->>API: answer, streamed
    API-->>L: answer appears word by word
    API->>C: fact-check each claim
    API->>DB: save the turn
    API-->>L: final answer with clickable citations
```

**Inside the API**, `/ask`, `/compare` and `/chat` share one pipeline:

```
   POST /documents (.md / .pdf / .docx)
        loaders → clause split → versioned IDs → embed (contextual header + chunk)
        → PostgreSQL + pgvector: contracts · contract_versions · chunks[is_current]
                                 document_files · chat_* · memory_files · pii_tokens · eval_runs
   POST /ask · /compare · /chat   (every LLM call: names → [PERSON_3F2A1C] tokens, restored after)
        ├─ follow-up? ── rewrite to a standalone question (trimmed history)       chat only
        ├─ comparison? ─ one sub-question per (party, topic)
        ├─ retrieve ──── vector + BM25 ─ weighted RRF ─ cross-encoder rerank ─ whole clause
        ├─ skill pack ── NDA | MSA | EMPLOYMENT | GENERAL (keywords, then LLM classifier)
        ├─ Claude ────── [rules + playbook] cached │ skill + excerpts + question
        │                chat: streams tokens, Memory Tool, server-side clearing + compaction
        └─ verify ────── CoVe: extract claims → check each against its excerpt → revise
   LangSmith (optional): one trace per request, release-tagged, PII-scrubbed
```

**Where do I change…?**

| I want to… | Edit |
|---|---|
| the negotiation playbook | [`data/playbook.md`](data/playbook.md) (`PLAYBOOK_PATH`) |
| review rules per contract type · answer wording and citations | [`agents/skills.py`](backend/app/agents/skills.py) · [`agents/prompts.py`](backend/app/agents/prompts.py) |
| a task's Claude model · call timeout and retries | `ANTHROPIC_TASK_MODELS` (e.g. `{"verify_claims": "claude-sonnet-5-5"}`) · `ANTHROPIC_TIMEOUT_SECONDS`, `ANTHROPIC_CONNECT_TIMEOUT_SECONDS`, `ANTHROPIC_MAX_RETRIES` |
| retrieval tuning | `VECTOR_WEIGHT`, `RETRIEVAL_K`, `RERANKER`, `MIN_RELEVANCE`; [`retrieval.py`](backend/app/services/retrieval.py) |
| file types · personal-data recognizers | [`loaders.py`](backend/app/services/loaders.py) · [`pii.py`](backend/app/services/pii.py) |
| an endpoint · a web screen | a router in [`backend/app/api/`](backend/app/api) included in [`main.py`](backend/app/main.py) · [`frontend/src/pages`](frontend/src/pages) routed in [`App.tsx`](frontend/src/App.tsx) |
| a Python dependency | [`pyproject.toml`](backend/pyproject.toml), then regenerate [`requirements.lock`](backend/requirements.lock) (command in `pyproject.toml`; CI fails if they disagree) |
| eval questions · model prices | [`data/build_golden_set.py`](data/build_golden_set.py) · [`core/usage.py`](backend/app/core/usage.py) |
| the AWS stack | [`envs/full/main.tf`](infra/terraform/envs/full/main.tf) and its [`modules`](infra/terraform/modules) |

Every setting and its default: [`.env.example`](.env.example) and [`config.py`](backend/app/core/config.py).

## How it works

Each technique, with the measurement behind it, is explained in **[`docs/concepts.md`](docs/concepts.md)** (concept → why it matters → code).

| Area | Techniques |
|---|---|
| Ingestion | [one loader shape for PDF, DOCX, Markdown](docs/concepts.md#1-one-loader-output-for-every-file-type) · [clause-aware chunking](docs/concepts.md#2-clause-aware-chunking) · [versioned chunk IDs and amendments](docs/concepts.md#3-deterministic-versioned-chunk-ids--amendments) · [contextual chunk headers](docs/concepts.md#4-contextual-chunk-headers) |
| Retrieval | [swappable embeddings, offline mode](docs/concepts.md#7-swappable-embeddings-and-an-offline-mode) · [hybrid vector + BM25 with RRF](docs/concepts.md#8-hybrid-retrieval-vector--bm25-fused-with-reciprocal-rank-fusion) · [cross-encoder reranking](docs/concepts.md#9-cross-encoder-reranking) · [measured: why each stage exists](docs/concepts.md#10-measured-why-each-retrieval-stage-exists) · [parent-clause expansion](docs/concepts.md#11-parent-clause-expansion) · [multi-query, decomposition, follow-up rewrite](docs/concepts.md#12-query-intelligence-multi-query-decomposition-follow-up-rewriting) |
| Answers | [LCEL chain with citations and refusal guards](docs/concepts.md#5-lcel-rag-chain-with-citations-and-refusal-guards) · [Claude SDK and a model per task](docs/concepts.md#6-claude-through-the-anthropic-sdk) · [Chain-of-Verification](docs/concepts.md#13-chain-of-verification-cove) · [prompt caching](docs/concepts.md#14-prompt-caching) · [skill packs](docs/concepts.md#17-skill-packs) |
| Conversations | [matter memory with the Memory Tool](docs/concepts.md#15-matter-memory-with-claudes-memory-tool) · [context management for long chats](docs/concepts.md#16-context-management-for-long-conversations) |
| Safety and observability | [PII redaction before every LLM call](docs/concepts.md#18-pii-redaction-before-every-llm-call) · [LangSmith tracing that fails loudly](docs/concepts.md#19-langsmith-tracing-that-fails-loudly) · [token cost per trace](docs/concepts.md#26-token-cost-per-trace-in-langsmith) · [sign-in, editors and matter membership](docs/concepts.md#24-sign-in-contract-editors-and-matter-membership) |
| Evaluation | [golden set and hand-written metrics](docs/concepts.md#21-rag-evaluation-a-golden-set-and-hand-written-metrics) · [skill A/B and prompt optimisation](docs/concepts.md#22-skill-ab-and-meta-prompt-optimisation) |
| App and AWS | [clickable citations and clause history](docs/concepts.md#20-citations-you-can-click-original-files-and-clause-history) · [the web app](docs/concepts.md#23-the-web-app) · [one image, AWS-native providers](docs/concepts.md#25-the-same-image-aws-native-providers) · [deploy → demo → destroy](docs/concepts.md#27-infrastructure-as-code-deploy--demo--destroy) |

## Hardening backlog

| Gap | Why it matters |
|---|---|
| Streaming chat has no fallback | an Anthropic outage fails every chat turn; the Bedrock fallback covers single calls only |
| No evals in CI | a prompt or retrieval change can lower accuracy without any check failing |
| No prompt-injection tests | instructions planted in an uploaded contract are not tested against |
| One API process saturates at ~2.5 questions/s | the app's own work per question rises from 1.1 s to 16 s p95 between 1 and 20 users, before model time; a 1-vCPU task saturates sooner ([`docs/slo.md`](docs/slo.md)) |
| No load test with the real model | end-to-end latency under load, including Claude, isn't measured on the deployed stack |
| Eval cost measured on the all-Opus run | the per-question cost with the current Sonnet/Haiku/Opus split is unknown |

## Repository layout

```
backend/app/agents/     rag_chain · chat · query (multi-query, decomposition, rewrite) · verification · skills · prompts
backend/app/services/   loaders · chunking · store · retrieval (BM25, RRF, rerank, parents) · conversations · memory · pii
backend/app/core/       config · llm (Anthropic SDK, FakeLLM, RedactingLLM) · embeddings · text · tracing
backend/app/api/        documents · ask (/ask, /compare) · chat (/chat, /sessions, memory) · eval
backend/app/eval/       metrics · runner (retrieval, answers, skill A/B) · report · store
backend/scripts/        seed · demo_matter · retrieval_benchmark · run_eval · e2e_server · load_test
backend/loadtest/       locustfile (request mix for the load test)
backend/tests/          unit · db · live · eval
frontend/src/           pages (Library, Viewer, Chat, Compare, Eval) · components (CitedAnswer, PdfView) · api
frontend/e2e/           Playwright smoke test
data/                   generators + 40 synthetic contracts (.md/.docx/.pdf), 8 amendments, playbook, eval/golden.json
docs/                   concepts.md · architecture diagram (.json/.png/.svg/.html) · metrics.json · maturity.json
                        eval-results.md (+ .json) · load-results.md (+ .json) · slo.md · infra.md · screenshots/
```

**Synthetic data:** `python data/generate_contracts.py` regenerates, byte for byte, 40 contracts (NDA / MSA / SOW for 10 fictional vendors plus 10 employment agreements) as `.md`, `.docx` and `.pdf`, 8 clause-level amendments and a ~6K-token playbook. Three MSAs carry an escrow deposit reference (the identifier benchmark) and every contract has signature lines (the PII tests). `python data/build_golden_set.py` derives the 30-question eval set from the same data. All companies and people are fictional.
