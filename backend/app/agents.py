import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.copywriter import (
    COPYWRITER_ID,
    OLLAMA_PROVIDER,
    SIMULATED_PROVIDER,
    CopywriterRun,
    run_copywriter,
    run_ollama_copywriter,
)


@dataclass(frozen=True)
class RegisteredAgent:
    provider: str
    run: Callable[[str], Awaitable[CopywriterRun]]


AGENTS = {
    COPYWRITER_ID: RegisteredAgent(provider=SIMULATED_PROVIDER, run=run_copywriter),
}


def registered_agents() -> dict[str, RegisteredAgent]:
    if os.environ.get("ORKESTRAI_PROVIDER") == OLLAMA_PROVIDER:
        return {
            COPYWRITER_ID: RegisteredAgent(
                provider=OLLAMA_PROVIDER, run=run_ollama_copywriter
            ),
        }
    return AGENTS
