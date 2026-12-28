import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import yaml
from httpx2 import ASGITransport, AsyncClient

from app import main, storage

POSTS = "/social/posts"
LATER = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)


@pytest.fixture(autouse=True)
def aldisco_account(clients_dir):
    """A test-only account in the temporary copy of the Aldisco profile."""
    path = clients_dir / "aldisco" / "client.yaml"
    profile = yaml.safe_load(path.read_text(encoding="utf-8"))
    profile["social"] = [{"network": "Instagram", "handle": "@aldisco-test"}]
    path.write_text(yaml.safe_dump(profile, allow_unicode=True), encoding="utf-8")


def call(method, url, **kwargs):
    async def go():
        transport = ASGITransport(app=main.app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            return await http.request(method, url, **kwargs)

    return asyncio.run(go())


def post_body(**changes):
    return {
        "client_id": "aldisco",
        "network": "Instagram",
        "account": "@aldisco-test",
        "text": "Sesión del viernes.",
        "scheduled_at": LATER.isoformat(),
        **changes,
    }


def create(**changes):
    response = call("POST", POSTS, json=post_body(**changes))
    assert response.status_code == 201, response.text
    return response.json()


def finished_reel(productions, client_id="aldisco", status="completed"):
    run_id = uuid4()
    storage.create_run(
        main.database(),
        run_id=run_id,
        workflow_id="create-reel",
        brief=json.dumps({"client_id": client_id, "title": "Reel"}),
        client_id=client_id,
    )
    if status != "running":
        with main.database().begin() as connection:
            from sqlalchemy import update

            from app.models import workflow_runs

            connection.execute(
                update(workflow_runs)
                .where(workflow_runs.c.run_id == str(run_id))
                .values(status=status)
            )
    folder = productions / client_id / str(run_id)
    folder.mkdir(parents=True)
    (folder / "reel.mp4").write_bytes(b"video")
    return run_id


def test_create_and_read_a_draft_post():
    post = create(scheduled_at=LATER.astimezone().isoformat())
    assert post["status"] == "draft"
    assert post["version"] == 1
    assert post["publisher"] == "simulated"
    # Stored and returned in UTC, whatever offset the client sent.
    assert post["scheduled_at"] == LATER.isoformat()
    assert call("GET", f"{POSTS}/{post['post_id']}").json() == post
    listed = call("GET", f"{POSTS}?client_id=aldisco").json()
    assert [p["post_id"] for p in listed] == [post["post_id"]]
    assert call("GET", f"{POSTS}?client_id=nobody").status_code == 404
    history = call("GET", f"{POSTS}/{post['post_id']}/history").json()
    assert [
        (e["action"], e["from_status"], e["to_status"], e["actor"]) for e in history
    ] == [("created", None, "draft", "user")]


def test_posts_are_listed_by_date_range_and_network():
    first = create(scheduled_at=(LATER + timedelta(days=1)).isoformat())
    second = create()
    query = f"{POSTS}?client_id=aldisco"
    assert [p["post_id"] for p in call("GET", query).json()] == [
        second["post_id"],
        first["post_id"],
    ]
    start = (LATER + timedelta(hours=1)).isoformat()
    ranged = call("GET", POSTS, params={"client_id": "aldisco", "start": start}).json()
    assert [p["post_id"] for p in ranged] == [first["post_id"]]
    other = call("GET", POSTS, params={"client_id": "aldisco", "network": "TikTok"})
    assert other.json() == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"account": "@someone"}, "Add this account to the client's profile first."),
        ({"network": "TikTok"}, "Add this account to the client's profile first."),
        ({"publisher": "meta"}, "The meta publisher is not configured."),
        ({"publisher": "youtube"}, "The youtube publisher is not configured."),
        ({"media_file": "reel.mp4"}, "Choose the production the file belongs to."),
    ],
)
def test_post_input_errors_are_clear(changes, message):
    response = call("POST", POSTS, json=post_body(**changes))
    assert response.status_code == 422
    assert message in response.text


def test_post_input_is_validated():
    cases = [
        post_body(text=""),
        post_body(text="x" * 2201),
        post_body(scheduled_at="2027-01-01T10:00:00"),
        post_body(publisher="fax"),
        post_body(extra=1),
        post_body(client_id="../aldisco"),
    ]
    assert [call("POST", POSTS, json=body).status_code for body in cases] == [422] * 6
    assert call("POST", POSTS, json=post_body(client_id="nobody")).status_code == 404


def test_only_a_finished_production_of_the_same_client_can_be_attached(
    productions, clients_dir
):
    own = finished_reel(productions)
    running = finished_reel(productions, status="running")
    failed = finished_reel(productions, status="failed")
    other_folder = clients_dir / "test-label"
    other_folder.mkdir(exist_ok=True)
    theirs = finished_reel(productions, client_id="test-label")
    ok = call("POST", POSTS, json=post_body(run_id=str(own), media_file="reel.mp4"))
    assert ok.status_code == 201
    assert ok.json()["media_file"] == "reel.mp4"
    message = "Attach a file from a finished production of this client."
    for run_id, name in [
        (running, "reel.mp4"),
        (failed, "reel.mp4"),
        (theirs, "reel.mp4"),
        (own, "thumbnail.jpg"),
        (own, "../reel.mp4"),
        (uuid4(), "reel.mp4"),
    ]:
        response = call(
            "POST", POSTS, json=post_body(run_id=str(run_id), media_file=name)
        )
        assert response.status_code == 422, (run_id, name)
        assert message in response.text


