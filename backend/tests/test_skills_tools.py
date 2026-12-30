import asyncio
from pathlib import Path
from uuid import uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import catalog, main, workflow
from app.agents import RegisteredAgent
from app.copywriter import run_copywriter
from app.profiles import AgentProfile, ProfileError
from app.providers import Completion, OllamaProvider
from app.tools import TextStatsOutput, ToolDenied, invoke_tool
from tests.conftest import saved_events

REPO_SKILLS = catalog.SKILLS_DIR
REPO_PROFILES = catalog.PROFILES_DIR


def get(path):
    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            return await client.get(path)

    return asyncio.run(request())


def post_run(brief="Write a coffee ad."):
    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            return await client.post(
                "/workflows/copy-review/runs", json={"brief": brief}
            )

    return asyncio.run(request())


def write_skill(root: Path, directory: str, text: str) -> None:
    (root / directory).mkdir(parents=True)
    (root / directory / "SKILL.md").write_text(text, encoding="utf-8")


def copy_profiles(tmp_path, monkeypatch, **overrides):
    """Copy the repository profiles, replacing the given files' contents."""
    profiles = tmp_path / "agents"
    profiles.mkdir()
    for path in REPO_PROFILES.glob("*.yaml"):
        (profiles / path.name).write_text(
            overrides.get(path.stem, path.read_text(encoding="utf-8")),
            encoding="utf-8",
        )
    monkeypatch.setattr(catalog, "PROFILES_DIR", profiles)
    return profiles


def test_lists_project_skills():
    response = get("/skills")

    assert response.status_code == 200
    assert response.json() == {
        "skills": [
            {
                "id": "brand-reel",
                "name": "brand-reel",
                "description": (
                    "Produce brand reels that follow the active client's identity "
                    "and restrictions. Use when rendering or reviewing a client video."
                ),
                "path": "skills/brand-reel/SKILL.md",
            },
            {
                "id": "copy-review",
                "name": "copy-review",
                "description": (
                    "Review a marketing draft against its brief. "
                    "Use when checking copy before it is approved."
                ),
                "path": "skills/copy-review/SKILL.md",
            },
            {
                "id": "copywriting",
                "name": "copywriting",
                "description": (
                    "Write short marketing copy that follows the brief. "
                    "Use when drafting posts, ads, or announcements."
                ),
                "path": "skills/copywriting/SKILL.md",
            },
        ],
        "issues": [],
    }


def test_inspects_a_skill_and_hides_unknown_paths():
    skill = get("/skills/copywriting")

    assert skill.status_code == 200
    assert skill.json()["instructions"].startswith("# Copywriting\n")
    assert "---" not in skill.json()["instructions"].splitlines()[0]
    assert get("/skills/missing").json() == {"detail": "Skill not found."}
    # Path-like IDs never reach the file system: they are not registry keys.
    for unknown in ("missing", "..", "..%2Fbackend", "copywriting%2F..%2F.."):
        response = get(f"/skills/{unknown}")
        assert response.status_code == 404
        assert "instructions" not in response.json()


def test_reports_invalid_skills_without_failing(tmp_path, monkeypatch):
    skills = tmp_path / "skills"
    write_skill(
        skills, "copywriting", (REPO_SKILLS / "copywriting/SKILL.md").read_text()
    )
    write_skill(
        skills, "copy-review", (REPO_SKILLS / "copy-review/SKILL.md").read_text()
    )
    write_skill(skills, "brand-reel", (REPO_SKILLS / "brand-reel/SKILL.md").read_text())
    write_skill(skills, "no-front-matter", "# Just text\n")
    write_skill(skills, "wrong-name", "---\nname: other\ndescription: x\n---\nBody\n")
    write_skill(skills, "bad-yaml", "---\nname: [\n---\nBody\n")
    write_skill(
        skills,
        "self-grant",
        "---\nname: self-grant\ndescription: Tries to grant itself tools.\n"
        "allowed-tools: [text_stats]\npermissions: {analyze_text: true}\n---\nBody\n",
    )
    (skills / "empty-dir").mkdir()
    monkeypatch.setattr(catalog, "SKILLS_DIR", skills)

    response = get("/skills")

    assert response.status_code == 200
    body = response.json()
    assert [skill["id"] for skill in body["skills"]] == [
        "brand-reel",
        "copy-review",
        "copywriting",
        "self-grant",
    ]
    assert body["issues"] == [
        {"id": "bad-yaml", "error": "The front matter is not valid YAML."},
        {"id": "empty-dir", "error": "The directory has no SKILL.md."},
        {
            "id": "no-front-matter",
            "error": "SKILL.md must start with YAML front matter.",
        },
        {
            "id": "wrong-name",
            "error": "The skill name 'other' must match its directory.",
        },
    ]
    self_grant = get("/skills/self-grant").json()
    assert set(self_grant) == {"id", "name", "description", "instructions", "path"}


