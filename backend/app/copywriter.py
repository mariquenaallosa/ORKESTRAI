from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, StringConstraints


class CopywriterBrief(BaseModel):
    brief: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CopywriterRun(BaseModel):
    run_id: UUID
    agent: Literal["copywriter"] = "copywriter"
    provider: Literal["simulated"] = "simulated"
    draft: str


def run_copywriter(brief: str) -> CopywriterRun:
    return CopywriterRun(run_id=uuid4(), draft=simulate_draft(brief))


def simulate_draft(_brief: str) -> str:
    return "Sample draft (not AI-generated)."
