# ContractReview — Contract Analysis & Legal Research Workbench

> **Stack:** Python 3.12 · FastAPI · LangChain LCEL · Anthropic Claude · PostgreSQL + pgvector · BM25 · cross-encoder reranking · Docker · (Phase 3) React + Vite + TS · (Phase 4) Terraform on AWS

A legal team holds hundreds of contracts and amendments. Answering *"what's our indemnity cap with vendor X, and how does it compare to vendor Y?"* means hours of reading, and the answer has to **cite the exact clause**. When an amendment changes a clause, **only that clause** may change, and the old wording must stay on record.

ContractReview ingests contracts into a **versioned clause store**, finds the right clauses with **hybrid search and reranking**, answers with **`[doc N]` citations** that are **fact-checked before you see them**, and holds **multi-turn conversations per legal matter** that remember what you told it, even in a new session.

## Status

| Phase | Scope | State |
|---|---|---|
| 1. Foundation, ingestion & cited RAG | Loaders, clause-aware chunking, versioned pgvector store, LCEL `/ask` with citations + refusal guard | ✅ merged |
| **2. Advanced retrieval & context engineering** | Hybrid BM25 + vector, cross-encoder rerank, parent clauses, multi-query, decomposition, CoVe, conversational RAG, prompt caching, Memory Tool, context management, skill packs | ✅ this PR |
| 3. Web frontend, PII safety & RAG eval | React UI, Presidio, LangSmith, recall@k / MRR / nDCG dashboard | planned |
| 4. AWS full deployment | Terraform: VPC, ECS Fargate, RDS pgvector, S3, CloudFront, Bedrock | planned |

---

## Architecture

```
                         POST /documents (.md / .pdf / .docx)
                                      │
            loaders → clause split → versioned IDs → embed (contextual header + chunk)
                                      ▼
            PostgreSQL + pgvector: contracts · contract_versions · chunks[is_current]
                                      │         chat_sessions · chat_messages · memory_files
   POST /ask · /compare · /chat       │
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
```

---

## Concepts, explained

Each section follows **concept → why it matters → where it is in the code**. Sections 1–7 are the Phase 1 foundation; 8–17 are Phase 2.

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
- **Concept.** All generation uses the official `anthropic` SDK (`claude-opus-5-5`), wrapped in LCEL `RunnableLambda`s where a chain needs it. Answers run at `effort=medium`; small helper calls (rewrites, query generation, claim checks) at `effort=low` with **structured outputs** (`output_config.format` JSON schemas), so they always return parseable JSON. Server-side refusal fallback is on.
- **Why it matters.** Prompt caching, the Memory Tool and context management (sections 14–16) are first-class in the SDK. One thin `AnswerLLM` interface lets tests swap in a scripted `FakeLLM`, so CI never spends money.
- **Code.** [`backend/app/core/llm.py`](backend/app/core/llm.py)

### 7. Swappable embeddings (and an offline mode)
| Provider | Use it for | Trade-off |
|---|---|---|
| `openai` (`text-embedding-3-small`, 1536-d) | real use, live tests | needs a key, semantic matching |
| `hashing` (built in) | unit tests, keyless demo | free and deterministic, but **lexical only** |
| Bedrock Titan | Phase 4 on AWS | same interface |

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
- **Why it matters.** The ~6K-token playbook is sent with every question. Measured on two identical calls: the first wrote **10,510** tokens to the cache, the second read all **10,510** back, at about a tenth of the normal input price. Putting the per-question skill pack in the system prompt would have invalidated the cache on every switch.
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
- **Code.** `converse_stream` in [`llm.py`](backend/app/core/llm.py), [`backend/app/agents/chat.py`](backend/app/agents/chat.py)

### 17. Skill packs
- **Concept.** A skill pack is a small bundle of review rules plus a worked example for one contract type (NDA, MSA/SOW, Employment, General). A router picks **exactly one** per question: explicit `doc_type` filter → keywords (only if one pack clearly wins) → a small LLM classifier → General.
- **Why it matters.** Loading every rule set into every prompt wastes tokens and distracts the model with irrelevant rules (*"flag any non-compete"* while reading an NDA). The pack goes in the **user** message, so it never breaks the cached system prefix.
- **Code.** [`backend/app/agents/skills.py`](backend/app/agents/skills.py)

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

The API image bakes in the reranker model (no download at startup). It is ~2.4 GB, mostly CPU PyTorch; an ONNX reranker would make it much smaller, which Phase 4 can do. On WSL, keep a WSL terminal open: WSL shuts the distro (and Docker) down shortly after the last WSL session ends.

### Option B — no Docker (Windows-friendly)

`pgserver` (a dev dependency) runs a local PostgreSQL + pgvector from pip:

```powershell
py -3.12 -m venv .venv
```

```powershell
.\.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
```

```powershell
.\.venv\Scripts\python -m pip install -e "backend[dev,rerank]"
```