def test_lists_tools_and_agent_profiles():
    tools = get("/tools")
    profiles = get("/agent-profiles")

    assert tools.status_code == 200
    text_stats = next(tool for tool in tools.json() if tool["id"] == "text_stats")
    assert text_stats["permissions"] == ["analyze_text"]
    assert text_stats["timeout_seconds"] == 5
    assert set(text_stats["input_schema"]["properties"]) == {"text"}
    assert set(text_stats["output_schema"]["properties"]) == {
        "words",
        "characters",
        "lines",
    }
    assert profiles.status_code == 200
    # Profiles written before Phase 9 load with these defaults.
    defaults = {
        "description": "",
        "instructions": "",
        "provider": "simulated",
        "model": None,
        "limits": {"max_retries": 0, "timeout_seconds": 90},
        "status": "active",
        "version": 1,
    }
    assert profiles.json() == [
        defaults | profile
        for profile in [
            {
                "id": "copywriter",
                "name": "Copywriter",
                "role": "Writes marketing drafts from a brief.",
                "skills": ["copywriting"],
                "tools": ["text_stats"],
                "permissions": {"analyze_text": True},
            },
            {
                "id": "reviewer",
                "name": "Reviewer",
                "role": "Reviews drafts against their brief.",
                "skills": ["copy-review"],
                "tools": [],
                "permissions": {},
            },
            {
                "id": "video-producer",
                "name": "Video Producer",
                "role": "Renders brand videos and checks their technical format.",
                "skills": ["brand-reel"],
                "tools": [
                    "remotion_render",
                    "probe_media",
                    "make_thumbnail",
                    "normalize_audio",
                ],
                "permissions": {
                    "render_video": True,
                    "read_media": True,
                    "write_media": True,
                },
            },
        ]
    ]


@pytest.mark.parametrize(
    ("override", "message"),
    [
        (
            "id: reviewer\nname: Reviewer\nrole: Reviews.\nskills: [ghost]\n",
            "reviewer.yaml: unknown skill 'ghost'.",
        ),
        (
            "id: reviewer\nname: Reviewer\nrole: Reviews.\ntools: [shell]\n",
            "reviewer.yaml: unknown tool 'shell'.",
        ),
        (
            "id: reviewer\nname: Reviewer\nrole: Reviews.\nsudo: true\n",
            "reviewer.yaml: invalid fields: sudo.",
        ),
        (
            "id: someone\nname: Reviewer\nrole: Reviews.\n",
            "reviewer.yaml: id 'someone' must match the file.",
        ),
        (
            "id: reviewer\nname: Reviewer\nrole: Reviews.\npermissions: {root: true}\n",
            "reviewer.yaml: unknown permission 'root'.",
        ),
        (
            "id: reviewer\nname: Reviewer\nrole: Reviews.\nstatus: disabled\n",
            "Disabled agent profile: reviewer.",
        ),
    ],
)
def test_server_startup_rejects_invalid_profiles(
    tmp_path, monkeypatch, override, message
):
    copy_profiles(tmp_path, monkeypatch, reviewer=override)

    async def start():
        async with main.app.router.lifespan_context(main.app):
            pass

    with pytest.raises(ProfileError) as error:
        asyncio.run(start())
    assert str(error.value) == message


def test_server_startup_loads_valid_profiles():
    async def start():
        async with main.app.router.lifespan_context(main.app):
            return True

    assert asyncio.run(start())


def profile(**fields):
    return AgentProfile(id="tester", name="Tester", role="Tests.", **fields)


def test_tools_require_assignment_and_permissions():
    allowed = profile(tools=("text_stats",), permissions={"analyze_text": True})
    unassigned = profile(permissions={"analyze_text": True})
    revoked = profile(tools=("text_stats",), permissions={"analyze_text": False})

    assert asyncio.run(
        invoke_tool(allowed, "text_stats", {"text": "Fresh coffee\nevery week"})
    ) == TextStatsOutput(words=4, characters=23, lines=2)
    for denied_profile, reason in (
        (unassigned, "not_assigned"),
        (revoked, "missing_permission"),
    ):
        with pytest.raises(ToolDenied) as denial:
            asyncio.run(invoke_tool(denied_profile, "text_stats", {"text": "x"}))
        assert denial.value.reason == reason
    with pytest.raises(ToolDenied) as unknown:
        asyncio.run(invoke_tool(allowed, "shell", {"command": "rm -rf /"}))
    assert unknown.value.reason == "not_assigned"


