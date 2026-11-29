# Load test results

Run 2026-11-28 at `dbb592b` plus this branch's load-test changes, with `backend/scripts/load_test.py`, offline server: real retrieval, reranker and PII redaction; scripted model. Machine: 8 logical CPUs, 16 GB RAM, Windows 11, one API process (as one ECS task runs).

Latency in milliseconds (p50 / p95 / p99). The model is scripted, so these are the application's own costs - retrieval, reranking, PII redaction, the database and streaming - not Claude's response time.

## 1 concurrent users (60 s)

23 requests, 0 failed, 0.4 requests/s; API server CPU avg 64% (p95 222%) of one core.

| Endpoint | Requests | Failed | p50 | p95 | p99 |
|---|---|---|---|---|---|
| `POST /ask` | 14 | 0 | 980 | 1100 | 1100 |
| `POST /compare` | 2 | 0 | 1000 | 1000 | 1000 |
| `POST /chat` | 1 | 0 | 1000 | 1000 | 1000 |
| `POST /chat (first token)` | 1 | 0 | 970 | 970 | 970 |
| `GET /documents` | 3 | 0 | 44 | 49 | 49 |
| `GET /documents/{id}/clauses` | 2 | 0 | 81 | 81 | 81 |

## 5 concurrent users (60 s)

95 requests, 0 failed, 1.64 requests/s; API server CPU avg 300% (p95 532%) of one core.

| Endpoint | Requests | Failed | p50 | p95 | p99 |
|---|---|---|---|---|---|
| `POST /ask` | 55 | 0 | 1800 | 3300 | 3600 |
| `POST /compare` | 9 | 0 | 2000 | 3200 | 3200 |
| `POST /chat` | 4 | 0 | 3100 | 3500 | 3500 |
| `POST /chat (first token)` | 4 | 0 | 3100 | 3400 | 3400 |
| `GET /documents` | 14 | 0 | 93 | 170 | 170 |
| `GET /documents/{id}/clauses` | 9 | 0 | 150 | 330 | 330 |

## 10 concurrent users (60 s)

150 requests, 0 failed, 2.49 requests/s; API server CPU avg 441% (p95 583%) of one core.

| Endpoint | Requests | Failed | p50 | p95 | p99 |
|---|---|---|---|---|---|
| `POST /ask` | 72 | 0 | 3800 | 5600 | 6200 |
| `POST /compare` | 16 | 0 | 3900 | 5500 | 5500 |
| `POST /chat` | 3 | 0 | 2500 | 6100 | 6100 |
| `POST /chat (first token)` | 3 | 0 | 2500 | 6000 | 6000 |
| `GET /documents` | 33 | 0 | 150 | 280 | 320 |
| `GET /documents/{id}/clauses` | 23 | 0 | 300 | 370 | 400 |

## 20 concurrent users (60 s)

144 requests, 0 failed, 2.18 requests/s; API server CPU avg 458% (p95 632%) of one core.

| Endpoint | Requests | Failed | p50 | p95 | p99 |
|---|---|---|---|---|---|
| `POST /ask` | 68 | 0 | 11000 | 16000 | 17000 |
| `POST /compare` | 20 | 0 | 12000 | 16000 | 16000 |
| `POST /chat` | 6 | 0 | 13000 | 14000 | 14000 |
| `POST /chat (first token)` | 6 | 0 | 12000 | 14000 | 14000 |
| `GET /documents` | 32 | 0 | 290 | 470 | 650 |
| `GET /documents/{id}/clauses` | 12 | 0 | 670 | 920 | 920 |
