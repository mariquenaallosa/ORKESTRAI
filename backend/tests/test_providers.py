import asyncio
import json
from typing import ClassVar

import pytest

from app import main, providers
from tests.test_agent_admin import call


class FakeServer:
    """A local model server that answers by path instead of over the network."""

    requests: ClassVar[list[dict]] = []
    responses: ClassVar[dict[str, tuple[int, object]]] = {}

    def __init__(self, host, port, *, timeout):
        self.request_line = {"host": host, "port": port, "timeout": timeout}

    def request(self, method, path, *, body=None, headers=None):
        self.request_line.update(
            method=method,
            path=path,
            body=json.loads(body) if body else None,
            headers=headers,
        )
        FakeServer.requests.append(self.request_line)

    def getresponse(self):
        status, payload = FakeServer.responses[self.request_line["path"]]
        self.status = status
        self.payload = payload
        return self

    def read(self):
        return json.dumps(self.payload).encode()

    def close(self):
        pass


@pytest.fixture
def server(monkeypatch):
    FakeServer.requests = []
    FakeServer.responses = {}
    monkeypatch.setattr("http.client.HTTPConnection", FakeServer)
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    return FakeServer


def edit_profile(agent_id, **fields):
    profile = call("GET", f"/agent-profiles/{agent_id}").json()
    response = call("PUT", f"/agent-profiles/{agent_id}", {**profile, **fields})
    assert response.status_code == 200, response.text


def chat_reply(text, prompt_tokens=12, completion_tokens=5):
    return (
        200,
        {
            "choices": [{"message": {"role": "assistant", "content": text}}],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
            },
        },
    )


def test_an_openai_compatible_step_returns_text_and_saves_its_tokens(server):
    edit_profile("copywriter", provider="openai-compatible", model="local-model")
    server.responses["/v1/chat/completions"] = chat_reply("A local draft.")

    response = call("POST", "/workflows/copy-review/runs", {"brief": "Coffee ad."})

    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "completed"
    assert run["provider"] == "mixed"
    copywriter, reviewer = run["steps"]
    assert copywriter["output"] == "A local draft."
    assert copywriter["usage"] == {"prompt_tokens": 12, "completion_tokens": 5}
    assert "usage" not in reviewer
    (request,) = server.requests
    assert (request["host"], request["port"]) == ("127.0.0.1", 1234)
    assert (request["method"], request["path"]) == ("POST", "/v1/chat/completions")
    assert request["headers"] == {"Content-Type": "application/json"}
    body = request["body"]
    assert body["model"] == "local-model"
    assert body["stream"] is False
    assert [message["role"] for message in body["messages"]] == ["system", "user"]
    assert body["messages"][0]["content"].startswith("You are a copywriter.")
    assert body["messages"][1]["content"] == "Coffee ad."
    stored = call("GET", f"/workflows/copy-review/runs/{run['run_id']}").json()
    assert stored["steps"][0]["usage"] == {"prompt_tokens": 12, "completion_tokens": 5}


def test_ollama_reports_its_token_counts(server):
    edit_profile("reviewer", provider="ollama")
    server.responses["/api/generate"] = (
        200,
        {"response": "Fine.", "prompt_eval_count": 30, "eval_count": 4},
    )

    run = call("POST", "/workflows/copy-review/runs", {"brief": "Coffee ad."}).json()

    assert run["steps"][1]["output"] == "Fine."
    assert run["steps"][1]["usage"] == {"prompt_tokens": 30, "completion_tokens": 4}


def test_a_provider_without_token_counts_saves_no_usage(server):
    edit_profile("reviewer", provider="openai-compatible", model="local-model")
    server.responses["/v1/chat/completions"] = (
        200,
        {"choices": [{"message": {"content": "Fine."}}]},
    )

    run = call("POST", "/workflows/copy-review/runs", {"brief": "Coffee ad."}).json()

    assert run["status"] == "completed"
    assert "usage" not in run["steps"][1]


@pytest.mark.parametrize(
    "payload",
    [
        {"choices": []},
        {"choices": [{"message": {"content": "  "}}]},
        {"error": "model not loaded"},
    ],
)
def test_an_unusable_openai_compatible_reply_fails_the_step(server, payload):
    edit_profile("copywriter", provider="openai-compatible", model="local-model")
    server.responses["/v1/chat/completions"] = (200, payload)

    response = call("POST", "/workflows/copy-review/runs", {"brief": "Coffee ad."})

    assert response.status_code == 502
    assert [step["status"] for step in response.json()["steps"]] == [
        "failed",
        "skipped",
    ]


