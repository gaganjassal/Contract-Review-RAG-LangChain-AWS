# API reference

The ContractReview API is FastAPI ([`backend/app/api/`](../backend/app/api)). Back to the [README](../README.md#api).

- **Interactive docs:** http://localhost:8000/docs when the API runs locally.
- **Auth:** on AWS every call except `/health` needs a Cognito ID token (`Authorization: Bearer …`). Locally `AUTH_MODE=off` skips sign-in.
- **Who can call it:** reading contracts and asking questions needs any signed-in user; changing the library and starting evaluations needs the `contract-editors` group; a matter's chats, sessions and memory need membership of that matter. The rules are enforced by the API, not only by the UI ([concept 24](concepts.md#24-sign-in-contract-editors-and-matter-membership)).

## Endpoints

| Method | Path | Purpose | Who |
|---|---|---|---|
| `POST` | `/documents` | Upload a contract (v1) or amendment (v2+); optional form fields override the parsed header | editors |
| `GET` | `/documents` | List the library | signed in |
| `GET` | `/documents/{id}` | One contract's version history and every chunk | signed in |
| `DELETE` | `/documents/{id}` | Delete a contract | editors |
| `GET` | `/documents/{id}/clauses` | Clauses with every version's wording | signed in |
| `GET` | `/documents/{id}/file?version=n` | The original uploaded file | signed in |
| `POST` | `/ask` | Cited, verified answer; comparison questions are decomposed automatically | signed in |
| `POST` | `/compare` | Always decomposes; answers with a comparison table | signed in |
| `POST` | `/chat` | One chat turn as Server-Sent Events: `session`, `context`, `token`…, `memory`, `verified`, `done`. Send `matter_id` to start, `session_id` to continue | matter members (a new matter makes you its owner) |
| `POST` | `/sessions` | Create a chat session | matter members (a new matter makes you its owner) |
| `GET` | `/sessions/{id}` | A session's turns and the matter's memory files | matter members |
| `GET` | `/matters` | The matters you belong to | signed in |
| `GET` | `/matters/{matter_id}/members` | A matter's members | matter members |
| `POST` | `/matters/{matter_id}/members` | Add a member | matter owner |
| `DELETE` | `/matters/{matter_id}/members/{email}` | Remove a member | matter owner |
| `GET` | `/matters/{matter_id}/memory` | What the model has remembered about a matter | matter members |
| `POST` | `/eval/run` | Start an evaluation in the background (`retrieval`, `generation`, `skills`, `full`) | editors |
| `GET` | `/eval/runs` | Past evaluation runs | signed in |
| `GET` | `/eval/runs/{id}` | One run's results | signed in |
| `GET` | `/eval/golden` | The golden questions | signed in |
| `GET` | `/me` | The signed-in user and whether they're a contract editor | signed in |
| `GET` | `/health` | Database, providers, retrieval mode, reranker, playbook, PII redaction, tracing | anyone |

## Per-request overrides

`/ask`, `/compare` and `/chat` accept:

| Field | Values | Default from |
|---|---|---|
| `mode` | `vector` or `hybrid` | `RETRIEVAL_MODE` |
| `rerank` | `true` / `false` | `RERANKER` |
| `multi_query` | `true` / `false` | `MULTI_QUERY` |
| `parent` | `true` / `false` (expand to whole clauses) | `PARENT_EXPANSION` |
| `verify` | `true` / `false` (Chain-of-Verification) | `VERIFY_ANSWERS` |
| `k` | 1–20 excerpts | `RETRIEVAL_K` |
| filters | `contract_id`, `vendor` (spelling-insensitive), `doc_type` | none |

Examples are in the [README](../README.md#api).
