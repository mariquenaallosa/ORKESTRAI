import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import main, workflow

RUNS = "/workflows/copy-review/runs"


@pytest.fixture
def run_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)
    monkeypatch.setattr(main, "WORKFLOW_EVENTS_DIR", tmp_path)
    return uuid4(), tmp_path


async def get(path, cursor=None):
    headers = {} if cursor is None else {"Last-Event-ID": cursor}
    async with AsyncClient(
        transport=ASGITransport(app=main.app), base_url="http://testserver"
    ) as client:
        return await asyncio.wait_for(client.get(path, headers=headers), timeout=2)


def parse_frames(body):
    frames = []
    for frame in body.strip().split("\n\n") if body.strip() else []:
        event_id, data = frame.splitlines()
        frames.append((int(event_id.removeprefix("id: ")), json.loads(data[6:])))
    return frames


def test_stream_delivers_before_workflow_finishes_and_replays(run_storage, monkeypatch):
    run_id, root = run_storage
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)

    async def exercise():
        reviewer_blocked = asyncio.Event()
        release_review = asyncio.Event()
        first_frame = asyncio.Event()
        sent = []

        async def review(*args):
            reviewer_blocked.set()
            await release_review.wait()
            return "Test review"

        monkeypatch.setattr(workflow, "review_draft", review)
        path = f"{RUNS}/{run_id}/events/stream"

        async def send(message):
            sent.append(message)
            if message["type"] == "http.response.body":
                first_frame.set()

        async def receive():
            await asyncio.Future()

        async with asyncio.timeout(2), asyncio.TaskGroup() as tasks:
            job = tasks.create_task(
                main.execute_background_copy_review("Test brief", run_id)
            )
            await reviewer_blocked.wait()
            tasks.create_task(
                main.app(
                    {
                        "type": "http",
                        "method": "GET",
                        "path": path,
                        "query_string": b"",
                        "headers": [],
                    },
                    receive,
                    send,
                )
            )
            await first_frame.wait()
            assert sent[0]["status"] == 200
            assert dict(sent[0]["headers"])[b"content-type"].startswith(
                b"text/event-stream"
            )
            assert parse_frames(sent[1]["body"].decode())[0][0] == 1
            assert not job.done()
            assert not (root / f"{run_id}.json").exists()
            release_review.set()

        snapshot = await get(f"{RUNS}/{run_id}/events")
        assert snapshot.status_code == 200
        assert snapshot.headers["content-type"] == "application/json"
        assert [(event["step"], event["status"]) for event in snapshot.json()] == [
            ("copywriter", "started"),
            ("copywriter", "completed"),
            ("reviewer", "started"),
            ("reviewer", "completed"),
        ]
        assert parse_frames(
            b"".join(message["body"] for message in sent[1:]).decode()
        ) == list(enumerate(snapshot.json(), 1))
        replay = await get(path, "2")
        assert replay.status_code == 200
        assert parse_frames(replay.text) == list(enumerate(snapshot.json()[2:], 3))
        assert (await get(path, "4")).text == ""

    asyncio.run(exercise())


@pytest.mark.parametrize("terminal", ["result", "failure"])
def test_stream_drains_final_complete_row_after_observing_terminal(
    run_storage, monkeypatch, terminal
):
    run_id, root = run_storage
    log = root / f"{run_id}.jsonl"
    event = workflow.WorkflowStepEvent(
        run_id=run_id, step="reviewer", status="completed", timestamp=datetime.now(UTC)
    )
    line = event.model_dump_json(exclude_none=True)
    log.write_text(line[:10], encoding="utf-8")
    marker = (
        root / f"{run_id}.json"
        if terminal == "result"
        else main.result_failure_marker(run_id)
    )
    original = Path.is_file

    def complete_on_terminal_check(path):
        if path == marker and not original(path):
            with log.open("a", encoding="utf-8") as file:
                file.write(line[10:] + "\n" + '{"incomplete":')
            marker.touch()
        return original(path)

    monkeypatch.setattr(Path, "is_file", complete_on_terminal_check)
    response = asyncio.run(get(f"{RUNS}/{run_id}/events/stream"))
    assert response.status_code == 200
    assert parse_frames(response.text) == [(1, json.loads(line))]


@pytest.mark.parametrize(
    ("run_id", "cursor", "status", "detail"),
    [
        ("invalid", None, 422, None),
        (None, "-1", 422, "Invalid Last-Event-ID."),
        (None, "", 422, "Invalid Last-Event-ID."),
        (None, "+1", 422, "Invalid Last-Event-ID."),
        (None, "1.0", 422, "Invalid Last-Event-ID."),
        (None, None, 404, "Workflow events not found."),
    ],
)
def test_stream_validates_request(run_storage, run_id, cursor, status, detail):
    response = asyncio.run(
        get(f"{RUNS}/{run_id or run_storage[0]}/events/stream", cursor)
    )
    assert response.status_code == status
    if detail is not None:
        assert response.json() == {"detail": detail}


def test_stream_times_out_without_a_terminal_file(run_storage, monkeypatch):
    run_id, root = run_storage
    main.record_workflow_event(
        workflow.WorkflowStepEvent(
            run_id=run_id,
            step="copywriter",
            status="started",
            timestamp=datetime.now(UTC),
        )
    )
    monkeypatch.setattr(main, "WORKFLOW_STREAM_TIMEOUT", 0, raising=False)
    response = asyncio.run(get(f"{RUNS}/{run_id}/events/stream"))
    assert response.status_code == 200
    assert [event_id for event_id, _ in parse_frames(response.text)] == [1]
    assert not (root / f"{run_id}.json").exists()
    assert not main.result_failure_marker(run_id).exists()
