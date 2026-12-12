import json
from pathlib import Path

from fastapi import FastAPI, HTTPException

from app.agents import registered_agents
from app.copywriter import COPYWRITER_ID, CopywriterBrief, CopywriterRun
from app.ollama import OllamaError

app = FastAPI(title="ORKESTRAI", version="0.1.0a0")
RUNS_DIR = Path(__file__).resolve().parents[1] / "data" / "runs"


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/agents")
async def list_agents() -> list[dict[str, str]]:
    return [
        {"id": agent_id, "provider": agent.provider}
        for agent_id, agent in registered_agents().items()
    ]


@app.post(f"/agents/{COPYWRITER_ID}/runs", status_code=201)
async def create_copywriter_run(request: CopywriterBrief) -> CopywriterRun:
    try:
        run = await registered_agents()[COPYWRITER_ID].run(request.brief)
    except OllamaError as exc:
        raise HTTPException(
            status_code=502, detail="Ollama could not generate a draft."
        ) from exc
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    artifact = {
        **run.model_dump(mode="json"),
        "brief": request.brief,
        "event": "agent.run.completed",
    }
    with (RUNS_DIR / f"{run.run_id}.json").open("x", encoding="utf-8") as file:
        json.dump(artifact, file, ensure_ascii=False)
    return run
