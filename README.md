# ContractReview — Contract Analysis & Legal Research Workbench

> **Stack:** Python 3.12 · FastAPI · LangChain LCEL · Anthropic Claude · PostgreSQL + pgvector · Docker · (Phase 3) React + Vite + TS · (Phase 4) Terraform on AWS

A legal team holds hundreds of contracts and amendments. Answering *"what's our indemnity cap with vendor X?"* means hours of reading, and the answer has to **cite the exact clause**. When an amendment changes a clause, **only that clause** may change, and the old wording must stay on record.

ContractReview ingests contracts into a **versioned clause store** and answers questions with **`[doc N]` citations** that point to a specific contract, version and clause.

## Status

| Phase | Scope | State |
|---|---|---|
| **1. Foundation, ingestion & cited RAG** | Loaders, clause-aware chunking, versioned pgvector store, LCEL `/ask` with citations + refusal guard | ✅ this PR |
| 2. Advanced retrieval & context engineering | Hybrid BM25 + vector, rerank, multi-query, CoVe, conversational RAG, prompt caching, Memory Tool, skill packs | planned |
| 3. Web frontend, PII safety & RAG eval | React UI, Presidio, LangSmith, recall@k / MRR / nDCG dashboard | planned |
| 4. AWS full deployment | Terraform: VPC, ECS Fargate, RDS pgvector, S3, CloudFront, Bedrock | planned |

---

## Architecture (Phase 1)

```
            POST /documents (.md / .pdf / .docx)
                         │
   ┌─────────────────────▼──────────────────────┐
   │ Loaders → normalised Markdown + metadata   │  contract_id, vendor, doc_type, version
   │ Clause split (## headings) → size split    │  one chunk never mixes two clauses
   │ Deterministic IDs  {contract}::v{n}::c{i}  │
   │ Embed (contextual header + chunk)          │
   └─────────────────────┬──────────────────────┘
                         ▼
          PostgreSQL + pgvector  (contracts · contract_versions · chunks[is_current])
                         ▲
   ┌─────────────────────┴──────────────────────┐
   │ POST /ask   LCEL chain                     │
   │  RunnableParallel(context=retriever,       │
   │                   question=passthrough)    │
   │  → retrieval guard (nothing relevant? refuse, no LLM call)
   │  → prompt → Claude → [doc N] citation parser
   └────────────────────────────────────────────┘
```

---

## Concepts, explained

Each section follows **concept → why it matters → where it is in the code**.

### 1. One loader output for every file type
- **Concept.** PDF, DOCX and Markdown are all converted to the same Markdown shape (`# Title`, `## 7. Clause`). In a PDF, numbered clause lines are detected with a regex. In a DOCX, Word heading styles are used.
- **Why it matters.** Later stages (chunking, IDs, citations) are written once and work for every format. Think of it as a power adapter: many plugs, one socket.
- **Code.** [`backend/app/services/loaders.py`](backend/app/services/loaders.py)

### 2. Clause-aware chunking
- **Concept.** Two-stage split. `MarkdownHeaderTextSplitter` first cuts at clause headings, then `RecursiveCharacterTextSplitter` breaks only clauses that are still too long.
- **Why it matters.** A chunk that mixes the end of *Indemnification* with the start of *Limitation of Liability* produces confused answers and wrong citations. Splitting at clause headings keeps a chunk's meaning, and its citation, about one thing.
- **Code.** `split_clauses`, `chunk_clauses` in [`chunking.py`](backend/app/services/chunking.py)

### 3. Deterministic, versioned chunk IDs + amendments
- **Concept.** Every chunk ID is `{contract_id}::v{version}::c{index}`. An amendment creates a new version. Only the chunks of the clauses it names are marked `is_current = false` (`superseded_in = <new version>`), and the new wording is added as `v2` chunks. Every other chunk keeps its `v1` ID.
- **Why it matters.**
  - *Idempotent:* re-uploading the same file gives the same IDs (an upsert, not duplicates).
  - *Precise:* "amendment replaces only changed chunks" is a test, not a hope.
  - *Auditable:* a citation such as `MSA-SKYLARK-001::v2::c0` tells you the answer came from Amendment 1. The superseded wording is still in the table for history.
- **Code.** `make_chunk_id`, `plan_amendment` in [`chunking.py`](backend/app/services/chunking.py); `apply_amendment` in [`store.py`](backend/app/services/store.py)

| Design choice | Typical vector-store CRUD (e.g. ChromaDB) | ContractReview (pgvector) |
|---|---|---|
| Update a document | delete + re-add by ID | supersede only changed clauses, keep history |
| Version history | none | `contract_versions` table + `is_current` flag |
| Filters | metadata `where` | SQL `WHERE` on vendor / doc type / contract |
| Why custom instead of `langchain_postgres.PGVector` | — | PGVector has no "current vs superseded" concept; the store is still exposed to LangChain as a `BaseRetriever` |

### 4. Contextual chunk headers
- **Concept.** We embed `"{title} | {vendor} | {doc_type} | {clause}\n{chunk}"` but store and cite only the chunk.
- **Why it matters.** The sentence *"Either party may terminate on 30 days' notice"* doesn't say which vendor it belongs to. Without the header, a query like "Skylark MSA termination" matched the preamble (the only chunk that names Skylark) instead of the Termination clause. With it, the amended Termination clause ranks first.
- **Code.** `embedding_text` in [`chunking.py`](backend/app/services/chunking.py)

