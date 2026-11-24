"""The eval runner and /eval API end to end, offline (hashing embeddings, scripted LLM)."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from app.core.embeddings import HashingEmbeddings
from app.core.llm import FakeLLM
from app.eval import runner
from app.main import create_app
from tests.conftest import DATA, TEST_DIM, make_settings

pytestmark = pytest.mark.db

GOLDEN = json.loads((DATA / "eval" / "golden.json").read_text(encoding="utf-8"))


def _answer_with_expected(system, user):
    """A perfect fake: answers each golden question with its expected facts, citing doc 1."""
    for q in GOLDEN:
        if q["question"] in user:
            return " and ".join(q["expected"]) + " [doc 1]."
    return "NOT_IN_CONTEXT"


@pytest.fixture
def client(store, database_url):
    llm = FakeLLM(
        responder=_answer_with_expected,
        json_responders={
            "judge_relevancy": lambda s, u: {"score": 5, "reason": "on point"},
            "judge_answer": lambda s, u: {"score": 4, "reason": "correct, a bit long"},
            "optimize_skill": lambda s, u: {
                "rules": ["Quote the figure first."],
                "rationale": "lead with the answer",
            },
        },
    )
    app = create_app(make_settings(database_url), llm=llm, embeddings=HashingEmbeddings(TEST_DIM))
    with TestClient(app) as c:
        svc = c.app.state.services
        for p in sorted((DATA / "contracts").iterdir()):
            svc.ingestion.ingest_file(p.name, p.read_bytes())
        for p in sorted((DATA / "amendments").glob("*.md")):
            svc.ingestion.ingest_file(p.name, p.read_bytes())
        c.svc = svc
        yield c


def _wait(client, run_id, timeout=240):
    end = time.time() + timeout
    while time.time() < end:
        run = client.get(f"/eval/runs/{run_id}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.5)
    raise AssertionError("eval run did not finish")


def test_golden_set_shape():
    assert len(GOLDEN) == 30
    assert {q["category"] for q in GOLDEN} == {
        "lookup",
        "amended",
        "identifier",
        "paraphrase",
        "comparison",
    }
    assert all(q["relevant"] and q["expected"] for q in GOLDEN)


def test_retrieval_run_via_api(client):
    r = client.post("/eval/run", json={"kind": "retrieval"})
    assert r.status_code == 202
    run = _wait(client, r.json()["id"])
    assert run["status"] == "done", run.get("error")
    pipes = {p["name"]: p for p in run["results"]["retrieval"]["pipelines"]}
    # The reranker is off in tests, so only the pipelines that don't need it are reported.
    assert set(pipes) == {"vector only", "hybrid"}
    hybrid = pipes["hybrid"]["summary"]
    assert 0 < hybrid["recall@5"] <= 1 and 0 < hybrid["mrr"] <= 1
    assert set(pipes["hybrid"]["by_category"]) == {
        "lookup",
        "amended",
        "identifier",
        "paraphrase",
        "comparison",
    }
    listed = client.get("/eval/runs").json()
    assert listed[0]["id"] == run["id"] and "recall@5 hybrid" in listed[0]["summary"]


def test_only_one_run_at_a_time(client):
    first = client.post("/eval/run", json={"kind": "retrieval"})
    second = client.post("/eval/run", json={"kind": "retrieval"})
    assert second.status_code == 409
    _wait(client, first.json()["id"])


def test_generation_scores_a_perfect_fake_as_correct(client):
    out = runner.generation_eval(
        client.svc.pipeline, client.svc.llm, client.svc.system, GOLDEN[:6], workers=2
    )
    rows = {r["id"]: r for r in out["questions"]}
    retrieved = [r for r in rows.values() if not r["refused"]]
    assert retrieved and all(r["correct"] for r in retrieved)
    assert out["summary"]["relevancy"] == 5


def test_skills_ab_and_one_optimisation_round(client):
    out = runner.skills_eval(
        client.svc.pipeline, client.svc.llm, client.svc.system, GOLDEN[:8], workers=2
    )
    assert out["per_skill"]
    opt = out["optimization"]
    assert opt["new_rules"] == ["Quote the figure first."]
    assert opt["before_avg"] == 4 and opt["after_avg"] == 4


def test_correctness_is_strict():
    assert runner.correct("The cap is USD 3,500,000 [doc 1].", ["USD 3,500,000"])
    assert not runner.correct("The cap is USD 3.5 million.", ["USD 3,500,000"])
    assert not runner.correct("24 hours [doc 1]", ["24 hours", "48 hours"])


def test_token_cap_stops_a_run_and_keeps_finished_questions(client):
    from app.core.llm import Usage
    from app.core.usage import TokenMeter
    from app.eval.report import render_markdown

    llm = client.svc.llm
    fake = getattr(llm, "inner", llm)
    fake.usage_per_call = Usage(input_tokens=1000, output_tokens=100, calls=1)
    try:
        meter = TokenMeter(budget=20_000)
        out = runner.run(
            "generation", client.svc.pipeline, llm, client.svc.system, GOLDEN[:10], meter=meter
        )
    finally:
        fake.usage_per_call = Usage(calls=1)
    gen, tokens = out["generation"], out["tokens"]
    assert tokens["budget_reached"] and tokens["blocked_calls"] >= 1
    assert 0 < gen["answered"] < 10 and gen["answered"] + gen["skipped"] == 10
    # at most one call of overshoot with one worker
    assert tokens["total"]["tokens"] <= 20_000 + 1100
    assert tokens["by_stage"]["generation"]["calls"] == tokens["total"]["calls"]
    assert "stopped" in out["summary"]
    md = render_markdown(out, {})
    assert "Partial run" in md and "## Claude token usage" in md


def test_api_run_records_its_token_cap(client):
    r = client.post("/eval/run", json={"kind": "retrieval", "max_tokens": 12345})
    assert r.status_code == 202 and r.json()["max_tokens"] == 12345
    run = _wait(client, r.json()["id"])
    assert run["status"] == "done", run.get("error")
    assert run["results"]["tokens"]["budget"] == 12345
