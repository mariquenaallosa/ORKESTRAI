import json
from pathlib import Path

from fastapi import FastAPI

from app.copywriter import CopywriterBrief, CopywriterRun, run_copywriter

app = FastAPI(title="ORKESTRAI", version="0.1.0a0")
RUNS_DIR = Path(__file__).resolve().parents[1] / "data" / "runs"


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/agents/copywriter/runs", status_code=201)
async def create_copywriter_run(request: CopywriterBrief) -> CopywriterRun:
    run = run_copywriter(request.brief)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    artifact = {
        **run.model_dump(mode="json"),
        "brief": request.brief,
        "event": "agent.run.completed",
    }
    with (RUNS_DIR / f"{run.run_id}.json").open("x", encoding="utf-8") as file:
        json.dump(artifact, file, ensure_ascii=False)
    return run