def test_approval_flow_records_who_approved_and_when():
    post = create()
    post_id = post["post_id"]
    submitted = call("POST", f"{POSTS}/{post_id}/submit")
    assert submitted.json()["status"] == "pending_approval"
    approved = call(
        "POST",
        f"{POSTS}/{post_id}/approve",
        json={"approved_by": "Mariquena", "confirm": True},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["approved_by"] == "Mariquena"
    history = call("GET", f"{POSTS}/{post_id}/history").json()
    assert [(e["action"], e["to_status"]) for e in history] == [
        ("created", "draft"),
        ("submitted", "pending_approval"),
        ("approved", "approved"),
    ]
    assert history[-1]["actor"] == "user"
    assert history[-1]["reason"] == "Approved by Mariquena."
    assert [e["sequence"] for e in history] == [1, 2, 3]


def test_approval_needs_explicit_confirmation_and_a_pending_post():
    post_id = create()["post_id"]
    approve = f"{POSTS}/{post_id}/approve"
    # A draft cannot be approved before it is submitted.
    early = call("POST", approve, json={"approved_by": "A", "confirm": True})
    assert early.status_code == 409
    call("POST", f"{POSTS}/{post_id}/submit")
    for body in (
        {"approved_by": "A"},
        {"approved_by": "A", "confirm": False},
        {"approved_by": "", "confirm": True},
        {"confirm": True},
    ):
        assert call("POST", approve, json=body).status_code == 422
    assert call("GET", f"{POSTS}/{post_id}").json()["status"] == "pending_approval"


def test_rejection_requires_a_reason():
    post_id = create()["post_id"]
    call("POST", f"{POSTS}/{post_id}/submit")
    reject = f"{POSTS}/{post_id}/reject"
    assert call("POST", reject, json={}).status_code == 422
    assert call("POST", reject, json={"reason": "  "}).status_code == 422
    rejected = call("POST", reject, json={"reason": "Fecha sin confirmar."})
    assert rejected.json()["status"] == "rejected"
    last = call("GET", f"{POSTS}/{post_id}/history").json()[-1]
    assert (last["action"], last["reason"]) == ("rejected", "Fecha sin confirmar.")


def test_editing_an_approved_post_sends_it_back_for_approval():
    post = create()
    post_id = post["post_id"]
    call("POST", f"{POSTS}/{post_id}/submit")
    approved = call(
        "POST", f"{POSTS}/{post_id}/approve", json={"approved_by": "A", "confirm": True}
    ).json()
    edited = call(
        "PUT",
        f"{POSTS}/{post_id}",
        json={**post_body(text="Texto nuevo."), "version": approved["version"]},
    )
    assert edited.status_code == 200
    assert edited.json()["status"] == "pending_approval"
    assert edited.json()["approved_by"] is None
    assert edited.json()["text"] == "Texto nuevo."
    last = call("GET", f"{POSTS}/{post_id}/history").json()[-1]
    assert (last["action"], last["from_status"], last["to_status"]) == (
        "edited",
        "approved",
        "pending_approval",
    )
    stale = call(
        "PUT",
        f"{POSTS}/{post_id}",
        json={**post_body(), "version": approved["version"]},
    )
    assert stale.status_code == 409
    moved = call(
        "PUT",
        f"{POSTS}/{post_id}",
        json={**post_body(client_id="test-label"), "version": edited.json()["version"]},
    )
    assert moved.status_code == 422


def test_editing_a_rejected_post_returns_it_to_draft():
    post_id = create()["post_id"]
    call("POST", f"{POSTS}/{post_id}/submit")
    rejected = call("POST", f"{POSTS}/{post_id}/reject", json={"reason": "No."}).json()
    edited = call(
        "PUT",
        f"{POSTS}/{post_id}",
        json={**post_body(), "version": rejected["version"]},
    )
    assert edited.json()["status"] == "draft"


def test_cancelling_needs_confirmation_and_is_final():
    post = create()
    post_id = post["post_id"]
    cancel = f"{POSTS}/{post_id}/cancel"
    assert call("POST", cancel, json={}).status_code == 422
    cancelled = call("POST", cancel, json={"confirm": True})
    assert cancelled.json()["status"] == "cancelled"
    assert call("POST", f"{POSTS}/{post_id}/submit").status_code == 409
    assert call("POST", cancel, json={"confirm": True}).status_code == 409
    edit = call("PUT", f"{POSTS}/{post_id}", json={**post_body(), "version": 2})
    assert edit.status_code == 409


def test_unknown_posts_return_404():
    missing = uuid4()
    assert call("GET", f"{POSTS}/{missing}").status_code == 404
    assert call("POST", f"{POSTS}/{missing}/submit").status_code == 404
    assert call("GET", f"{POSTS}/{missing}/history").status_code == 404


def test_history_stream_sends_every_event(monkeypatch):
    monkeypatch.setattr(main, "SOCIAL_STREAM_TIMEOUT", 0.2)
    post_id = create()["post_id"]
    call("POST", f"{POSTS}/{post_id}/cancel", json={"confirm": True})
    response = call("GET", f"{POSTS}/{post_id}/history/stream")
    assert response.headers["content-type"].startswith("text/event-stream")
    frames = [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    assert [f["action"] for f in frames] == ["created", "cancelled"]
    assert "id: 2" in response.text
