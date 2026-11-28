"""/eval - run the evaluation suite and read past runs (the dashboard's data source)."""

from __future__ import annotations

import logging
import threading
import traceback
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import Services, get_services
from app.core.auth import Principal, current_user, require_editor
from app.core.usage import TokenMeter
from app.eval import runner

# Anyone signed in can read results; starting a run spends money, so only editors can.
router = APIRouter(prefix="/eval", tags=["eval"], dependencies=[Depends(current_user)])
log = logging.getLogger(__name__)
_lock = threading.Lock()

# Rough guide shown in the API docs and the dashboard. Every run also stops at its token cap
# and reports the tokens and estimated cost it actually used.
COST_HINT = {
    "retrieval": "embeddings + 3 small decomposition calls: well under USD 0.05",
    "generation": "~5 Claude calls per question x 30 (each ~5-15k tokens)",
    "skills": "~5 Claude calls per routed question",
    "full": "all of the above; capped by max_tokens (default EVAL_MAX_TOKENS)",
}


class RunRequest(BaseModel):
    kind: Literal["retrieval", "generation", "skills", "full"] = "retrieval"
    workers: int = Field(default=1, ge=1, le=8)
    # Hard cap on Claude tokens for this run; None = the server default, 0 = no cap.
    max_tokens: int | None = Field(default=None, ge=0)


def _execute(svc: Services, run_id: int, kind: str, workers: int, cap: int) -> None:
    try:
        golden = runner.load_golden(svc.settings.golden_path)
        meter = TokenMeter(budget=cap or None, label=f"eval-{run_id}")
        results = runner.run(
            kind, svc.pipeline, svc.llm, svc.system, golden, workers=workers, meter=meter
        )
        svc.evals.finish(run_id, results)
    except Exception as e:  # recorded on the run, visible in the dashboard
        log.exception("eval run %s failed", run_id)
        svc.evals.fail(run_id, f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=5)}")
    finally:
        _lock.release()


@router.post("/run", status_code=status.HTTP_202_ACCEPTED)
def start_run(
    req: RunRequest,
    svc: Services = Depends(get_services),
    _editor: Principal = Depends(require_editor),
) -> dict:
    """Start a run in the background. Poll GET /eval/runs/{id} until status is done."""
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "An evaluation run is already in progress")
    cap = svc.settings.eval_max_tokens if req.max_tokens is None else req.max_tokens
    try:
        run_id = svc.evals.start(
            req.kind,
            svc.settings.release,
            {"kind": req.kind, "workers": req.workers, "max_tokens": cap},
        )
    except Exception:
        _lock.release()
        raise
    threading.Thread(
        target=_execute, args=(svc, run_id, req.kind, req.workers, cap), daemon=True
    ).start()
    return {
        "id": run_id,
        "status": "running",
        "max_tokens": cap,
        "cost": COST_HINT[req.kind],
    }


@router.get("/runs")
def list_runs(svc: Services = Depends(get_services)) -> list[dict]:
    return svc.evals.list()


@router.get("/runs/{run_id}")
def get_run(run_id: int, svc: Services = Depends(get_services)) -> dict:
    run = svc.evals.get(run_id)
    if run is None:
        raise HTTPException(404, f"Unknown run {run_id}")
    return run


@router.get("/golden")
def golden(svc: Services = Depends(get_services)) -> dict:
    return {"questions": runner.load_golden(svc.settings.golden_path), "cost": COST_HINT}
