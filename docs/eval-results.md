# Evaluation results

Run on 2026-11-23 · release `dev` · model `claude-opus-5-5` · embeddings `text-embedding-3-small` · 30-question golden set (`data/eval/golden.json`).

## Retrieval

Each pipeline adds one stage to the one before it. Relevance is per clause.

| Pipeline | recall@1 | recall@3 | recall@5 | recall@10 | precision@5 | MRR | nDCG@5 |
|---|---|---|---|---|---|---|---|
| vector only | 65% | 83% | 87% | 93% | 19% | 0.76 | 0.78 |
| hybrid | 58% | 82% | 85% | 92% | 19% | 0.72 | 0.74 |
| hybrid + rerank | 85% | 93% | 100% | 100% | 22% | 0.93 | 0.94 |

### Recall@5 by question type

| Pipeline | amended | comparison | identifier | lookup | paraphrase |
|---|---|---|---|---|---|
| vector only | 100% | 67% | 100% | 83% | 83% |
| hybrid | 100% | 83% | 100% | 92% | 50% |
| hybrid + rerank | 100% | 100% | 100% | 100% | 100% |

### Misses at k=5 (best pipeline)

- none: every relevant clause is in the top 5

> **Not measured in this run:** answer quality, skill A/B. Run `python backend/scripts/run_eval.py` (needs Claude API credits, ~USD 3-5).

> The *full pipeline* row (with comparison decomposition) is missing too: decomposition needs an LLM call, and this run used `--no-llm`.