### 5. LCEL RAG chain with citations and two refusal guards
- **Concept.** `RunnableParallel(context=retriever, question=passthrough) | assign(answer=generate) | finalize`. The prompt numbers each excerpt `[doc N]`, and the parser maps every `[doc N]` back to a chunk ID.
- **Why it matters.** Lawyers can't trust an uncited answer. Two guards stop hallucination:
  1. **Retrieval guard:** if no chunk clears `MIN_RELEVANCE`, the chain refuses **without calling the LLM** (cheaper and safer).
  2. **Prompt guard:** the model must reply `NOT_IN_CONTEXT` when the excerpts don't answer the question. An answer with zero valid citations is also treated as a refusal. A citation number that doesn't exist (e.g. `[doc 9]` with 5 excerpts) is reported in `invalid_citations`.
- **Code.** [`backend/app/agents/rag_chain.py`](backend/app/agents/rag_chain.py), [`citations.py`](backend/app/services/citations.py)

### 6. Claude through the Anthropic SDK, wrapped for LCEL
- **Concept.** Generation uses the official `anthropic` SDK (`claude-opus-5-5`, `effort` configurable, server-side refusal fallback enabled). It's called from a `RunnableLambda`, so it still composes in LCEL.
- **Why it matters.** Phase 2 needs prompt-cache breakpoints, the Memory Tool and compaction, which are first-class in the SDK. Keeping one thin `AnswerLLM` interface also lets tests swap in a scripted `FakeLLM`, so CI never spends money.
- **Code.** [`backend/app/core/llm.py`](backend/app/core/llm.py)

### 7. Swappable embeddings (and an offline mode)
| Provider | Use it for | Trade-off |
|---|---|---|
| `openai` (`text-embedding-3-small`, 1536-d) | real use, live tests | needs a key, semantic matching |
| `hashing` (built in) | unit tests, keyless demo | free and deterministic, but **lexical only**: "indemnity" doesn't match "Indemnification" |
| Bedrock Titan | Phase 4 on AWS | same interface |

---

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

### Option B — no Docker (Windows-friendly)

`pgserver` (a dev dependency) runs a local PostgreSQL + pgvector from pip:

```powershell
py -3.12 -m venv .venv; .\.venv\Scripts\python -m pip install -e "backend[dev]"
```

```powershell
.\.venv\Scripts\python -c "import pgserver; print(pgserver.get_server('.pgdata', cleanup_mode=None).get_uri())"
```

Put the printed URI in `.env` as `DATABASE_URL`, then:

```powershell
cd backend; ..\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

No API keys yet? Set `LLM_PROVIDER=fake` and `EMBEDDINGS_PROVIDER=hashing` to run fully offline (answers are canned, but ingestion, versioning, retrieval and citations are real).

### API walkthrough (`curl`)

```powershell
curl.exe http://localhost:8000/health
```

```powershell
curl.exe -F "file=@data/contracts/MSA-SKYLARK-001.md" http://localhost:8000/documents
```

```powershell
curl.exe -F "file=@data/amendments/AMD-MSA-SKYLARK-001-01.md" http://localhost:8000/documents
```

```powershell
curl.exe http://localhost:8000/documents/MSA-SKYLARK-001
```

```powershell
curl.exe -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{\"question\": \"What notice is needed to terminate the Skylark MSA for convenience?\"}'
```

```powershell
curl.exe -X DELETE http://localhost:8000/documents/MSA-SKYLARK-001
```

| Endpoint | Purpose |
|---|---|
| `POST /documents` | Upload a contract (v1) or amendment (v2+). Optional form fields `contract_id`, `vendor`, `doc_type` override the parsed header |
| `GET /documents` | List contracts with current version and chunk count |
| `GET /documents/{id}` | Version history + every chunk with `is_current` / `superseded_in` |
| `DELETE /documents/{id}` | Delete a contract, its versions and chunks |
| `POST /ask` | `{question, k?, contract_id?, vendor?, doc_type?}` → answer, citations, retrieved chunks |

Interactive docs: http://localhost:8000/docs

## Tests

```powershell
cd backend; ..\.venv\Scripts\python -m pytest -m "not live"
```

```powershell
cd backend; ..\.venv\Scripts\python -m pytest -m live -k smoke
```

| Suite | What it proves | Needs |
|---|---|---|
| unit | chunk-ID determinism, clause-aware splits, amendment planning, citation parser, refusal on out-of-corpus questions (LLM mocked) | nothing |
| `db` | versioned CRUD: amendment replaces **only** changed chunks, history kept, stacked amendments, filters, API end-to-end | local pgserver or `TEST_DATABASE_URL` |
| `live` smoke | ingest 5 contracts + 1 amendment, ask 3 questions, every answer has ≥ 1 valid citation from the expected contract | OpenAI + Anthropic keys |

CI (GitHub Actions) runs gitleaks, ruff and `pytest -m "not live"` against a pgvector service container. Tests never touch `DATABASE_URL`, so your dev data is safe.

## Synthetic data

`python data/generate_contracts.py` regenerates (deterministically) 40 contracts — NDA / MSA / SOW for 10 fictional vendors plus 10 employment agreements — as `.md`, `.docx` and `.pdf`, 8 clause-level amendments, and a >4K-token negotiation playbook (used for prompt caching in Phase 2). All companies and people are fictional.

## Repository layout

```
backend/app/{api,agents,core,services}   FastAPI routers · LCEL chain · config/LLM/embeddings · loaders/chunking/store
backend/tests/                           unit · db · live
backend/scripts/seed.py                  load the corpus through the API
data/                                    generator + generated contracts, amendments, playbook
.github/workflows/ci.yml                 lint + tests + secret scan
```
