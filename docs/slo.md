# Service level objectives

Targets for a pilot with one legal team, and where the application stands against them today.
The status comes from the offline load test ([`load-results.md`](load-results.md), 2026-11-28):
real retrieval, cross-encoder reranking, PII redaction and Postgres, with a **scripted model**. So
it measures the application's own work per request; Claude's response time comes on top and is
not part of these figures.

## Objectives

| # | Objective | Target | Status (offline load test, one API process) |
|---|---|---|---|
| 1 | Requests that succeed (no 5xx, no in-band chat error) | ≥ 99% over 30 days | **Met**: 0 failures in 412 requests, 1 to 20 concurrent users |
| 2 | Library reads (`GET /documents`, `/documents/{id}/clauses`) | p95 < 500 ms | **Met up to 10 users** (p95 ≤ 370 ms); 920 ms at 20 users |
| 3 | Application overhead per question (`/ask`, `/compare`), excluding the model | p95 < 2 s | **Met for 1 user** (1.1 s); missed at 5 users (3.3 s), 10 (5.6 s), 20 (16 s) |
| 4 | First chat token, excluding the model's own first-token time | p95 < 2 s | **Met for 1 user** (1.0 s); missed from 5 users (3.4 s) |
| 5 | Answer quality on the golden set | accuracy ≥ 95%, faithfulness ≥ 95% | **Met**: 97% and 99% ([`eval-results.md`](eval-results.md)) |
| 6 | Model cost per question | ≤ USD 0.10 | **Met**: about USD 0.05 (all-Opus eval run) |

## What the load test showed

- **One API process saturates at about 2.5 questions a second.** Throughput rose from 0.4 to
  2.5 requests/s between 1 and 10 users, then fell to 2.2 at 20 users while latency tripled.
- **The work is CPU-bound.** With the model scripted, the API process used 4.4 to 4.6 of the
  machine's 8 cores at 10 to 20 users. The CPU-heavy stages per question are the cross-encoder
  reranker (every candidate clause) and spaCy-based PII detection.
- **Nothing failed under load.** Requests queued and slowed down, but none errored or timed out.
- **The deployed task is smaller than this PC.** An ECS task has 1 vCPU, so it will saturate at a
  lower user count than measured here; the service autoscales from 1 to 2 tasks on CPU.

## To meet objectives 3 and 4 at 5+ concurrent users

1. Profile one `/ask` under load to split the time between reranking, PII detection, BM25 and
   the database.
2. Replace the PyTorch cross-encoder with the ONNX one (already planned: smaller image, faster
   CPU inference), then re-run this load test.
3. Rerank fewer candidates when the fused list is long, if the retrieval benchmark allows it.
4. Run more API processes per task, or more tasks, sized from the per-process throughput above.

## Live chat runs (real Claude)

These used real models and back objectives 5 and 6 for chat, not only single questions:

- **Fact-checking in conversation:** a live 10-turn matter chat with every task on Claude Opus
  5.5. Chain-of-Verification flagged 2 of 77 claims, both genuine errors, so it catches real
  mistakes without flooding the lawyer with false alarms.
- **Cost of long chats:** a live 4-turn chat read the whole earlier conversation from the prompt
  cache on every turn (13,071 → 15,607 tokens at a twentieth of the input price) and wrote only
  each turn's new part (1,213–1,800 tokens).

## Not measured yet

- **End-to-end latency with Claude** (model time on top of the overhead above), on the deployed
  stack. `load_test.py --host <api>` with `LOAD_TOKEN` set runs the same mix against it; it costs
  about USD 0.05 per question.
- **Real usage** (requests per day, peak concurrency) from a pilot.
