"""Load test: lawyers using the API, with a realistic mix of requests.

Run it with `scripts/load_test.py` (starts the offline server and steps the user count), or by
hand against any API:

    locust -f backend/loadtest/locustfile.py --host http://127.0.0.1:8765

Questions come from the golden evaluation set, so every request is one a real user might ask.
Set LOAD_TOKEN to send `Authorization: Bearer <token>` (a deployed stack needs a Cognito ID token).

Mix per simulated user (task weights):
  /ask 12 · /compare 4 · library reads (list + one contract's clauses) 3 · /chat (streamed) 1
"""

from __future__ import annotations

import json
import os
import random
import time
import uuid
from pathlib import Path

from locust import HttpUser, between, events, task

GOLDEN = Path(__file__).resolve().parents[2] / "data" / "eval" / "golden.json"
QUESTIONS = [q["question"] for q in json.loads(GOLDEN.read_text(encoding="utf-8"))]
COMPARISONS = [
    "Compare the limitation of liability of Blue Harbor Logistics LLC and Copperline Hardware "
    "Supply Inc.",
    "Compare the indemnity caps of Northwind and Skylark",
    "Which NDA lasts longer, Skylark's or Copperline's?",
]


class Lawyer(HttpUser):
    wait_time = between(1, 3)  # reading time between requests

    def on_start(self) -> None:
        token = os.environ.get("LOAD_TOKEN")
        if token:
            self.client.headers["Authorization"] = f"Bearer {token}"
        docs = self.client.get("/documents", name="GET /documents").json()
        self.contract_ids = [d["contract_id"] for d in docs] or ["MSA-SKYLARK-001"]
        self.matter = f"load-{uuid.uuid4().hex[:8]}"

    @task(12)
    def ask(self) -> None:
        self._post_json("/ask", {"question": random.choice(QUESTIONS)}, "POST /ask")

    @task(4)
    def compare(self) -> None:
        self._post_json("/compare", {"question": random.choice(COMPARISONS)}, "POST /compare")

    @task(3)
    def browse_library(self) -> None:
        self.client.get("/documents", name="GET /documents")
        cid = random.choice(self.contract_ids)
        self.client.get(f"/documents/{cid}/clauses", name="GET /documents/{id}/clauses")

    @task(1)
    def chat(self) -> None:
        """One streamed chat turn. Reports the whole turn as `POST /chat` and the wait for
        the first answer token as `POST /chat (first token)`."""
        body = {"matter_id": self.matter, "question": random.choice(QUESTIONS)}
        start = time.perf_counter()
        first_token = None
        with self.client.post(
            "/chat", json=body, name="POST /chat", stream=True, catch_response=True
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}")
                return
            event = None
            for line in resp.iter_lines(decode_unicode=True):
                if line.startswith("event:"):
                    event = line.split(":", 1)[1].strip()
                    if event == "token" and first_token is None:
                        first_token = time.perf_counter() - start
                    elif event == "error":
                        resp.failure("chat turn reported an error event")
                        return
                elif event == "done":
                    break
            # Locust stops the clock at the response headers; a chat turn ends with the stream.
            resp.request_meta["response_time"] = (time.perf_counter() - start) * 1000
            resp.success()
        if first_token is not None:
            events.request.fire(
                request_type="SSE",
                name="POST /chat (first token)",
                response_time=first_token * 1000,
                response_length=0,
                exception=None,
                context={},
            )

    def _post_json(self, path: str, body: dict, name: str) -> None:
        with self.client.post(path, json=body, name=name, catch_response=True) as resp:
            if resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}")
            elif not resp.json().get("citations") and not resp.json().get("refused"):
                resp.failure("answer has neither citations nor a refusal")
