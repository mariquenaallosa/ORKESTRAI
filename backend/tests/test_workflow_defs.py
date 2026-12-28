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


def node(node_id, agent="copywriter", x=0, y=0):
    return {
        "id": node_id,
        "type": "agent",
        "agent": agent,
        "position": {"x": x, "y": y},
    }


def edge(source, target):
    return {"source": source, "target": target}


def graph(**fields):
    return {
        "id": "launch",
        "name": "Launch copy",
        "description": "Draft, review, polish.",
        "nodes": [
            node("draft"),
            node("review", "reviewer", y=120),
            node("polish", y=240),
        ],
        "edges": [edge("draft", "review"), edge("review", "polish")],
        "version": 1,
        **fields,
    }


def test_saves_a_three_agent_graph_and_versions_each_edit(workflows_dir):
    created = call("POST", "/workflow-definitions", graph(version=4))
    moved = graph(nodes=[node("draft", x=50), *graph()["nodes"][1:]])
    edited = call("PUT", "/workflow-definitions/launch", moved)

    assert created.status_code == 201
    assert created.json() == graph()
    assert edited.status_code == 200
    assert edited.json()["version"] == 2
    saved = yaml.safe_load((workflows_dir / "launch.yaml").read_text())
    assert saved == graph(nodes=moved["nodes"], version=2)
    versions = call("GET", "/workflow-definitions/launch/versions").json()
    assert versions == [graph()]
    assert (workflows_dir / "history" / "launch" / "v1.yaml").is_file()
    assert call("GET", "/workflow-definitions/launch").json()["version"] == 2


def test_lists_builtin_and_saved_workflows(workflows_dir):
    call("POST", "/workflow-definitions", graph())
    workflows_dir.joinpath("Bad Name.yaml").write_text("id: x\n")
    workflows_dir.joinpath("broken.yaml").write_text("id: broken\n")

    listed = call("GET", "/workflow-definitions").json()

    assert [(w["id"], w["builtin"]) for w in listed["workflows"]] == [
        ("copy-review", True),
        ("create-reel", True),
        ("launch", False),
    ]
    assert [issue["file"] for issue in listed["issues"]] == [
        "Bad Name.yaml",
        "broken.yaml",
    ]


def test_builtin_workflows_show_as_read_only_graphs():
    copy_review = call("GET", "/workflow-definitions/copy-review").json()
    reel = call("GET", "/workflow-definitions/create-reel").json()

    assert [(n["id"], n["agent"]) for n in copy_review["nodes"]] == [
        ("copywriter", "copywriter"),
        ("reviewer", "reviewer"),
    ]
    assert copy_review["edges"] == [edge("copywriter", "reviewer")]
    assert [(n["id"], n["agent"]) for n in reel["nodes"]] == [
        ("render", "video-producer"),
        ("verify", "video-producer"),
    ]
    edit = call("PUT", "/workflow-definitions/copy-review", copy_review)
    assert edit.status_code == 422
    assert edit.json() == {
        "detail": "Invalid workflow: The workflow id 'copy-review' is reserved."
    }


def test_validate_reports_every_error():
    response = call(
        "POST",
        "/workflows/validate",
        graph(
            nodes=[node("draft"), node("draft"), node("ghosted", "ghost")],
            edges=[edge("draft", "missing"), edge("draft", "missing")],
        ),
    )

    assert response.status_code == 200
    assert response.json() == {
        "valid": False,
        "errors": [
            "Node id 'draft' is repeated.",
            "Node 'ghosted' uses unknown agent 'ghost'.",
            "Edge draft -> missing uses missing node 'missing'.",
            "Edge draft -> missing uses missing node 'missing'.",
            "Edge draft -> missing is repeated.",
        ],
    }


@pytest.mark.parametrize(
    ("fields", "errors"),
    [
        (
            {"edges": [edge("draft", "review"), edge("review", "draft")]},
            ["The workflow has a dependency cycle."],
        ),
        ({"edges": [edge("draft", "draft")]}, ["The workflow has a dependency cycle."]),
        ({"nodes": [], "edges": []}, ["The workflow has no nodes."]),
        (
            {"nodes": [node(f"n{i}") for i in range(51)], "edges": []},
            ["The workflow has more than 50 nodes."],
        ),
        ({"id": "copy-review"}, ["The workflow id 'copy-review' is reserved."]),
    ],
)
def test_invalid_graphs_are_reported_and_never_saved(workflows_dir, fields, errors):
    checked = call("POST", "/workflows/validate", graph(**fields)).json()
    created = call("POST", "/workflow-definitions", graph(**fields))

    assert checked == {"valid": False, "errors": errors}
    assert created.status_code in (404, 422)
    assert not workflows_dir.exists() or not any(workflows_dir.glob("*.yaml"))