def test_the_ollama_url_can_point_to_another_loopback_port(server, monkeypatch):
    monkeypatch.setenv("ORKESTRAI_OLLAMA_URL", "http://localhost:11500")
    edit_profile("reviewer", provider="ollama")
    server.responses["/api/generate"] = (200, {"response": "Fine."})

    call("POST", "/workflows/copy-review/runs", {"brief": "Coffee ad."})

    assert [(r["host"], r["port"]) for r in server.requests] == [("localhost", 11500)]


NOT_LOOPBACK = [
    "http://example.com:1234",
    "http://10.0.0.5:1234",
    "https://127.0.0.1:1234",
    "http://127.0.0.1",
    "http://127.0.0.1:1234/v1",
    "http://user:secret@127.0.0.1:1234",
    "http://127.0.0.1:1234?x=1",
    "http://127.0.0.1:notaport",
    "127.0.0.1:1234",
]


@pytest.mark.parametrize("url", NOT_LOOPBACK)
def test_a_base_url_that_is_not_loopback_is_refused(server, monkeypatch, url):
    monkeypatch.setenv("ORKESTRAI_OPENAI_COMPATIBLE_URL", url)
    message = (
        "ORKESTRAI_OPENAI_COMPATIBLE_URL must be a loopback http URL with a port, "
        "such as http://127.0.0.1:1234."
    )

    response = call("GET", "/providers/openai-compatible/models")
    assert response.status_code == 422
    assert response.json() == {"detail": message}

    async def start():
        async with main.app.router.lifespan_context(main.app):
            pass

    with pytest.raises(providers.ProviderNotConfigured) as error:
        asyncio.run(start())
    assert str(error.value) == message

    edit_profile("copywriter", provider="openai-compatible", model="local-model")
    run = call("POST", "/workflows/copy-review/runs", {"brief": "Coffee ad."})
    assert run.status_code == 502
    assert server.requests == []


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:1234", "http://localhost:1234/", "http://[::1]:1234"]
)
def test_loopback_base_urls_are_accepted(server, monkeypatch, url):
    monkeypatch.setenv("ORKESTRAI_OPENAI_COMPATIBLE_URL", url)
    server.responses["/v1/models"] = (200, {"data": [{"id": "local-model"}]})

    response = call("GET", "/providers/openai-compatible/models")

    assert response.status_code == 200
    assert response.json() == {"models": ["local-model"]}


def test_lists_the_providers_and_their_models(server):
    server.responses["/api/tags"] = (
        200,
        {"models": [{"name": "llama3.2:3b"}, {"name": "qwen2.5:7b"}]},
    )
    server.responses["/v1/models"] = (200, {"data": [{"id": "local-model"}]})

    assert call("GET", "/providers").json() == [
        {"id": "simulated", "base_url": None},
        {"id": "ollama", "base_url": "http://127.0.0.1:11434"},
        {"id": "openai-compatible", "base_url": "http://127.0.0.1:1234"},
    ]
    assert call("GET", "/providers/simulated/models").json() == {"models": []}
    assert call("GET", "/providers/ollama/models").json() == {
        "models": ["llama3.2:3b", "qwen2.5:7b"]
    }
    assert call("GET", "/providers/openai-compatible/models").json() == {
        "models": ["local-model"]
    }
    assert [(r["method"], r["path"]) for r in server.requests] == [
        ("GET", "/api/tags"),
        ("GET", "/v1/models"),
    ]


def test_an_unknown_provider_has_no_models(server):
    response = call("GET", "/providers/openai/models")

    assert response.status_code == 404
    assert response.json() == {"detail": "Provider not found."}


def test_an_unreachable_provider_reports_a_bad_gateway(server):
    server.responses["/api/tags"] = (503, {})

    response = call("GET", "/providers/ollama/models")

    assert response.status_code == 502
    assert response.json() == {"detail": "The ollama server did not list its models."}


def test_an_openai_compatible_agent_needs_a_model(server):
    profile = call("GET", "/agent-profiles/copywriter").json()

    response = call(
        "PUT",
        "/agent-profiles/copywriter",
        {**profile, "provider": "openai-compatible", "model": None},
    )

    assert response.status_code == 422
    assert "An openai-compatible agent needs a model." in response.text
