import asyncio

import pytest
import yaml
from httpx2 import ASGITransport, AsyncClient

from app import main


def call(method, path, json=None):
    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            return await client.request(method, path, json=json)

    return asyncio.run(request())


def team(**fields):
    return {
        "id": "content",
        "name": "Content team",
        "description": "Writes and reviews copy.",
        "members": ["copywriter", "reviewer"],
        **fields,
    }


def test_lists_no_teams_before_any_is_created(teams_dir):
    assert call("GET", "/teams").json() == {"teams": [], "issues": []}
    assert call("GET", "/teams/content").status_code == 404
    assert not teams_dir.exists()


def test_creates_lists_and_edits_a_team(teams_dir):
    created = call("POST", "/teams", team())
    edited = call("PUT", "/teams/content", team(members=["video-producer"]))

    assert created.status_code == 201
    assert created.json() == team()
    assert edited.status_code == 200
    assert yaml.safe_load((teams_dir / "content.yaml").read_text()) == team(
        members=["video-producer"]
    )
    assert call("GET", "/teams").json() == {
        "teams": [team(members=["video-producer"])],
        "issues": [],
    }
    assert call("GET", "/teams/content").json()["members"] == ["video-producer"]


def test_a_team_member_can_be_a_new_agent():
    call(
        "POST",
        "/agent-profiles",
        {"id": "researcher", "name": "Researcher", "role": "Finds facts."},
    )

    response = call("POST", "/teams", team(members=["researcher"]))

    assert response.status_code == 201


@pytest.mark.parametrize(
    ("members", "message"),
    [
        (["copywriter", "ghost"], "Invalid team: unknown agent 'ghost'."),
        (["copywriter", "copywriter"], "Invalid team: repeated member."),
    ],
)
def test_rejects_unknown_or_repeated_members(teams_dir, members, message):
    response = call("POST", "/teams", team(members=members))

    assert response.status_code == 422
    assert response.json() == {"detail": message}
    assert not (teams_dir / "content.yaml").exists()


@pytest.mark.parametrize(
    "fields",
    [{"members": []}, {"members": ["../x"]}, {"id": "Bad_Id"}, {"name": " "}],
)
def test_rejects_invalid_team_fields(teams_dir, fields):
    assert call("POST", "/teams", team(**fields)).status_code == 422
    assert not teams_dir.exists() or list(teams_dir.iterdir()) == []


def test_refuses_existing_unknown_or_renamed_teams(teams_dir):
    call("POST", "/teams", team())
    before = (teams_dir / "content.yaml").read_text()

    existing = call("POST", "/teams", team(name="Other"))
    unknown = call("PUT", "/teams/ghost", team(id="ghost"))
    renamed = call("PUT", "/teams/content", team(id="other"))

    assert existing.status_code == 409
    assert existing.json() == {"detail": "Team already exists."}
    assert unknown.status_code == 404
    assert renamed.status_code == 422
    assert renamed.json() == {"detail": "The team id cannot change."}
    assert (teams_dir / "content.yaml").read_text() == before
    assert call("GET", "/teams/..%2Fsecrets").status_code == 404


def test_reports_unusable_team_files(teams_dir, tmp_path):
    teams_dir.mkdir()
    (teams_dir / "broken.yaml").write_text("id: broken\nname: Broken\n")
    outside = tmp_path / "outside.yaml"
    outside.write_text(yaml.safe_dump(team(id="linked")))
    (teams_dir / "linked.yaml").symlink_to(outside)

    listed = call("GET", "/teams").json()
    updated = call("PUT", "/teams/linked", team(id="linked", name="Changed"))

    assert listed == {
        "teams": [],
        "issues": [
            {"file": "broken.yaml", "error": "broken.yaml: invalid fields: members."},
            {
                "file": "linked.yaml",
                "error": "linked.yaml: must not be a symbolic link.",
            },
        ],
    }
    assert updated.status_code == 500
    assert yaml.safe_load(outside.read_text())["name"] == "Content team"
