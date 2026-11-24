# Evaluation results

Run on 2026-11-23 · release `dev` · model `claude-opus-5-5` · embeddings `text-embedding-3-small` · 30-question golden set (`data/eval/golden.json`).

## Retrieval

Each pipeline adds one stage to the one before it. Relevance is per clause.

| Pipeline | recall@1 | recall@3 | recall@5 | recall@10 | precision@5 | MRR | nDCG@5 |
|---|---|---|---|---|---|---|---|
| vector only | 65% | 83% | 87% | 93% | 19% | 0.76 | 0.78 |
| hybrid | 58% | 82% | 85% | 92% | 19% | 0.72 | 0.74 |
| hybrid + rerank | 85% | 93% | 100% | 100% | 22% | 0.93 | 0.94 |
| full pipeline | 85% | 93% | 100% | 100% | 22% | 0.93 | 0.95 |

### Recall@5 by question type

| Pipeline | amended | comparison | identifier | lookup | paraphrase |
|---|---|---|---|---|---|
| vector only | 100% | 67% | 100% | 83% | 83% |
| hybrid | 100% | 83% | 100% | 92% | 50% |
| hybrid + rerank | 100% | 100% | 100% | 100% | 100% |
| full pipeline | 100% | 100% | 100% | 100% | 100% |

### Misses at k=5 (best pipeline)

- none: every relevant clause is in the top 5

## Answer quality (full pipeline, with verification)

| Accuracy | Faithfulness | Relevancy (1-5) | Cites a relevant clause | Refused | Revised by CoVe |
|---|---|---|---|---|---|
| 97% | 99% | 3.97 | 97% | 3% | 10% |

- **Accuracy**: every expected fact appears verbatim in the answer (strict: "USD 3.5 million" for "USD 3,500,000" counts as wrong).
- **Faithfulness**: share of the draft's claims that the cited excerpts support (from Chain-of-Verification).
- **Relevancy**: LLM judge, does the answer address the question.

| Question type | Accuracy | n |
|---|---|---|
| amended | 100% | 6 |
| comparison | 100% | 3 |
| identifier | 100% | 3 |
| lookup | 100% | 12 |
| paraphrase | 83% | 6 |

### Answers marked incorrect

- **P4** expected ['60 days']: I can't answer that from the contracts in the library. No clause I retrieved covers this question.

Tokens (answers + verification): input 35,071, cache read 304,790, output 20,288.

## Skill packs: routed pack vs generic prompt

Reference-based LLM judge, 1-5, same retrieval for both arms.

| Skill | Questions | With skill pack | Generic | Gain |
|---|---|---|---|---|
| EMPLOYMENT | 4 | 5.00 | 4.00 | +1.00 |
| MSA | 22 | 3.91 | 3.73 | +0.18 |
| NDA | 3 | 3.67 | 4.00 | -0.33 |

### Meta-prompt optimisation round: NDA

Average score 3.67 → 4.67 on its 3 questions. Every answer was correct and well cited but lost points for padding with clauses that were not asked about. The new rules require a direct, cited answer first and allow only one brief risk note. The full-review checklist is kept but only applies when a review is requested. The term vs. survival distinction is kept because it was accurate and useful.

| Old rules | New rules |
|---|---|
| State how long confidentiality obligations last after termination, and whether trade secrets are protected indefinitely. | Answer the exact question first in one or two sentences, citing the contract ID and clause number for every fact. |
| List the standard exclusions and flag any that are missing. | Distinguish the agreement term from the post-termination survival period of confidentiality obligations, and note whether trade secrets are protected indefinitely, but only report whichever the question asks about. |
| Check for a return-or-destroy obligation and its deadline. | For comparison questions, give each contract's value with its citation, then state the result directly (longer, shorter, or equal). |
| Compare governing law with the playbook's preferred jurisdiction. | Add at most one short playbook risk note when relevant; do not volunteer unrelated clauses such as exclusions, return-or-destroy, governing law, versions or related agreements unless asked. |
|  | When asked for a full review, list the standard exclusions and flag any that are missing, check the return-or-destroy obligation and its deadline, and compare governing law with the playbook's preferred jurisdiction. |

The new rules are a *proposal*: they are recorded here, not applied to the code automatically. Adopt them only if a re-run on fresh questions confirms the gain.

## Claude token usage

271 calls, 1,284,370 tokens (cap 2,000,000), estimated USD 2.93 at list prices. The Anthropic Console shows the billed amount.

| Stage | Calls | Input | Cache read | Cache write | Output | Est. USD |
|---|---|---|---|---|---|---|
| retrieval | 3 | 1,536 | 0 | 0 | 263 | 0.01 |
| generation | 131 | 127,226 | 304,790 | 10,510 | 41,477 | 1.45 |
| skills | 137 | 113,368 | 641,110 | 0 | 44,090 | 1.46 |

| Task | Calls | Tokens | Est. USD |
|---|---|---|---|
| answer | 91 | 1,098,766 | 1.69 |
| judge_answer | 61 | 55,491 | 0.32 |
| verify_claims | 29 | 53,341 | 0.36 |
| extract_claims | 29 | 31,128 | 0.26 |
| judge_relevancy | 30 | 24,314 | 0.15 |
| decompose | 13 | 7,786 | 0.05 |
| revise | 3 | 6,860 | 0.06 |
| classify_skill | 14 | 5,509 | 0.03 |
| optimize_skill | 1 | 1,175 | 0.01 |