def test_a_valid_graph_validates():
    assert call("POST", "/workflows/validate", graph()).json() == {
        "valid": True,
        "errors": [],
    }


def test_disabled_agents_cannot_be_used(profiles_dir):
    call(
        "POST",
        "/agent-profiles",
        {"id": "idle", "name": "Idle", "role": "Waits.", "status": "disabled"},
    )

    errors = call(
        "POST", "/workflows/validate", graph(nodes=[node("wait", "idle")], edges=[])
    ).json()["errors"]

    assert errors == ["Node 'wait' uses disabled agent 'idle'."]


def test_an_invalid_edit_leaves_the_file_unchanged(workflows_dir):
    call("POST", "/workflow-definitions", graph())
    before = (workflows_dir / "launch.yaml").read_text()

    cycle = graph(edges=[edge("draft", "review"), edge("review", "draft")])
    response = call("PUT", "/workflow-definitions/launch", cycle)

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Invalid workflow: The workflow has a dependency cycle."
    }
    assert (workflows_dir / "launch.yaml").read_text() == before
    assert not (workflows_dir / "history").exists()


def test_refuses_stale_renamed_existing_and_unknown_workflows(workflows_dir):
    call("POST", "/workflow-definitions", graph())
    call("PUT", "/workflow-definitions/launch", graph(name="Second"))

    stale = call("PUT", "/workflow-definitions/launch", graph(name="Third"))
    renamed = call("PUT", "/workflow-definitions/launch", graph(id="other", version=2))
    existing = call("POST", "/workflow-definitions", graph())
    unknown = call("GET", "/workflow-definitions/ghost")

    assert stale.status_code == 409
    assert stale.json() == {
        "detail": "The workflow changed since it was loaded. Reload it."
    }
    assert renamed.status_code == 422
    assert existing.status_code == 409
    assert unknown.status_code == 404
    assert call("GET", "/workflow-definitions/..%2Fsecrets").status_code == 404
    assert call("GET", "/workflow-definitions/launch").json()["name"] == "Second"


def test_duplicates_saved_and_builtin_workflows(workflows_dir):
    call("POST", "/workflow-definitions", graph())

    copy = call("POST", "/workflow-definitions/launch/duplicate", {"id": "launch-two"})
    builtin = call(
        "POST",
        "/workflow-definitions/copy-review/duplicate",
        {"id": "my-review", "name": "My review"},
    )

    assert copy.status_code == 201
    assert copy.json() == graph(id="launch-two", name="Launch copy (copy)")
    assert builtin.status_code == 201
    assert builtin.json()["name"] == "My review"
    assert [n["id"] for n in builtin.json()["nodes"]] == ["copywriter", "reviewer"]
    assert (workflows_dir / "my-review.yaml").is_file()


def test_refuses_symlinked_workflow_files(workflows_dir, tmp_path):
    workflows_dir.mkdir()
    outside = tmp_path / "outside.yaml"
    outside.write_text(yaml.safe_dump(graph()))
    (workflows_dir / "launch.yaml").symlink_to(outside)

    read = call("GET", "/workflow-definitions/launch")
    edited = call("PUT", "/workflow-definitions/launch", graph(name="Changed"))

    assert read.status_code == 500
    assert edited.status_code == 500
    assert yaml.safe_load(outside.read_text())["name"] == "Launch copy"


@pytest.mark.parametrize("workflow_id", ["copy-review", "validate", "history"])
def test_reserved_ids_are_refused_with_a_reason(workflows_dir, workflow_id):
    created = call("POST", "/workflow-definitions", graph(id=workflow_id))
    call("POST", "/workflow-definitions", graph())
    copied = call("POST", "/workflow-definitions/launch/duplicate", {"id": workflow_id})

    message = f"Invalid workflow: The workflow id '{workflow_id}' is reserved."
    assert created.status_code == 422
    assert created.json() == {"detail": message}
    assert copied.status_code == 422
    assert copied.json() == {"detail": message}
    assert not (workflows_dir / f"{workflow_id}.yaml").exists()
