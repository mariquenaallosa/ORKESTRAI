import asyncio
import json

from httpx2 import ASGITransport, AsyncClient

from app import main

URL = "/agents/copywriter/runs"


def post_run(brief: str):
    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            return await client.post(URL, json={"brief": brief})

    return asyncio.run(request())


def test_copywriter_saves_a_simulated_draft(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "RUNS_DIR", tmp_path)

    response = post_run("  Launch a coffee subscription.  ")

    assert response.status_code == 201
    run = response.json()
    assert run["agent"] == "copywriter"
    assert run["provider"] == "simulated"
    assert run["draft"] == "Sample draft (not AI-generated)."
    artifact = tmp_path / f"{run['run_id']}.json"
    assert json.loads(artifact.read_text(encoding="utf-8")) == {
        **run,
        "brief": "Launch a coffee subscription.",
        "event": "agent.run.completed",
    }
    assert list(tmp_path.iterdir()) == [artifact]


def test_copywriter_rejects_a_blank_brief_without_saving(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "RUNS_DIR", tmp_path)

    response = post_run("  ")

    assert response.status_code == 422
    assert list(tmp_path.iterdir()) == []