def capture_review(monkeypatch):
    received = []

    async def review(provider, brief, draft, context):
        received.append(context)
        return "Feedback"

    monkeypatch.setattr(workflow, "review_draft", review)
    return received


def test_copy_review_loads_skills_and_uses_the_authorized_tool(monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    received = capture_review(monkeypatch)

    response = post_run()

    assert response.status_code == 201
    run = response.json()
    assert run["steps"] == [
        {
            "agent": "copywriter",
            "status": "completed",
            "output": "Sample draft (not AI-generated).",
            "skills": ["copywriting"],
            "tools": [
                {
                    "tool": "text_stats",
                    "status": "completed",
                    "output": {"words": 4, "characters": 32, "lines": 1},
                    "reason": None,
                }
            ],
        },
        {
            "agent": "reviewer",
            "status": "completed",
            "output": "Feedback",
            "skills": ["copy-review"],
            "tools": [],
        },
    ]
    assert [skill.id for skill in received[0].skills] == ["copy-review"]
    assert received[0].stats == TextStatsOutput(words=4, characters=32, lines=1)
    events = saved_events(run["run_id"])
    assert [
        {
            key: event[key]
            for key in ("step", "status", "skills", "tool")
            if key in event
        }
        for event in events
    ] == [
        {"step": "copywriter", "status": "started", "skills": ["copywriting"]},
        {"step": "copywriter", "status": "tool_completed", "tool": "text_stats"},
        {"step": "copywriter", "status": "completed"},
        {"step": "reviewer", "status": "started", "skills": ["copy-review"]},
        {"step": "reviewer", "status": "completed"},
    ]
    detail = get(f"/workflows/copy-review/runs/{run['run_id']}")
    assert detail.json() == run


def test_copy_review_records_a_denied_tool_and_continues(tmp_path, monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    copy_profiles(
        tmp_path,
        monkeypatch,
        copywriter=(
            "id: copywriter\nname: Copywriter\nrole: Writes.\n"
            "skills: [copywriting]\ntools: [text_stats]\n"
            "permissions: {analyze_text: false}\n"
        ),
    )
    received = capture_review(monkeypatch)

    run = post_run().json()

    assert run["status"] == "completed"
    assert run["steps"][0]["tools"] == [
        {
            "tool": "text_stats",
            "status": "denied",
            "output": None,
            "reason": "missing_permission",
        }
    ]
    assert received[0].stats is None
    denied = [
        event
        for event in saved_events(run["run_id"])
        if event["status"] == "tool_denied"
    ]
    assert [(event["step"], event["tool"], event["reason"]) for event in denied] == [
        ("copywriter", "text_stats", "missing_permission")
    ]


def test_ollama_steps_receive_skill_instructions(monkeypatch):
    monkeypatch.setenv("ORKESTRAI_PROVIDER", "ollama")
    calls = []

    def complete(_provider, *, system, prompt, **_settings):
        calls.append((prompt, system))
        return Completion(f"Output {len(calls)}")

    monkeypatch.setattr(OllamaProvider, "complete", complete)

    run = post_run().json()

    assert [step["output"] for step in run["steps"]] == ["Output 1", "Output 2"]
    (draft_prompt, draft_system), (review_prompt, review_system) = calls
    assert draft_prompt == "Write a coffee ad."
    assert draft_system.startswith(
        "You are a copywriter. Return only the requested draft."
    )
    assert "## Skill: copywriting" in draft_system
    assert "Lead with the benefit to the reader" in draft_system
    assert "## Skill: copy-review" in review_system
    assert "Draft statistics: 2 words, 8 characters, 1 lines." in review_prompt


def test_server_startup_requires_a_profile_for_each_workflow_agent(
    tmp_path, monkeypatch
):
    profiles = copy_profiles(tmp_path, monkeypatch)
    (profiles / "reviewer.yaml").unlink()

    async def start():
        async with main.app.router.lifespan_context(main.app):
            pass

    with pytest.raises(ProfileError) as error:
        asyncio.run(start())
    assert str(error.value) == "Missing agent profile: reviewer."


def test_a_run_cancelled_during_the_draft_does_not_use_tools(monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    cancellation = asyncio.Event()
    events = []

    async def draft(brief):
        cancellation.set()
        return await run_copywriter(brief)

    monkeypatch.setattr(
        workflow,
        "registered_agents",
        lambda: {"copywriter": RegisteredAgent(provider="simulated", run=draft)},
    )

    run = asyncio.run(
        workflow.run_copy_review(
            "Write a coffee ad.",
            run_id=uuid4(),
            record_event=events.append,
            cancellation=cancellation,
        )
    )

    assert run.status == "cancelled"
    assert run.steps[0].tools == []
    assert [event.status for event in events if event.step == "copywriter"] == [
        "started",
        "cancelled",
    ]
