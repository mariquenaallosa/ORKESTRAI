import asyncio
import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import main, storage, workflow
from tests.conftest import saved_run

RUNS = "/workflows/copy-review/runs"


@pytest.fixture
def run_storage():
    return uuid4()


def start_run(run_id):
    storage.create_run(
        main.database(), run_id=run_id, workflow_id="copy-review", brief="Test brief"
    )


def event(run_id, step, status):
    return workflow.WorkflowStepEvent(
        run_id=run_id, step=step, status=status, timestamp=datetime.now(UTC)
    )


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
    run_id = run_storage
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
            assert saved_run(run_id).status == "running"
            release_review.set()

        snapshot = await get(f"{RUNS}/{run_id}/events")
        assert snapshot.status_code == 200
        assert snapshot.headers["content-type"] == "application/json"
        assert [(event["step"], event["status"]) for event in snapshot.json()] == [
            ("copywriter", "started"),
            ("copywriter", "tool_completed"),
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
        assert (await get(path, "5")).text == ""

    asyncio.run(exercise())


@pytest.mark.parametrize("terminal", ["result", "failure"])
def test_stream_drains_final_event_after_observing_terminal(
    run_storage, monkeypatch, terminal
):
    run_id = run_storage
    start_run(run_id)
    first = event(run_id, "reviewer", "started")
    last = event(run_id, "reviewer", "completed")
    main.record_workflow_event(first)
    original = storage.run_is_finished

    def finish_on_terminal_check(engine, checked_run_id):
        if not original(engine, checked_run_id):
            # The final event and terminal status land right at the check.
            main.record_workflow_event(last)
            if terminal == "result":
                storage.save_result(
                    engine,
                    workflow.WorkflowRun(
                        run_id=run_id,
                        provider="simulated",
                        status="completed",
                        steps=[],
                    ),
                )
            else:
                storage.mark_result_unavailable(engine, run_id)
        return original(engine, checked_run_id)

    monkeypatch.setattr(storage, "run_is_finished", finish_on_terminal_check)
    response = asyncio.run(get(f"{RUNS}/{run_id}/events/stream"))
    assert response.status_code == 200
    assert parse_frames(response.text) == [
        (1, json.loads(first.model_dump_json(exclude_none=True))),
        (2, json.loads(last.model_dump_json(exclude_none=True))),
    ]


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
    response = asyncio.run(get(f"{RUNS}/{run_id or run_storage}/events/stream", cursor))
    assert response.status_code == status
    if detail is not None:
        assert response.json() == {"detail": detail}


def test_stream_times_out_without_a_terminal_status(run_storage, monkeypatch):
    run_id = run_storage
    start_run(run_id)
    main.record_workflow_event(event(run_id, "copywriter", "started"))
    monkeypatch.setattr(main, "WORKFLOW_STREAM_TIMEOUT", 0, raising=False)
    response = asyncio.run(get(f"{RUNS}/{run_id}/events/stream"))
    assert response.status_code == 200
    assert [event_id for event_id, _ in parse_frames(response.text)] == [1]
    assert saved_run(run_id).status == "running"


def test_stream_is_woken_by_the_event_bus_without_polling(run_storage, monkeypatch):
    run_id = run_storage
    start_run(run_id)
    main.record_workflow_event(event(run_id, "copywriter", "started"))
    # Only a bus notification can end the wait well before this timeout.
    monkeypatch.setattr(main, "WORKFLOW_STREAM_TIMEOUT", 60)

    async def exercise():
        stream = asyncio.create_task(get(f"{RUNS}/{run_id}/events/stream"))
        await asyncio.sleep(0.05)
        assert not stream.done()
        main.record_workflow_event(event(run_id, "copywriter", "completed"))
        storage.save_result(
            main.database(),
            workflow.WorkflowRun(
                run_id=run_id, provider="simulated", status="completed", steps=[]
            ),
        )
        main.event_bus.notify(run_id)
        return await asyncio.wait_for(stream, timeout=1)

    response = asyncio.run(exercise())
    assert [
        (event_id, data["status"]) for event_id, data in parse_frames(response.text)
    ] == [(1, "started"), (2, "completed")]
