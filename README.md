# ContractReview — Contract Analysis & Legal Research Workbench

**Cited answers about a whole contract library in seconds, every claim fact-checked against the clause it quotes. Questions that take a lawyer hours of reading get answered with a link to the exact wording, and no personal name ever reaches the model provider.**

A contract-review workbench for an in-house legal team. It runs locally with Docker, or as a full AWS stack deployed and destroyed by a GitHub Actions pipeline: Python with FastAPI, LangChain and Claude on the back end, and a React app on the front end.

## Contents

- [Business case study](#business-case-study)
- [Overview](#overview)
- [Key features](#key-features)
- [Status](#status)
- [See it working](#see-it-working)
- [Tech stack](#tech-stack)
- [Prerequisites](#prerequisites)
- [Run it locally](#run-it-locally)
- [Deploy to AWS](#deploy-to-aws)
- [API](#api)
- [Tests](#tests)
- [Cost](#cost)
- [Architecture](#architecture)
- [Concepts, explained](#concepts-explained)
- [Hardening backlog](#hardening-backlog)
- [Synthetic data](#synthetic-data)
- [Repository layout](#repository-layout)

## Business case study

> Corvane Industries is a fictional company, and every contract in this repo is synthetic. The operating figures below are illustrative assumptions for a mid-sized company's legal team, not real data. The figures under **What the workbench delivers today** are measured.

### Situation

Corvane's legal team of **six lawyers** manages about **400 contracts**: master services agreements, NDAs and employment agreements, many changed by later amendments. Most of their week goes to three kinds of request:

| Type | Example | Today |
|---|---|---|
| **Lookups** | "What's our liability cap with Northwind?" | Find the right contract, then the latest amendment, then the clause. **30–60 minutes.** |
| **Comparisons** | "How do Blue Harbor's and Copperline's liability caps compare with our playbook?" | Read both contracts side by side and check the firm's playbook by hand. **Half a day.** |
| **Matter questions** | "Remind me what we agreed about the Northwind renewal." | Notes are scattered across email and documents, so context is rebuilt every time. |

Every answer has to **cite the exact clause**. When an amendment changes a clause, only that clause may change, and the old wording must stay on record. Contracts name employees and signatories, so personal data can't be sent to a third-party model provider as it is.

### Task

Build a working workbench that:

1. **Answers questions about the whole library in plain language**, citing the clause behind every statement.
2. **Never trusts an uncited or unsupported claim**: it checks each claim against its source, and says when the contracts don't answer the question.
3. **Keeps a full version history**, so an amendment replaces only the clauses it names.
4. **Compares parties against the firm's playbook** in one table.
5. **Remembers each legal matter** across sessions, visible only to the matter's members.
6. **Keeps personal data away from the model provider**, and proves every retrieval stage is worth its cost with measurements.

### Action

- **A versioned clause store.** Contracts in PDF, DOCX or Markdown are split at clause headings. Each chunk gets a stable, versioned ID (`MSA-SKYLARK-001::v2::c0`), so an amendment supersedes only the clauses it names and the earlier wording stays queryable.
- **Hybrid search, kept only where measured.** Vector and keyword (BM25) search are fused, then a cross-encoder reranks the shortlist. A benchmark showed vector search alone misses identifiers such as escrow reference `3165`; with reranking, all 9 identifier queries rank the right contract first.
- **Cited, fact-checked answers.** Claude answers from numbered excerpts. Every `[doc N]` maps back to a clause, and a Chain-of-Verification step checks each claim against its excerpt and rewrites the answer if a claim isn't supported.
- **Comparisons and the playbook.** A comparison question is split into one sub-question per party, each searched separately, and answered as one cited table assessed against the firm's playbook.
- **Matter memory.** With Claude's Memory Tool, the model decides what to remember about a matter. The notes carry over to new sessions, and only the matter's members can open them.
- **Personal data stays home.** Microsoft Presidio replaces names, emails and phone numbers with tokens before any model call, and swaps them back in the answer, even mid-stream.
- **Measured, deployable and disposable.** A 30-question golden set scores retrieval and answer quality with token-level cost. Terraform builds a 71-resource AWS stack (CloudFront, Cognito, ECS Fargate, RDS with pgvector, Bedrock) that a GitHub Actions pipeline deploys, smoke-tests and destroys.

### Result

**What the workbench delivers today (measured)**

- **97% answer accuracy** (29 of 30 golden questions) and **99% faithfulness**: claims supported by the clauses they cite. Live run with every task on Claude Opus 5.5.
- **Fact-checking that holds up in a real conversation:** in a live 10-turn matter chat on Opus 5.5, Chain-of-Verification flagged **2 of 77 claims**, and both were genuine errors (a figure from an earlier turn's excerpt, and a sentence citing the wrong clause).
- **Long chats stay cheap:** on a live 4-turn chat, every turn read the whole earlier conversation back from the prompt cache (13,071 → 15,607 tokens, at a twentieth of the input price) and wrote only the new part (1,213–1,800 tokens) to it.
- **Retrieval:** the right clause ranked first for **85%** of questions, and in the top 5 for **100%**, up from 65% and 87% with vector search alone.
- **About $0.05 per question** in model costs. A full evaluation run of 271 Claude calls costs about $3.
- **Exactly the 23 real people** in the library are replaced by tokens before any model call, and no common contract words are mistaken for names.
- **Deployed in ~16 minutes** by the pipeline (after a one-time bootstrap of the state bucket and deploy roles); smoke-tested in a real browser, then destroyed with nothing billable left behind.
- **225 automated tests**, including upload → ask → click the citation → see the clause highlighted in the original PDF.

**Projected business impact (targets to confirm in a pilot)**

| Metric | Today | Target |
|---|---|---|
| Clause lookup | 30–60 minutes | **Under a minute**, with the citation one click away |
| Two-party comparison against the playbook | Half a day | **Minutes** for a cited first draft a lawyer reviews |
| Lawyer time on routine lookups and comparisons | most of the week | **Cut by half or more** |
| Personal data sent to the model provider | — | **None**: names are tokenised before every call |
| Model cost per question | — | **About $0.05** (measured) |

This frees lawyers for negotiation and judgement calls, with every answer still traceable to the wording that supports it.

### Lessons learned and next steps

- **Measure every retrieval stage.** Keyword search on its own made results slightly *worse*; it only paid off once the reranker could re-sort what it found. Fusion weights and reranking depth were both changed because of the benchmark.
- **Give the fact-checker the context a lawyer has.** The first version of the checker flagged 8 claims, but only 1 was a real error: it didn't know Corvane is "the Customer". After that fix it flagged 2 of 77 claims, both genuine.
- **Test PII redaction against real wording.** The off-the-shelf name detector tagged "Deliverables" and "Financial Controller" as people. Name-shaped filtering and a list of known signatories fixed it.
- **Make observability fail loudly.** Tracing silently recorded nothing at first, and LangChain's own spans leaked names. The app now refuses to start with a bad tracing key, and every span is scrubbed.
- **Before production:** set timeouts on model calls, pin Python dependencies, add rate limiting, alarms and a narrower deploy role (see the [Hardening backlog](#hardening-backlog)), then run a pilot to measure the targets above.

---

## Overview

> **Stack:** Python 3.12 · FastAPI · LangChain LCEL · Anthropic Claude · PostgreSQL + pgvector · BM25 · cross-encoder reranking · Presidio · LangSmith · React + Vite + TypeScript · Docker · Terraform on AWS (ECS Fargate, RDS, CloudFront, Cognito, Bedrock)

A legal team holds hundreds of contracts and amendments. Answering *"what's our indemnity cap with vendor X, and how does it compare to vendor Y?"* means hours of reading, and the answer has to **cite the exact clause**. When an amendment changes a clause, **only that clause** may change, and the old wording must stay on record.

ContractReview ingests contracts into a **versioned clause store**, finds the right clauses with **hybrid search and reranking**, answers with **`[doc N]` citations** that are **fact-checked before you see them**, and holds **multi-turn conversations per legal matter** that remember what you told it, even in a new session. Click any citation and the **original PDF opens with the clause highlighted**. No personal name ever reaches the model provider, and an **evaluation suite** measures what every retrieval stage is worth.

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

## Key features

- **Cited answers, checked before you see them.** Every statement carries a `[doc N]` citation, and a verification step checks each claim against the clause it cites, rewriting the answer if one isn't supported.
- **One click to the source.** Clicking a citation opens the original PDF with the clause highlighted, plus every earlier wording of that clause.
- **Amendments change only what they name.** Contracts are stored clause by clause with versioned IDs, so an amendment supersedes just its clauses and the old wording stays on record.
- **Comparisons against the playbook.** "How do Blue Harbor's and Copperline's liability caps compare?" becomes one cited table, assessed against the firm's negotiation playbook.
- **Memory per legal matter.** The model keeps notes on each matter across sessions, and only the matter's members can open them.
- **No personal names reach the model provider.** Names, emails and phone numbers are swapped for tokens before every call and restored in the answer.
- **Measured, not guessed.** A 30-question golden set scores retrieval and answers (97% accuracy) and meters every token, and each retrieval stage stays only because a benchmark proved it.
- **Deploy, demo, destroy.** A GitHub Actions pipeline builds the whole AWS stack in ~16 minutes, tests it in a real browser and tears it down to zero cost.

## Status

| Phase | Scope | State |
|---|---|---|
| 1. Foundation, ingestion & cited RAG | Loaders, clause-aware chunking, versioned pgvector store, LCEL `/ask` with citations + refusal guard | ✅ merged |
| 2. Advanced retrieval & context engineering | Hybrid BM25 + vector, cross-encoder rerank, parent clauses, multi-query, decomposition, CoVe, conversational RAG, prompt caching, Memory Tool, context management, skill packs | ✅ merged |
| **3. Web frontend, PII safety & RAG eval** | React app (library, PDF viewer with clause highlight, streaming chat, compare, eval dashboard), Presidio PII redaction with a token vault, LangSmith tracing with release tags, golden-set RAG evaluation, skill A/B | ✅ merged |
| **4. AWS full deployment** | Terraform: VPC, ECS Fargate, RDS pgvector, S3, CloudFront, Cognito, Bedrock; sign-in with contract editors and matter membership; GitHub OIDC deploy; one-command deploy → demo → destroy | ✅ merged; deployed, smoke-tested and destroyed through the pipeline |

## See it working

Captured from the full stack deployed to AWS (CloudFront, Cognito, ECS Fargate, RDS) by the GitHub Actions pipeline, then destroyed. The signed-in email is replaced with a placeholder.

| | |
|---|---|
| <img src="docs/screenshots/01-sign-in.png" alt="Cognito hosted sign-in page asking for email and password" width="420"><br>**1. Sign in:** Cognito's hosted page. Only invited users get in, and the first admin is invited by the deploy. | <img src="docs/screenshots/02-library.png" alt="Contract library listing 40 contracts with counterparty, type, effective date, version and clause count" width="420"><br>**2. Contract library:** the 40 seeded contracts with version and clause counts. Editors can upload a contract or an amendment, or delete one. |
| <img src="docs/screenshots/03-chat.png" alt="Chat page for the northwind-renewal matter, showing the session, matter memory and members panel" width="420"><br>**3. Chat per matter:** each legal matter keeps its sessions, its memory notes and its members. Only members can open it. | <img src="docs/screenshots/04-compare.png" alt="Compare page: limitation of liability for Blue Harbor Logistics and Copperline Hardware, as a cited table with a playbook assessment and the clauses side by side" width="420"><br>**4. Compare:** the question is split into one sub-question per party. Every cell is cited and fact-checked, the answer is assessed against the playbook, and the cited clauses are shown side by side. |

## Tech stack

| Layer | Technology | Role |
|---|---|---|
| Models | Anthropic Claude (Sonnet 5.5 answers, Haiku 5.5 helpers, Opus 5.5 checks), Claude on Bedrock as fallback | Answers, query rewriting, claim checks, evaluation judges |
| RAG | LangChain LCEL, `anthropic` SDK | Chains, citations, Chain-of-Verification, Memory Tool, prompt caching |
| Retrieval | PostgreSQL 16 + pgvector, BM25, cross-encoder `ms-marco-MiniLM-L-6-v2` | Vector + keyword search, fused with RRF, then reranked |
| Embeddings | OpenAI `text-embedding-3-small` locally, Bedrock Titan v2 on AWS, a hashing embedder offline | Clause search |
| Privacy | Microsoft Presidio + spaCy | Personal data replaced by tokens before every model call |
| API | FastAPI, Uvicorn, Server-Sent Events | Upload, ask, compare, streaming chat, evaluation |
| Front end | React 18, TypeScript, Vite, react-pdf, Recharts | Library, PDF viewer with highlights, chat, compare, eval dashboard |
| Observability | LangSmith | One trace per request with tokens and USD per call |
| Infrastructure | Terraform on AWS: CloudFront, Cognito, ALB, ECS Fargate, RDS, S3, Secrets Manager, Bedrock | The deployed stack (71 resources) |
| CI/CD | GitHub Actions with OIDC | Tests, lint, gitleaks, tflint, checkov; deploy, smoke and destroy runs |
| Tooling | pytest, pgserver, Vitest, Playwright, ruff, Docker Compose | Tests and local runs |

## Prerequisites

| | |
|---|---|
| Python | 3.12 (`requires-python >=3.12,<3.13`) |
| Node.js | 22 or later, for the web app |
| Disk space | about 3 GB for the virtual environment (CPU PyTorch, the reranker and spaCy) |
| Docker | optional: Docker Desktop, or Docker in WSL, for Option A |
| Anthropic API key | for real answers. Without one, the offline mode uses a scripted model |
| OpenAI API key | for embeddings locally. Without one, use the built-in hashing embedder |
| LangSmith key | optional, for tracing |
| For AWS | an AWS account and CLI profile, Terraform 1.11+, the GitHub CLI (`gh`), and the repo on GitHub |

No API key is needed to run the tests.

## Run it locally

### Option A — Docker Compose (recommended)

```powershell
Copy-Item .env.example .env   # then fill in ANTHROPIC_API_KEY and OPENAI_API_KEY
```

```powershell
docker compose up -d --build
```

```powershell
.\.venv\Scripts\python backend\scripts\seed.py
```

Open the app at http://localhost:8080 (nginx serves the React build and forwards `/api` to the API). The API image bakes in the reranker model (no download at startup). It is ~2.4 GB, mostly CPU PyTorch; an ONNX reranker would make it much smaller (planned as a separate change). On WSL, keep a WSL terminal open: WSL shuts the distro (and Docker) down shortly after the last WSL session ends.

### Option B — no Docker (Windows-friendly)

`pgserver` (a dev dependency) runs a local PostgreSQL + pgvector from pip. `-c backend/requirements.lock` installs the exact versions CI and the Docker image use:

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

Put the printed URI in `.env` as `DATABASE_URL`, then:

```powershell
cd backend; ..\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

No API keys yet? Set `LLM_PROVIDER=fake`, `EMBEDDINGS_PROVIDER=hashing` and `RERANKER=none` to run fully offline (answers are canned, but ingestion, versioning, retrieval and citations are real).

Then start the web app (Vite forwards `/api` to the API on port 8000; set `API_TARGET` to change that):

```powershell
cd frontend; npm install; npm run dev
```

Or skip all setup and try the UI offline: this starts a throwaway database with the corpus loaded and a scripted LLM, with no keys and no cost. Then run `npm run dev` with `API_TARGET=http://localhost:8765`.

```powershell
.\.venv\Scripts\python backend\scripts\e2e_server.py --port 8765 --seed
```

### Try it

With the API running on port 8000 and real keys set, the scripted matter demo runs a 10-turn conversation and then a recall question in a new session. It exits non-zero if any answer is uncited.

```powershell
.\.venv\Scripts\python backend\scripts\demo_matter.py
```

The [API](#api) section has `curl` examples for each endpoint.

## Deploy to AWS

The pipeline is the normal way to deploy. Only a one-time bootstrap runs from your PC, because the pipeline can't sign in to AWS before its roles exist. The full runbook, costs and security notes are in [`docs/infra.md`](docs/infra.md).

**1. One time, from a PC** (creates the state bucket and the GitHub plan and deploy roles, then copies the role ARNs and API keys into GitHub secrets without printing them):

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

`ADMIN_EMAIL` is optional: that address is invited as a contract editor on every deploy.

**2. Then from GitHub: Actions → AWS → Run workflow** on `main`, and type the action again in `confirm`:

| Action | What it does |
|---|---|
| `deploy` | Builds and pushes the image, applies Terraform (71 resources), uploads the web app, waits until healthy, loads the sample library, invites `ADMIN_EMAIL`, then runs the smoke test. About 16 minutes |
| `smoke` | API checks through CloudFront plus browser tests against the deployed site |
| `add-user` | Invites an email, optionally as a contract editor |
| `destroy` | `terraform destroy`, then proves nothing billable is left. About 7 minutes |

Every pull request also gets a `terraform plan` comment. The app URL is the CloudFront domain printed at the end of `deploy`.

## API

Interactive docs at http://localhost:8000/docs when the API runs locally. On AWS every call needs a Cognito ID token (`Authorization: Bearer …`), except `/health`.

| Endpoint | Purpose |
|---|---|
| `POST /documents` | Upload a contract (v1) or amendment (v2+). Optional form fields override the parsed header |
| `GET /documents` · `GET /documents/{id}` · `DELETE /documents/{id}` | List · version history and every chunk · delete |
| `POST /ask` | Cited, verified answer. Comparison questions are decomposed automatically |
| `POST /compare` | Always decomposes; answers with a comparison table |
| `POST /chat` | One chat turn as **Server-Sent Events**: `session`, `context`, `token`…, `memory`, `verified`, `done`. Send `matter_id` to start, `session_id` to continue |
| `POST /sessions` · `GET /sessions/{id}` | Create a session · its turns and the matter's memory files |
| `GET /matters` · `GET /matters/{matter_id}/members` | Matters you belong to · a matter's members |
| `POST /matters/{matter_id}/members` · `DELETE /matters/{matter_id}/members/{email}` | Add or remove a member (owner only) |
| `GET /matters/{matter_id}/memory` | What the model has remembered about a matter |
| `GET /documents/{id}/clauses` · `GET /documents/{id}/file?version=n` | Clauses with every version's wording · the original uploaded file |
| `POST /eval/run` · `GET /eval/runs` · `GET /eval/runs/{id}` · `GET /eval/golden` | Start an evaluation in the background (`retrieval`, `generation`, `skills`, `full`; editors only) · past runs · the golden questions |
| `GET /me` | The signed-in user and whether they're a contract editor |
| `GET /health` | Database, providers, retrieval mode, reranker, playbook, PII redaction, tracing |

`/ask`, `/compare` and `/chat` accept per-request overrides: `mode` (`vector`/`hybrid`), `rerank`, `multi_query`, `parent`, `verify`, `k`, and filters `contract_id`, `vendor`, `doc_type`.

Examples (local, `AUTH_MODE=off`):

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
cd backend; ..\.venv\Scripts\python -m pytest -m live
```

```powershell
cd frontend; npm test
```

```powershell
cd frontend; npx playwright test
```

| Suite | What it proves | Needs |
|---|---|---|
| unit (146) | chunk IDs, splits, amendments, citations · Claude client timeouts, retries and Bedrock fallback · RRF, BM25, clause merging · decomposition (incl. "which … or …"), multi-query, follow-up rewrite · 12 skill-router fixtures · CoVe · PII recognizers, token determinism, no false positives on contract words, streaming restore, redacting wrapper · tracing fails loudly and scrubs payloads · metrics with nDCG cross-checked against scikit-learn | nothing |
| `db` (60) | versioned CRUD · hybrid retrieval, filters (vendor spelling-insensitive), rerank, parents, BM25 rebuild · Memory Tool · `/chat`, `/compare` · **no signatory name reaches the LLM or the stored history** · original files and clause history · eval runs through the API, one at a time; skill A/B and optimisation round | pgserver or `TEST_DATABASE_URL` |
| `live` (13) | Phase 1 smoke · identifiers · follow-ups · prompt cache · memory across sessions · `/compare` · eval gate: **hybrid + rerank beats vector-only on recall@5**, identifiers ranked first, decomposition completes comparisons | OpenAI + Anthropic keys |
| Vitest (8) | citation markers become clickable chips (single, grouped, invalid, memory), Markdown tables keep their chips, SSE parsing across chunk boundaries | nothing |
| Playwright (1) | upload a PDF → ask in chat → click the citation → the original PDF opens with the clause highlighted | runs its own offline backend |
| Playwright deployed (2) | against the AWS stack: a visitor without a session is sent to Cognito sign-in; a signed-in editor uses the library, viewer and upload end to end | a deployed stack (`smoke.ps1 -Ui`) |

CI (GitHub Actions) runs gitleaks; backend lint and tests against a pgvector service container; frontend type-check, Vitest and build; and the Playwright smoke test. Tests never touch `DATABASE_URL`, so your dev data is safe.

### Load test

Locust drives the API with a realistic mix (`/ask`, `/compare`, library reads and streamed chat, with questions from the golden set) at 1, 5, 10 and 20 concurrent users, a minute each. By default it starts the offline server with the **real** retrieval, cross-encoder reranker, PII redaction and Postgres, and a scripted model, so it measures the application's own cost per request with no keys and no spend.

```powershell
.\.venv\Scripts\python -m pip install -c backend/requirements.lock -e "backend[load]"
```

```powershell
.\.venv\Scripts\python backend\scripts\load_test.py
```

Results from 2026-11-28 (8-core PC, one API process; full tables in [`docs/load-results.md`](docs/load-results.md)):

| Concurrent users | Requests/s | Failed | `/ask` p95 (without the model) | Library reads p95 |
|---|---|---|---|---|
| 1 | 0.4 | 0 | 1.1 s | 81 ms |
| 5 | 1.6 | 0 | 3.3 s | 330 ms |
| 10 | 2.5 | 0 | 5.6 s | 370 ms |
| 20 | 2.2 | 0 | 16 s | 920 ms |

Nothing failed, but one API process saturates at about 2.5 questions a second: the work is CPU-bound (reranker and PII detection). Targets, and what to change to meet them, are in [`docs/slo.md`](docs/slo.md). `--host <api>` with `LOAD_TOKEN` runs the same mix against a deployed stack, with real Claude calls (about USD 0.05 each).

## Cost

| What | Cost | Notes |
|---|---|---|
| One question | **about USD 0.05** | Claude inference, measured on the eval run (all-Opus); the current Sonnet/Haiku/Opus split should be cheaper but isn't re-measured |
| Full evaluation run | **about USD 3** | 271 Claude calls, 1.28M tokens (mostly cache reads); capped by `EVAL_MAX_TOKENS` (default 2M) |
| AWS stack while deployed | **about USD 0.18 an hour** (~USD 4.30 a day) | NAT, Fargate, ALB, Bedrock endpoint, RDS; estimated from list prices, model usage extra. Breakdown in [`docs/infra.md`](docs/infra.md#cost) |
| AWS stack after `destroy` | **USD 0** | Only the bootstrap state bucket and roles remain, free while idle |
| Tests and CI | **free** | They never call a paid model |

To spend less: prompt caching already makes the ~6K-token playbook cost a twentieth on repeat questions; move tasks to cheaper models with `ANTHROPIC_TASK_MODELS`; turn off `VERIFY_ANSWERS` or `MULTI_QUERY` for drafts; and destroy the AWS stack after each demo.

## Architecture

<p align="center"><img src="docs/architecture.png" alt="A lawyer signs in with Cognito and opens the React app through CloudFront, which serves it from S3 and forwards /api calls to an ALB in front of a FastAPI service on ECS Fargate. The service searches clauses in RDS PostgreSQL with pgvector, keeps contract files in S3, embeds with Bedrock Titan, answers with Claude (Bedrock as fallback) and sends traces to LangSmith; GitHub Actions pushes the image to ECR." width="900"></p>

The deployed stack on AWS. Interactive versions with copy and export: [`docs/architecture.html`](docs/architecture.html) (light) and [`docs/architecture-dark.html`](docs/architecture-dark.html) (dark); the spec is [`docs/architecture.json`](docs/architecture.json).

### One chat turn, end to end

What happens when a lawyer asks a question in the chat ([`backend/app/agents/chat.py`](backend/app/agents/chat.py)). Solid arrows are requests, dashed arrows are replies. Names are replaced by tokens before anything is sent to Claude.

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

Every request (`/ask`, `/compare` and `/chat`) shares the same core pipeline:

```
   React app (Vite + TS)  ──/api──►  FastAPI          (nginx in Docker, Vite proxy in dev)
   library · PDF viewer · chat (SSE) · compare · eval dashboard

                         POST /documents (.md / .pdf / .docx)
                                      │
            loaders → clause split → versioned IDs → embed (contextual header + chunk)
                                      ▼
            PostgreSQL + pgvector: contracts · contract_versions · chunks[is_current]
                                      │  document_files · chat_* · memory_files
                                      │  pii_tokens (vault) · eval_runs
   POST /ask · /compare · /chat       │
        │   every LLM call: names/emails/phones → [PERSON_3F2A1C] tokens, restored in answers
        │                             │
        ├─ follow-up? ── rewrite to a standalone question (trimmed history)       chat only
        ├─ comparison? ─ decompose into one sub-question per (party, topic)
        ├─ retrieve ──── vector ─┐
        │                BM25 ───┴─ weighted RRF ─ cross-encoder rerank ─ whole clause
        ├─ skill pack ── NDA | MSA | EMPLOYMENT | GENERAL (keywords, then LLM classifier)
        ├─ Claude ────── [rules + playbook] cached │ skill + excerpts + question
        │                chat: streams tokens, reads/writes matter memory (Memory Tool),
        │                      server-side clearing + compaction of long histories
        └─ verify ────── CoVe: extract claims → check each against its excerpt → revise

   LangSmith (optional): one trace per request, release-tagged, inputs/outputs PII-scrubbed
```

### Where do I change…?

| I want to… | Edit |
|---|---|
| Change the firm's negotiation playbook | [`data/playbook.md`](data/playbook.md) (path in `PLAYBOOK_PATH`) |
| Change review rules for a contract type | skill packs in [`backend/app/agents/skills.py`](backend/app/agents/skills.py) |
| Change how answers are worded or cited | [`backend/app/agents/prompts.py`](backend/app/agents/prompts.py) |
| Move one task to a different Claude model | `ANTHROPIC_TASK_MODELS` in `.env`, e.g. `{"verify_claims": "claude-sonnet-5-5"}` |
| Change how long a Claude call may take, or how often it retries | `ANTHROPIC_TIMEOUT_SECONDS`, `ANTHROPIC_CONNECT_TIMEOUT_SECONDS`, `ANTHROPIC_MAX_RETRIES` in `.env` |
| Tune retrieval (weights, k, reranker, relevance floor) | `VECTOR_WEIGHT`, `RETRIEVAL_K`, `RERANKER`, `MIN_RELEVANCE` in `.env`; code in [`retrieval.py`](backend/app/services/retrieval.py) |
| Support another file type | [`backend/app/services/loaders.py`](backend/app/services/loaders.py) |
| Recognise more kinds of personal data | [`backend/app/services/pii.py`](backend/app/services/pii.py) |
| Add an endpoint | a router in [`backend/app/api/`](backend/app/api), included in [`main.py`](backend/app/main.py) |
| Add a screen to the web app | [`frontend/src/pages`](frontend/src/pages), routed in [`App.tsx`](frontend/src/App.tsx) |
| Upgrade or add a Python dependency | edit [`backend/pyproject.toml`](backend/pyproject.toml), then regenerate [`backend/requirements.lock`](backend/requirements.lock) with the command at the top of `pyproject.toml`'s optional dependencies; CI fails if the two disagree |
| Add evaluation questions | [`data/build_golden_set.py`](data/build_golden_set.py) |
| Change model prices in the cost report | [`backend/app/core/usage.py`](backend/app/core/usage.py) |
| Change the AWS stack | [`infra/terraform/envs/full/main.tf`](infra/terraform/envs/full/main.tf) and its [`modules`](infra/terraform/modules) |

Every setting is listed with its default in [`.env.example`](.env.example) and [`backend/app/core/config.py`](backend/app/core/config.py).

## Concepts, explained

Each section follows **concept → why it matters → where it is in the code**. Sections 1–7 are the Phase 1 foundation, 8–17 are Phase 2, and 18–23 are Phase 3.

### 1. One loader output for every file type
- **Concept.** PDF, DOCX and Markdown are all converted to the same Markdown shape (`# Title`, `## 7. Clause`). In a PDF, numbered clause lines are detected with a regex. In a DOCX, Word heading styles are used.
- **Why it matters.** Later stages (chunking, IDs, citations) are written once and work for every format. Think of it as a power adapter: many plugs, one socket.
- **Code.** [`backend/app/services/loaders.py`](backend/app/services/loaders.py)

### 2. Clause-aware chunking
- **Concept.** Two-stage split. `MarkdownHeaderTextSplitter` first cuts at clause headings, then `RecursiveCharacterTextSplitter` breaks only clauses that are still too long.
- **Why it matters.** A chunk that mixes the end of *Indemnification* with the start of *Limitation of Liability* produces confused answers and wrong citations.
- **Code.** `split_clauses`, `chunk_clauses` in [`chunking.py`](backend/app/services/chunking.py)

### 3. Deterministic, versioned chunk IDs + amendments
- **Concept.** Every chunk ID is `{contract_id}::v{version}::c{index}`. An amendment creates a new version. Only the chunks of the clauses it names are marked `is_current = false` (`superseded_in = <new version>`), and the new wording is added as `v2` chunks. Every other chunk keeps its `v1` ID.
- **Why it matters.** Re-uploads are idempotent, "replace only changed clauses" is a test rather than a hope, and a citation such as `MSA-SKYLARK-001::v2::c0` tells you the answer came from Amendment 1.
- **Code.** `make_chunk_id`, `plan_amendment` in [`chunking.py`](backend/app/services/chunking.py); `apply_amendment` in [`store.py`](backend/app/services/store.py)

| Design choice | Typical vector-store CRUD (e.g. ChromaDB) | ContractReview (pgvector) |
|---|---|---|
| Update a document | delete + re-add by ID | supersede only changed clauses, keep history |
| Version history | none | `contract_versions` table + `is_current` flag |
| Filters | metadata `where` | SQL `WHERE` on vendor / doc type / contract |
| Why custom instead of `langchain_postgres.PGVector` | — | PGVector has no "current vs superseded" concept; the store is still exposed to LangChain as a retriever |

### 4. Contextual chunk headers
- **Concept.** Each chunk is searched as `"{title} | {vendor} | {doc_type} | {clause}\n{chunk}"`, but stored and cited as the chunk alone.
- **Why it matters.** *"Either party may terminate on 30 days' notice"* doesn't say which vendor it belongs to. The header is used **everywhere a chunk is scored**: embeddings, BM25 and the reranker (see the finding in section 10).
- **Code.** `embedding_text` in [`chunking.py`](backend/app/services/chunking.py)

### 5. LCEL RAG chain with citations and refusal guards
- **Concept.** `RunnableParallel(retrieved=fetch, question=passthrough) | assign(skill) | assign(draft) | assign(verification) | finalize`. The prompt numbers each excerpt `[doc N]`; the parser maps every `[doc N]` back to a chunk ID.
- **Why it matters.** Lawyers can't trust an uncited answer. Four guards, in order: **retrieval guard** (nothing relevant → refuse without an LLM call), **prompt guard** (`NOT_IN_CONTEXT`), **citation guard** (no valid citation → refusal; non-existent `[doc 9]` reported), **CoVe** (section 13).
- **Code.** [`backend/app/agents/rag_chain.py`](backend/app/agents/rag_chain.py), [`citations.py`](backend/app/services/citations.py)

### 6. Claude through the Anthropic SDK
- **Concept.** All generation uses the official `anthropic` SDK, wrapped in LCEL `RunnableLambda`s where a chain needs it. Answers run at `effort=medium`; small helper calls (rewrites, query generation, claim checks) at `effort=low` with **structured outputs** (`output_config.format` JSON schemas), so they always return parseable JSON. Server-side refusal fallback is on (except on Haiku, which has none).
- **Model per task.** Each call picks its model from its task name (`Settings.model_for`), and is priced at that model's list price in the token report:

  | Tier | Tasks | Default | Setting |
  |---|---|---|---|
  | Answers | `answer`, `chat`, `revise`, `contextualize`, `multi_query` | `claude-sonnet-5-5` | `ANTHROPIC_MODEL` |
  | Simple helpers | `classify_skill`, `decompose`, `extract_claims` | `claude-haiku-5-5` | `ANTHROPIC_HELPER_MODEL` |
  | Checks that grade other calls | `verify_claims`, `judge_answer`, `judge_relevancy`, `optimize_skill` | `claude-opus-5-5` | `ANTHROPIC_STRONG_MODEL` |

  Any single task can be moved with `ANTHROPIC_TASK_MODELS` (JSON). The verifier and judges stay on the strongest model so a cheaper answer model is graded by a stricter one, not by itself. The published eval results below were measured with every task on `claude-opus-5-5`; re-run `scripts/run_eval.py` to measure this split.
- **Why it matters.** Prompt caching, the Memory Tool and context management (sections 14–16) are first-class in the SDK. One thin `AnswerLLM` interface lets tests swap in a scripted `FakeLLM`, so CI never spends money.
- **Code.** [`backend/app/core/llm.py`](backend/app/core/llm.py)

### 7. Swappable embeddings (and an offline mode)
| Provider | Use it for | Trade-off |
|---|---|---|
| `openai` (`text-embedding-3-small`, 1536-d) | real use, live tests | needs a key, semantic matching |
| `hashing` (built in) | unit tests, keyless demo | free and deterministic, but **lexical only** |
| `bedrock` (Titan Text Embeddings v2, 1024-d) | the AWS deployment | semantic, and the text never leaves AWS (VPC endpoint) |

### 8. Hybrid retrieval: vector + BM25, fused with Reciprocal Rank Fusion
- **Concept.** Every question runs two searches: **vector** (pgvector, meaning) and **BM25** (keywords, exact terms). Their ranked lists are merged with weighted **Reciprocal Rank Fusion**: `score(d) = Σ weight / (60 + rank(d))`.
- **Why it matters.** Vector search understands *"get out of the contract early"* ≈ *"terminate for convenience"*, but has no idea what `3165` means. BM25 is the opposite. RRF combines them using **ranks only**, which is why a cosine similarity (0–1) and a BM25 score (0–30+) can be merged at all.
- **Analogy.** Two judges rank the same contestants. You don't average their raw marks (different scales); you reward contestants both judges ranked highly.
- **Code.** `weighted_rrf`, `BM25Index`, `RetrievalPipeline.retrieve` in [`retrieval.py`](backend/app/services/retrieval.py)
- **Detail.** BM25 uses **Lucene's IDF** (`log(1 + (N−n+0.5)/(n+0.5))`). The textbook formula gives zero weight to a word in half the documents, which, inside one vendor's 15 chunks, silently zeroed out the very words being searched for.

### 9. Cross-encoder reranking
- **Concept.** A cross-encoder (`ms-marco-MiniLM-L-6-v2`, runs on CPU) reads the question **and** each candidate chunk *together* and scores how well the chunk answers it. The fused shortlist is re-sorted by that score.
- **Why it matters.** Embeddings compare two vectors made separately, so they can't notice that the question asks about *this* number. A cross-encoder is slower (so it only sees the shortlist) but far more precise.
- **Analogy.** Embeddings are a librarian matching your topic to book covers; the cross-encoder opens each shortlisted book and checks the page.
- **Code.** `CrossEncoderReranker` in [`retrieval.py`](backend/app/services/retrieval.py)

### 10. Measured: why each retrieval stage exists
The three escrow clauses in the corpus are word-for-word identical except for their deposit reference, so only exact matching can tell them apart. `python backend/scripts/retrieval_benchmark.py` (real embeddings) asks where each pipeline ranks the right contract:

| Query | Right contract | Vector only | Hybrid | Hybrid + rerank |
|---|---|---|---|---|
| `3165` | MSA-SKYLARK-001 | missed | #2 | #1 |
| `escrow deposit reference 3165` | MSA-SKYLARK-001 | #3 | #2 | #1 |
| `Which contract mentions 3165?` | MSA-SKYLARK-001 | missed | #3 | #1 |
| `3008` | MSA-QUILLSTONE-001 | missed | #2 | #1 |
| `escrow deposit reference 3008` | MSA-QUILLSTONE-001 | #1 | #1 | #1 |
| `Which contract mentions 3008?` | MSA-QUILLSTONE-001 | missed | missed | #1 |
| `8197` | MSA-TIDEWATER-001 | missed | #1 | #1 |
| `escrow deposit reference 8197` | MSA-TIDEWATER-001 | #2 | #2 | #1 |
| `Which contract mentions 8197?` | MSA-TIDEWATER-001 | #1 | #1 | #1 |
| **In top 5** | | **4/9** | **8/9** | **9/9** |
| **Ranked #1** | | **2/9** | **3/9** | **9/9** |

Three things this measurement changed in the design:
1. **Equal fusion weights (0.5 / 0.5).** With 0.6 / 0.4, BM25's #1 scored less than vector's #1–#30, so a chunk only BM25 found could never reach the top 5.
2. **Rerank every candidate**, not just the fused top 20. Otherwise the BM25-only hit was cut before the cross-encoder could rescue it.
3. **Rerank on the contextual header too.** Scoring bare chunk text, the reranker put the *employment agreements'* Governing Law clauses above the Skylark MSA's for *"What is the governing law of the Skylark MSA?"*, because that clause never names Skylark. With the header it ranks first.

An honest note: on questions phrased in normal language (e.g. *"What does the SCEA require?"*), vector search alone already finds the right clauses in this corpus. The gain from hybrid search is on identifiers, codes and defined terms — exactly what lawyers search by.

### 11. Parent-clause expansion
- **Concept.** Search on small chunks, but hand the model the **whole clause** the best chunks belong to. Pieces of the same clause are merged (the splitter's overlap removed) and deduplicated.
- **Why it matters.** A long Data Protection clause may be split into three pieces; the one that matched may lack the sentence with the 48-hour deadline. Small chunks find; whole clauses answer.
- **Code.** `_expand_to_parents` in [`retrieval.py`](backend/app/services/retrieval.py)

### 12. Query intelligence: multi-query, decomposition, follow-up rewriting
| Technique | Turns | Into | When |
|---|---|---|---|
| **Multi-query** | one question | 3 paraphrases in contract wording, all searched and fused | `MULTI_QUERY=true` or per request |
| **Decomposition** | *"Compare Northwind and Skylark on indemnity"* | one sub-question per (party, topic), each retrieved with its own vendor filter, answered as a table | automatic for comparison questions; always on `/compare` |
| **Contextualize** | *"and what about its governing law?"* | *"What is the governing law of the Skylark MSA?"* | chat follow-ups |

- **Detail.** The follow-up rewrite is a `RunnableBranch`: with no history there's nothing to resolve, so the LLM call is skipped. It uses `trim_messages` to send only the most recent turns that fit 1,500 tokens.
- **Code.** [`backend/app/agents/query.py`](backend/app/agents/query.py)

### 13. Chain-of-Verification (CoVe)
- **Concept.** After the draft: (1) extract every factual claim and the `[doc N]` it cites, (2) ask a strict checker whether each claim is supported by its excerpt, (3) only if something failed, rewrite the answer without (or correcting) those claims.
- **Why it matters.** The citation guard only checks that `[doc 3]` *exists*. CoVe checks that doc 3 *says* what the sentence claims: wrong figures, claims pinned on the wrong clause.
- **Tuning (measured on the 10-turn demo).** The first version flagged 8 claims, but only 1 was a real error. 4 were because the checker didn't know *Corvane* is *"the Customer"*. 3 were correct uncited inferences such as *"clause 9 has no data-protection carve-out"*, which were auto-failed. After giving the checker that fact and judging uncited claims against all excerpts, it flagged **2 of 77 claims, both genuine**: a claim from an earlier turn's excerpt, and a sentence citing doc 1 when the support was in doc 2.
- **Code.** [`backend/app/agents/verification.py`](backend/app/agents/verification.py)

### 14. Prompt caching
- **Concept.** Caching is a **prefix match**: the API reuses everything up to a `cache_control` breakpoint if every byte before it is identical. So requests are ordered stable → volatile: `system = [rules] [firm playbook ← breakpoint]`, then `user = [skill pack] [excerpts] [question]`.
- **Why it matters.** The ~6K-token playbook is sent with every question. Measured on two identical calls: the first wrote **10,510** tokens to the cache, the second read all **10,510** back, at a twentieth of the normal input price (cache reads are 0.05x input). Putting the per-question skill pack in the system prompt would have invalidated the cache on every switch.
- **Code.** [`backend/app/agents/prompts.py`](backend/app/agents/prompts.py); usage (`cache_read_input_tokens`) is returned by every endpoint.

### 15. Matter memory with Claude's Memory Tool
- **Concept.** With the Memory Tool, **the model decides** what to remember. It calls commands like `create /memories/matter_notes.md` or `view /memories`, and our backend carries them out. Files live in Postgres, **one directory per legal matter**.
- **Why it matters.** *"Remember the client's risk appetite is low"* in Monday's chat is recalled in Thursday's new chat on the same matter, and is invisible to every other matter. Facts from memory are cited as `[memory]`.
- **Safety.** Paths outside `/memories` (and `..`) are rejected; the model is told never to copy contract text into memory (the library is the source of truth).
- **Code.** [`backend/app/services/memory.py`](backend/app/services/memory.py), tool loop in `converse_stream` in [`llm.py`](backend/app/core/llm.py)

| Who manages state | Example | Here |
|---|---|---|
| The application | chat history table | `chat_messages` (append-only) |
| **The model** | Memory Tool files | `memory_files`, per matter |
| The API server | compaction / clearing | section 16 |

### 16. Context management for long conversations
- **Concept.** The stored chat history is **append-only**: every message is sent back exactly as received, including the model's reasoning and tool blocks. Two server-side strategies keep it affordable:
  - **tool-result clearing** removes old memory-tool results once the prompt passes 30K tokens (keeps the last 3);
  - **compaction** summarises older turns once it passes 150K tokens.
- **Why it matters.** Editing or trimming history in our own code would break the prompt cache and the model's continuity of reasoning. The API does it safely instead. The one client-side trim is the cheap follow-up rewrite (section 12), which only needs recent turns.
- **Corrections stay append-only too.** If CoVe revises an answer, the next turn carries a note with the corrected version instead of rewriting the stored history.
- **The history itself is cached.** A second, moving breakpoint goes on the newest block of every chat request (`with_history_marker`), so each request reads the whole earlier conversation from the cache and writes only what was added since the last one. Cache writes bill only the part past the longest cached prefix, so the marker never re-writes old turns. Only the copy sent to the API carries the marker; the stored history is unchanged. Measured on a live 4-turn chat:

  | Turn | Uncached input | Cache read | Cache write (new part only) |
  |---|---|---|---|
  | 1 (2 requests: memory check, then answer) | 4 / 2 | 0 / 13,071 | 13,071 / 88 |
  | 2 | 4 | 13,071 | 1,323 |
  | 3 | 4 | 14,394 | 1,213 |
  | 4 | 4 | 15,607 | 1,800 |

  Before this, only the 10,510-token system prompt was cached and every earlier turn was re-billed at the full input price on every request.
- **Code.** `converse_stream` in [`llm.py`](backend/app/core/llm.py), [`backend/app/agents/chat.py`](backend/app/agents/chat.py)

### 17. Skill packs
- **Concept.** A skill pack is a small bundle of review rules plus a worked example for one contract type (NDA, MSA/SOW, Employment, General). A router picks **exactly one** per question: explicit `doc_type` filter → keywords (only if one pack clearly wins) → a small LLM classifier → General.
- **Why it matters.** Loading every rule set into every prompt wastes tokens and distracts the model with irrelevant rules (*"flag any non-compete"* while reading an NDA). The pack goes in the **user** message, so it never breaks the cached system prefix.
- **Code.** [`backend/app/agents/skills.py`](backend/app/agents/skills.py)

### 18. PII redaction before every LLM call
- **Concept.** Before any text leaves for the model provider, Microsoft Presidio finds **personal** data (names, emails, phone numbers) and replaces each value with a token such as `[PERSON_9C41B2]`. The real value goes into a vault table in our own database. When the answer comes back, tokens are swapped back for the user. Company names stay readable: they aren't personal data, and the model needs them to answer.
- **Why it matters.** Contracts name signatories and employees. The legal team may see them; a third-party model provider shouldn't.
- **Analogy.** A cloakroom ticket. You hand over your coat (the name) and get a numbered ticket (the token); only the cloakroom (our database) can turn the ticket back into the coat.
- **Design details.**
  - **Deterministic tokens** (an HMAC of the value): the same person gets the same token in every request. Chat history, the model's memory files and follow-up questions stay consistent, and none of them ever hold a real name.
  - **Three recognizers, most specific first:** signature lines ("Signed for X: *name*"), a known-people list built from the library (employees and every signatory), and spaCy's named-entity model for everyone else.
  - **Measured false positives, then fixed:** spaCy's small model tagged "Deliverables", "Appendix A." and "Financial Controller" as people, and once swallowed a whole "Document Type:" line. Its guesses are now cut at line breaks and accepted only when shaped like a 2–4 word name. On the whole library it now replaces exactly the 23 real people and nothing else.
  - **Streaming:** a token can be split across two streamed chunks (`[PERSON_9C` + `41B2]`); a small buffer holds the text back until it can restore it.
- **Code.** [`backend/app/services/pii.py`](backend/app/services/pii.py), `RedactingLLM` in [`llm.py`](backend/app/core/llm.py)

### 19. LangSmith tracing that fails loudly
- **Concept.** With `LANGSMITH_TRACING=true`, every request becomes one trace with spans for ingestion, retrieval, each Claude call, verification and chat turns. Every span is tagged `release:<RELEASE>`.
- **Why it matters.**
  - **Fail loudly:** the classic failure is a typo'd key that silently records nothing for weeks. Here the app runs an authenticated check at startup and **refuses to start** if the key is missing or rejected.
  - **Release tags:** a quality drop can be traced to the deploy that caused it.
  - **Privacy:** trace inputs and outputs pass through the same PII redactor; a tracing vendor is a third party too.
- **Two traps found by testing against the real service.**

  | Trap | What happened | Fix |
  |---|---|---|
  | Tracing "on" but nothing recorded | Settings are read from `.env`, not the process environment, so the SDK's own `LANGSMITH_TRACING` check saw nothing and dropped every span, even after the startup auth check passed | `@traced` passes `enabled=True` explicitly |
  | Names leaking through LangChain spans | LCEL's own `RunnableSequence` / `RunnableAssign` spans nest under our traces but skip the decorator's scrubber; in a live check, 17 of 23 spans carried a person's name | the scrubber is also the client's `hide_inputs` / `hide_outputs`, so every span is redacted |

  Unit tests pin both fixes. A live check (one contract, one question) found 23 spans, release-tagged, with no names in any of them.
- **Destination.** `LANGSMITH_PROJECT`, or an agent address (`LANGSMITH_AGENT_ID` + `LANGSMITH_AGENT_ENVIRONMENT`) so local, staging and production land in separate projects. Half an address is a startup error.
- **Code.** [`backend/app/core/tracing.py`](backend/app/core/tracing.py)

### 20. Citations you can click: original files and clause history
- **Concept.** Every upload's original file is stored per version, and `/documents/{id}/clauses` returns each clause's current text plus every earlier version. In the UI, clicking a citation opens the contract at that clause. A PDF is rendered with the clause's lines highlighted; other formats show the clause text with its earlier wording one click away.
- **Why it matters.** A lawyer won't trust a summary; they check the source. This makes checking a single click.
- **Code.** `save_file`, `clause_history` in [`store.py`](backend/app/services/store.py); [`frontend/src/pages/Viewer.tsx`](frontend/src/pages/Viewer.tsx), [`PdfView.tsx`](frontend/src/components/PdfView.tsx)

### 21. RAG evaluation: a golden set and hand-written metrics
- **Concept.** 30 questions, each with the clauses that answer it and the facts a correct answer must contain, in five types: lookup, amended, identifier, paraphrase and comparison. The set is **built from the generator's own data**, so every expected value is correct by construction. Metrics are written out by hand so each formula is visible:

| Metric | Question it answers |
|---|---|
| recall@k | Did we find what we needed? |
| precision@k | How much of what we showed was useful? |
| MRR | How far down is the first right clause? |
| nDCG@k | Are the right clauses near the top, not just present? (checked against scikit-learn) |

- **Results** (real embeddings and reranker, full table in [`docs/eval-results.md`](docs/eval-results.md)):

| Pipeline | recall@1 | recall@5 | MRR | nDCG@5 | paraphrase recall@5 |
|---|---|---|---|---|---|
| vector only | 65% | 87% | 0.76 | 0.78 | 83% |
| hybrid (+ BM25) | 58% | 85% | 0.72 | 0.74 | 50% |
| **hybrid + rerank** | **85%** | **100%** | **0.93** | **0.94** | **100%** |

- **What this shows, honestly:** adding BM25 on its own made results slightly **worse**. Questions phrased in everyday language share few words with the clause, and keyword search pulls in clauses that merely share common words. **The reranker is what makes hybrid search pay off**: it scores the right clause first for 85% of questions, up from 65%.
- **What the eval caught and changed:**
  - Comparison questions like *"Which NDA lasts longer, Skylark's or Copperline's?"* weren't recognised as comparisons. The detector now handles "which … or …" and comparatives.
  - The decomposer produced the vendor "Redmaple", which matched nothing for "Red Maple Facilities Corp.", so that party's search came back empty. Vendor filters now ignore spaces and punctuation; an empty filtered search falls back to unfiltered; and each party's results are interleaved so both appear near the top.
- **Answer quality and the skill A/B** (accuracy, faithfulness from CoVe, an LLM-judged relevancy score, routed skill pack vs generic prompt, and one meta-prompt optimisation round on the weakest pack) were measured live: **97% accuracy** (29/30; the miss is one everyday-language question the model declined to answer), **99% faithfulness**, relevancy 3.97/5. Skill packs beat the generic prompt for employment (+1.00) and MSA (+0.18) questions but not for NDAs (-0.33); one optimisation round lifted the NDA pack from 3.67 to 4.67 by cutting padding. A full run is 271 Claude calls, about 1.3M tokens (mostly cache reads), roughly USD 3.
- **Token accounting and a hard cap.** Every Claude call in a run is counted (input, output, cache reads and writes) by stage and by task, with an estimated cost at list prices. Once the run's cap is reached (`--max-tokens` / `EVAL_MAX_TOKENS`, default 2M), no new call is sent: finished questions are kept and the report is marked partial.
- **Code.** [`backend/app/eval/`](backend/app/eval), [`data/build_golden_set.py`](data/build_golden_set.py), `scripts/run_eval.py`

### 22. Skill A/B and meta-prompt optimisation
- **Concept.** Each golden question is answered twice, with the routed skill pack and with the generic pack, and graded by a reference-based LLM judge (1–5). The weakest pack then gets **one optimisation round**: an LLM rewrites its rules from the grader's feedback, and the pack's questions are re-answered and re-graded.
- **Why it matters.** Skill packs cost prompt tokens; this measures whether they earn them. The optimised rules are recorded as a *proposal*, never applied automatically, so they don't overfit to 30 questions.
- **Code.** `skills_eval` in [`runner.py`](backend/app/eval/runner.py)

### 23. The web app
| Screen | What it does |
|---|---|
| **Library** | Upload contracts or amendments (an amendment reports exactly which clauses it replaced), filter, delete |
| **Viewer** | Original PDF with the cited clause highlighted, clause list, version timeline, earlier wording of amended clauses |
| **Chat** | Streams tokens over SSE; shows the rewritten follow-up, chosen skill, memory writes and fact-check corrections; matter memory panel |
| **Compare** | Pick two parties and a topic (or type a question); cited comparison table plus the cited clauses side by side |
| **Evaluation** | Start runs (paid runs ask first, with a cost estimate), recall@k and per-type charts, answer-quality tiles, skill A/B |

- **Code.** [`frontend/src`](frontend/src); citation rendering in [`CitedAnswer.tsx`](frontend/src/components/CitedAnswer.tsx)

- **Code-split.** PDF.js loads only with the Viewer and the charts only with the Evaluation screen: the main bundle went from 342 KB to 141 KB gzipped.

### 24. Sign-in, contract editors and matter membership
- **Concept.** On AWS every request carries a Cognito **ID token**, checked by the API (signature against the pool's keys, issuer, audience, expiry). The rules are enforced server-side, never only by hiding buttons:

  | Action | Who |
  |---|---|
  | upload, amend or delete contracts; start a (paid) eval | the `contract-editors` group |
  | read contracts, `/ask`, `/compare` | anyone signed in |
  | a matter's chats, sessions and memory | that matter's members only |

  The first person to open a new matter becomes its **owner** and adds colleagues by email. Even a contract editor can't read a matter they don't belong to.
- **Why it matters.** Matter memory holds client positions and negotiation decisions; without membership, anyone who knew a matter ID could read it. `AUTH_MODE=off` keeps local development keyless.
- **Code.** [`backend/app/core/auth.py`](backend/app/core/auth.py), [`backend/app/api/access.py`](backend/app/api/access.py), [`frontend/src/auth.ts`](frontend/src/auth.ts)

### 25. The same image, AWS-native providers
| Concern | Local | AWS | Code |
|---|---|---|---|
| Original files | Postgres `BYTEA` | S3 (`FILE_STORE=s3`) | [`files.py`](backend/app/services/files.py) |
| Embeddings | OpenAI | Titan v2 through a VPC endpoint | [`embeddings.py`](backend/app/core/embeddings.py) |
| Claude outage | error after retries | the same call retried on Claude through Bedrock (`BEDROCK_FALLBACK`; 5xx, 429, connection errors and timeouts only) | `_create` in [`llm.py`](backend/app/core/llm.py) |
| Hung Claude call | gives up after `ANTHROPIC_TIMEOUT_SECONDS` (120 s) per attempt, with `ANTHROPIC_MAX_RETRIES` (2) retries | the same limits, then the Bedrock fallback | `client_limits` in [`llm.py`](backend/app/core/llm.py) |
| Prompt-cache lifetime | 5 min | 1 h (`PROMPT_CACHE_TTL`): questions come minutes apart | [`prompts.py`](backend/app/agents/prompts.py) |
| Database credentials | `DATABASE_URL` | RDS-managed secret injected as `DB_USER` / `DB_PASSWORD` | [`config.py`](backend/app/core/config.py) |

### 26. Token cost per trace in LangSmith
- **Concept.** Each Claude span reports `usage_metadata`: all input tokens (cache included, itemised as `cache_read` / `cache_creation`), output tokens and the cost at that model's list price. LangSmith adds them up per request and per chat turn.
- **Why it matters.** "What did that answer cost?" is answered on the trace itself, per model tier.
- **Code.** `_report_usage` in [`llm.py`](backend/app/core/llm.py)

### 27. Infrastructure as code: deploy → demo → destroy
- **Concept.** One Terraform environment creates the whole stack (71 resources). `scripts/aws/deploy.ps1` builds the image, applies, uploads the web app and seeds; `destroy.ps1` removes everything and then **proves nothing billable is left** (tag index plus direct queries for NAT, RDS, ALB, ECS, CloudFront). **GitHub Actions is the normal way to deploy** (one named step per stage, plan posted on every PR, smoke test through the API and a real browser after each deploy), signing in with OIDC roles, so no AWS keys are stored anywhere; only the one-time bootstrap runs from a PC.
- **Why it matters.** The full stack costs about USD 0.18 an hour, and only while a demo is running.
- **Checks.** `terraform fmt` / `validate`, `tflint` and `checkov` run in CI; every `checkov` exception is written next to its resource with the reason.
- **Code and runbook.** [`infra/terraform`](infra/terraform), [`scripts/aws`](scripts/aws), [`docs/infra.md`](docs/infra.md)

## Hardening backlog

| Gap | Why it matters |
|---|---|
| Streaming chat has no fallback | An Anthropic outage fails every chat turn; the Bedrock fallback covers single calls only. |
| No evals in CI | A prompt or retrieval change can lower accuracy without any check failing. |
| No prompt-injection tests | Instructions planted in an uploaded contract are not tested against. |
| One API process saturates at ~2.5 questions/s | The offline load test shows the app's own work per question (reranker, PII detection) going from 1.1 s to 16 s p95 between 1 and 20 users, before any model time; a 1-vCPU task saturates sooner. See [`docs/slo.md`](docs/slo.md). |
| No load test with the real model | End-to-end latency under load, including Claude, hasn't been measured on the deployed stack. |
| Eval cost measured on the all-Opus run | The per-question cost with the current Sonnet/Haiku/Opus split is unknown. |

## Synthetic data

`python data/generate_contracts.py` regenerates, byte for byte, 40 contracts — NDA / MSA / SOW for 10 fictional vendors plus 10 employment agreements — as `.md`, `.docx` and `.pdf`, 8 clause-level amendments, and a ~6K-token negotiation playbook. Three MSAs carry a Source Code Escrow clause with a deposit reference (the identifier benchmark above), and every contract has signature lines (the PII tests). `python data/build_golden_set.py` derives the 30-question evaluation set from the same data. All companies and people are fictional.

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
data/                   generators + generated contracts, amendments, playbook, eval/golden.json
docs/                   architecture diagram (.json spec, .png/.svg/.html), metrics.json, maturity.json, eval-results.md (+ .json), load-results.md (+ .json), slo.md, infra.md, screenshots/
```