```powershell
.\.venv\Scripts\python -c "import pgserver; print(pgserver.get_server('.pgdata', cleanup_mode=None).get_uri())"
```

Put the printed URI in `.env` as `DATABASE_URL`, then:

```powershell
cd backend; ..\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

No API keys yet? Set `LLM_PROVIDER=fake`, `EMBEDDINGS_PROVIDER=hashing` and `RERANKER=none` to run fully offline (answers are canned, but ingestion, versioning, retrieval and citations are real).

### Try it

```powershell
curl.exe -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{\"question\": \"Which contract has escrow deposit reference 8197?\"}'
```

```powershell
curl.exe -X POST http://localhost:8000/compare -H "Content-Type: application/json" -d '{\"question\": \"Compare the indemnity caps of Northwind and Skylark\"}'
```

```powershell
curl.exe -N -X POST http://localhost:8000/chat -H "Content-Type: application/json" -d '{\"matter_id\": \"northwind-renewal\", \"question\": \"Remember that the client risk appetite is low.\"}'
```

```powershell
.\.venv\Scripts\python backend\scripts\demo_matter.py
```

`demo_matter.py` runs the scripted 10-turn matter conversation and then a recall question in a new session; it exits non-zero if any answer is uncited.

| Endpoint | Purpose |
|---|---|
| `POST /documents` | Upload a contract (v1) or amendment (v2+). Optional form fields override the parsed header |
| `GET /documents` · `GET /documents/{id}` · `DELETE /documents/{id}` | List · version history and every chunk · delete |
| `POST /ask` | Cited, verified answer. Comparison questions are decomposed automatically |
| `POST /compare` | Always decomposes; answers with a comparison table |
| `POST /chat` | One chat turn as **Server-Sent Events**: `session`, `context`, `token`…, `memory`, `verified`, `done`. Send `matter_id` to start, `session_id` to continue |
| `POST /sessions` · `GET /sessions/{id}` | Create a session · its turns and the matter's memory files |
| `GET /matters/{matter_id}/memory` | What the model has remembered about a matter |
| `GET /health` | Database, providers, retrieval mode, reranker, playbook loaded |

`/ask`, `/compare` and `/chat` accept per-request overrides: `mode` (`vector`/`hybrid`), `rerank`, `multi_query`, `parent`, `verify`, `k`, and filters `contract_id`, `vendor`, `doc_type`. Interactive docs: http://localhost:8000/docs

## Tests

```powershell
cd backend; ..\.venv\Scripts\python -m pytest -m "not live"
```

```powershell
cd backend; ..\.venv\Scripts\python -m pytest -m live
```

| Suite | What it proves | Needs |
|---|---|---|
| unit (62) | chunk IDs, splits, amendments, citations · RRF order and weights, BM25 on acronyms and headers, clause merging · decomposition, multi-query, follow-up rewrite skips the LLM without history and trims long history · 12 skill-router fixtures · CoVe drops an injected false claim, keeps supported answers, judges uncited inferences | nothing |
| `db` (34) | versioned CRUD · hybrid finds the escrow clause, filters on both retrievers, rerank reorders, parent expansion, BM25 index rebuilds after an amendment · Memory Tool commands, path safety, matter isolation · `/chat` SSE order, follow-up history, memory across sessions, `/compare` cites both parties | pgserver or `TEST_DATABASE_URL` |
| `live` (10) | Phase 1 smoke (3 questions, valid citations) · identifiers missed by vector-only, found by hybrid, ranked #1 with rerank (×3) · follow-up resolves to the same contract · second call reads the prompt cache · memory written and recalled in a new session · `/compare` cites both parties with the amended cap, verified | OpenAI + Anthropic keys (≈ USD 0.30) |

CI (GitHub Actions) runs gitleaks, ruff and `pytest -m "not live"` against a pgvector service container. Tests never touch `DATABASE_URL`, so your dev data is safe.

## Synthetic data

`python data/generate_contracts.py` regenerates, byte for byte, 40 contracts — NDA / MSA / SOW for 10 fictional vendors plus 10 employment agreements — as `.md`, `.docx` and `.pdf`, 8 clause-level amendments, and a ~6K-token negotiation playbook. Three MSAs carry a Source Code Escrow clause with a deposit reference (the identifier benchmark above). All companies and people are fictional.

## Repository layout

```
backend/app/agents/     rag_chain · chat · query (multi-query, decomposition, rewrite) · verification · skills · prompts
backend/app/services/   loaders · chunking · store · retrieval (BM25, RRF, rerank, parents) · conversations · memory
backend/app/core/       config · llm (Anthropic SDK, FakeLLM) · embeddings · text
backend/app/api/        documents · ask (/ask, /compare) · chat (/chat, /sessions, memory)
backend/scripts/        seed · demo_matter (10-turn demo) · retrieval_benchmark
backend/tests/          unit · db · live
data/                   generator + generated contracts, amendments, playbook
```
