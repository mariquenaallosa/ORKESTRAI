import asyncio
import json

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import main


@pytest.mark.parametrize("upstream_status", [200, 503])
def test_ollama_copywriter(tmp_path, monkeypatch, upstream_status):
    monkeypatch.setenv("ORKESTRAI_PROVIDER", "ollama")
    monkeypatch.setattr(main, "RUNS_DIR", tmp_path)

    calls = []

    class Connection:
        def __init__(self, host, port, *, timeout):
            assert (host, port) == ("127.0.0.1", 11434)
            assert timeout > 0

        def request(self, method, path, *, body, headers):
            assert (method, path) == ("POST", "/api/generate")
            assert headers["Content-Type"] == "application/json"
            calls.append(json.loads(body))

        def getresponse(self):
            return self

        status = upstream_status

        def read(self):
            return b'{"response":"Un cafe para empezar.","done":true}'

        def close(self):
            pass

    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            catalog = await client.get("/agents")
            response = await client.post(
                "/agents/copywriter/runs", json={"brief": "Write a coffee ad"}
            )
            return catalog, response

    monkeypatch.setattr("http.client.HTTPConnection", Connection)
    catalog, response = asyncio.run(request())

    assert catalog.json() == [{"id": "copywriter", "provider": "ollama"}]
    assert calls == [
        {
            "model": "llama3.2:3b",
            "system": "You are a copywriter. Return only the requested draft.",
            "prompt": "Write a coffee ad",
            "stream": False,
        }
    ]
    if upstream_status == 200:
        assert response.status_code == 201
        run = response.json()
        assert run["provider"] == "ollama"
        assert run["draft"] == "Un cafe para empezar."
        assert json.loads((tmp_path / f"{run['run_id']}.json").read_text()) == {
            **run,
            "brief": "Write a coffee ad",
            "event": "agent.run.completed",
        }
    else:
        assert response.status_code == 502
        assert response.json() == {"detail": "Ollama could not generate a draft."}
        assert not list(tmp_path.iterdir())
