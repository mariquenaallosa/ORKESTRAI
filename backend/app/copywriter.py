import asyncio
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, StringConstraints

from app.ollama import generate_draft

COPYWRITER_ID: Literal["copywriter"] = "copywriter"
SIMULATED_PROVIDER: Literal["simulated"] = "simulated"
OLLAMA_PROVIDER: Literal["ollama"] = "ollama"


class CopywriterBrief(BaseModel):
    brief: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CopywriterRun(BaseModel):
    run_id: UUID
    agent: Literal["copywriter"] = COPYWRITER_ID
    provider: Literal["simulated", "ollama"] = SIMULATED_PROVIDER
    draft: str


async def run_copywriter(brief: str) -> CopywriterRun:
    return CopywriterRun(run_id=uuid4(), draft=simulate_draft(brief))


def simulate_draft(_brief: str) -> str:
    return "Sample draft (not AI-generated)."


async def run_ollama_copywriter(brief: str) -> CopywriterRun:
    draft = await asyncio.to_thread(generate_draft, brief)
    return CopywriterRun(run_id=uuid4(), provider=OLLAMA_PROVIDER, draft=draft)
