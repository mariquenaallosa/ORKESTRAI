"""Model providers: local servers that turn a prompt into text.

The simulated provider is not here: each workflow step keeps its own canned
output for it. Every provider talks to a loopback address only, so prompts and
project data never leave the machine.
"""

import http.client
import ipaddress
import json
import os
from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import urlsplit

from pydantic import BaseModel

SIMULATED: Literal["simulated"] = "simulated"
OLLAMA: Literal["ollama"] = "ollama"
OPENAI_COMPATIBLE: Literal["openai-compatible"] = "openai-compatible"
# The model used when an Ollama agent profile does not name one.
OLLAMA_MODEL = "llama3.2:3b"
LOOPBACK_NAMES = frozenset({"localhost"})
LIST_MODELS_TIMEOUT_SECONDS = 10


class ProviderError(Exception):
    """A provider call failed: the server was unreachable or its reply unusable."""


class OllamaError(ProviderError):
    pass


class ProviderNotConfigured(ProviderError):
    """A provider's base URL is not a loopback http URL."""


class TokenUsage(BaseModel):
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


@dataclass(frozen=True)
class Completion:
    text: str
    usage: TokenUsage | None = None


@dataclass(frozen=True)
class Endpoint:
    host: str
    port: int


def is_loopback(host: str) -> bool:
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def loopback_endpoint(url: str, variable: str) -> Endpoint:
    """Parse a base URL, accepting only http on a loopback host with a port."""
    error = ProviderNotConfigured(
        f"{variable} must be a loopback http URL with a port, "
        f"such as http://127.0.0.1:1234."
    )
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise error from exc
    if (
        parts.scheme != "http"
        or parts.hostname is None
        or not is_loopback(parts.hostname)
        or port is None
        or parts.username is not None
        or parts.password is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise error
    return Endpoint(host=parts.hostname, port=port)


def positive_int(value: object) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


def usage_of(prompt_tokens: object, completion_tokens: object) -> TokenUsage | None:
    usage = TokenUsage(
        prompt_tokens=positive_int(prompt_tokens),
        completion_tokens=positive_int(completion_tokens),
    )
    if usage.prompt_tokens is None and usage.completion_tokens is None:
        return None
    return usage


class ModelProvider(Protocol):
    id: str
    url_variable: str
    default_url: str
    error: type[ProviderError]

    def complete(
        self, *, system: str, prompt: str, model: str | None, timeout: float
    ) -> Completion: ...

    def list_models(self, *, timeout: float) -> list[str]: ...


class HttpProvider:
    id: str
    url_variable: str
    default_url: str
    error: type[ProviderError] = ProviderError

    def base_url(self) -> str:
        return os.environ.get(self.url_variable) or self.default_url

    def endpoint(self) -> Endpoint:
        return loopback_endpoint(self.base_url(), self.url_variable)

    def request(
        self, method: str, path: str, *, timeout: float, body: object = None
    ) -> object:
        endpoint = self.endpoint()
        # A fixed loopback target bypasses proxy settings and cannot follow
        # redirects.
        connection = http.client.HTTPConnection(
            endpoint.host, endpoint.port, timeout=timeout
        )
        try:
            if body is None:
                connection.request(method, path, body=None, headers={})
            else:
                connection.request(
                    method,
                    path,
                    body=json.dumps(body),
                    headers={"Content-Type": "application/json"},
                )
            response = connection.getresponse()
            if response.status != 200:
                raise self.error
            return json.loads(response.read())
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise self.error from exc
        finally:
            connection.close()


class OllamaProvider(HttpProvider):
    id = OLLAMA
    url_variable = "ORKESTRAI_OLLAMA_URL"
    default_url = "http://127.0.0.1:11434"
    error = OllamaError

    def complete(
        self, *, system: str, prompt: str, model: str | None, timeout: float
    ) -> Completion:
        result = self.request(
            "POST",
            "/api/generate",
            timeout=timeout,
            body={
                "model": model or OLLAMA_MODEL,
                "system": system,
                "prompt": prompt,
                "stream": False,
            },
        )
        if not isinstance(result, dict):
            raise OllamaError
        text = result.get("response")
        if not isinstance(text, str) or not text.strip():
            raise OllamaError
        return Completion(
            text=text.strip(),
            usage=usage_of(result.get("prompt_eval_count"), result.get("eval_count")),
        )

    def list_models(self, *, timeout: float) -> list[str]:
        result = self.request("GET", "/api/tags", timeout=timeout)
        models = result.get("models") if isinstance(result, dict) else None
        if not isinstance(models, list):
            raise OllamaError
        return [
            model["name"]
            for model in models
            if isinstance(model, dict) and isinstance(model.get("name"), str)
        ]


class OpenAICompatibleProvider(HttpProvider):
    """A local server with an OpenAI-style chat API, such as LM Studio."""

    id = OPENAI_COMPATIBLE
    url_variable = "ORKESTRAI_OPENAI_COMPATIBLE_URL"
    default_url = "http://127.0.0.1:1234"

    def complete(
        self, *, system: str, prompt: str, model: str | None, timeout: float
    ) -> Completion:
        if model is None:
            raise ProviderError
        result = self.request(
            "POST",
            "/v1/chat/completions",
            timeout=timeout,
            body={
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "stream": False,
            },
        )
        try:
            text = result["choices"][0]["message"]["content"]  # type: ignore[index]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError from exc
        if not isinstance(text, str) or not text.strip():
            raise ProviderError
        usage = result.get("usage") if isinstance(result, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        return Completion(
            text=text.strip(),
            usage=usage_of(usage.get("prompt_tokens"), usage.get("completion_tokens")),
        )

    def list_models(self, *, timeout: float) -> list[str]:
        result = self.request("GET", "/v1/models", timeout=timeout)
        models = result.get("data") if isinstance(result, dict) else None
        if not isinstance(models, list):
            raise ProviderError
        return [
            model["id"]
            for model in models
            if isinstance(model, dict) and isinstance(model.get("id"), str)
        ]


MODEL_PROVIDERS: dict[str, ModelProvider] = {
    provider.id: provider for provider in (OllamaProvider(), OpenAICompatibleProvider())
}
PROVIDER_IDS = (SIMULATED, *MODEL_PROVIDERS)


def get_provider(provider_id: str) -> ModelProvider:
    try:
        return MODEL_PROVIDERS[provider_id]
    except KeyError as exc:
        raise ProviderError(f"Unknown provider: {provider_id}.") from exc


def check_configuration() -> None:
    """Raise ProviderNotConfigured when a provider's base URL is not loopback."""
    for provider in MODEL_PROVIDERS.values():
        loopback_endpoint(provider.base_url(), provider.url_variable)
