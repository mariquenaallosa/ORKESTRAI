from app.providers import OLLAMA, OLLAMA_MODEL, OllamaError, get_provider

__all__ = ["OLLAMA_MODEL", "OllamaError", "generate_draft"]

OLLAMA_TIMEOUT_SECONDS = 90


def generate_draft(
    brief: str,
    *,
    system: str = "You are a copywriter. Return only the requested draft.",
    model: str | None = None,
    timeout: float = OLLAMA_TIMEOUT_SECONDS,
) -> str:
    return (
        get_provider(OLLAMA)
        .complete(system=system, prompt=brief, model=model, timeout=timeout)
        .text
    )
