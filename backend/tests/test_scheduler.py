import asyncio
import socket
import threading
from datetime import UTC, datetime, timedelta

import pytest
import yaml

from app import main, publishers, scheduler, social

LATER = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)
DUE = LATER + timedelta(minutes=1)


@pytest.fixture(autouse=True)
def aldisco_account(clients_dir):
    """A test-only account in the temporary copy of the Aldisco profile."""
    path = clients_dir / "aldisco" / "client.yaml"
    profile = yaml.safe_load(path.read_text(encoding="utf-8"))
    profile["social"] = [{"network": "Instagram", "handle": "@aldisco-test"}]
    path.write_text(yaml.safe_dump(profile, allow_unicode=True), encoding="utf-8")


def new_post(when=LATER):
    return social.create_post(
        main.database(),
        social.PostInput(
            client_id="aldisco",
            network="Instagram",
            account="@aldisco-test",
            text="Sesión del viernes.",
            scheduled_at=when,
        ),
    )


def approved_post(when=LATER):
    engine = main.database()
    post = new_post(when)
    social.submit_post(engine, post.post_id)
    approval = social.Approval(approved_by="Mariquena", confirm=True)
    return social.approve_post(engine, post.post_id, approval)


def actions(post_id):
    return [
        (event.action, event.actor)
        for event in social.history(main.database(), post_id)
    ]


def test_an_approved_post_is_published_by_the_simulator_when_due():
    post = approved_post()
    engine = main.database()
    assert scheduler.run_cycle(engine, now=LATER - timedelta(seconds=1)) == []
    assert social.get_post(engine, post.post_id).status == "approved"

    published = scheduler.run_cycle(engine, now=DUE)
    assert [p.post_id for p in published] == [post.post_id]
    stored = social.get_post(engine, post.post_id)
    assert stored.status == "published"
    assert stored.published_at is not None
    assert stored.result == {
        "publisher": "simulated",
        "simulated": True,
        "published_externally": False,
        "message": "Simulated: not published to Instagram.",
        "external_id": None,
    }
    assert actions(post.post_id) == [
        ("created", "user"),
        ("submitted", "user"),
        ("approved", "user"),
        ("claimed", "scheduler"),
        ("published", "publisher"),
    ]
    # A published post is final.
    assert scheduler.run_cycle(engine, now=DUE) == []


def test_posts_without_approval_are_never_published():
    engine = main.database()
    draft = new_post()
    pending = new_post()
    social.submit_post(engine, pending.post_id)
    edited = approved_post()
    social.edit_post(
        engine,
        edited.post_id,
        social.PostEdit(
            client_id="aldisco",
            network="Instagram",
            account="@aldisco-test",
            text="Texto nuevo.",
            scheduled_at=LATER,
            version=edited.version,
        ),
    )
    assert scheduler.run_cycle(engine, now=DUE) == []
    statuses = [
        social.get_post(engine, post.post_id).status
        for post in (draft, pending, edited)
    ]
    assert statuses == ["draft", "pending_approval", "pending_approval"]


def test_two_cycles_in_parallel_publish_once():
    post = approved_post()
    engine = main.database()
    start = threading.Barrier(2)
    results = []

    def cycle():
        start.wait()
        results.append(scheduler.run_cycle(engine, now=DUE))

    threads = [threading.Thread(target=cycle) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(len(result) for result in results) == [0, 1]
    published = [action for action, _ in actions(post.post_id)].count("published")
    assert published == 1


def test_publishing_opens_no_connection(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("A connection was attempted.")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    post = approved_post()
    scheduler.run_cycle(main.database(), now=DUE)
    assert social.get_post(main.database(), post.post_id).status == "published"


def test_a_failing_publisher_marks_the_post_failed(monkeypatch):
    class Broken:
        id = "simulated"

        def publish(self, post):
            raise publishers.PublishError("The network refused the post.")

    monkeypatch.setitem(publishers.PUBLISHERS, "simulated", Broken())
    post = approved_post()
    engine = main.database()
    assert scheduler.run_cycle(engine, now=DUE) == []
    failed = social.get_post(engine, post.post_id)
    assert failed.status == "failed"
    last = social.history(engine, post.post_id)[-1]
    assert (last.action, last.actor, last.reason) == (
        "failed",
        "publisher",
        "The network refused the post.",
    )
    # A failed post goes back to draft when edited, and needs a new approval.
    edit = social.PostEdit(
        client_id="aldisco",
        network="Instagram",
        account="@aldisco-test",
        text="Otra vez.",
        scheduled_at=LATER,
        version=failed.version,
    )
    assert social.edit_post(engine, post.post_id, edit).status == "draft"


def test_interrupted_posts_fail_and_are_not_retried():
    post = approved_post()
    engine = main.database()
    social.claim_post(engine, post.post_id, due_by=social.iso(DUE))
    recovered = scheduler.recover_interrupted(engine)
    assert [p.post_id for p in recovered] == [post.post_id]
    assert social.get_post(engine, post.post_id).status == "failed"
    last = social.history(engine, post.post_id)[-1]
    assert (last.action, last.actor, last.reason) == (
        "failed",
        "scheduler",
        scheduler.INTERRUPTED,
    )
    assert scheduler.run_cycle(engine, now=DUE) == []


def test_only_the_simulated_publisher_is_configured():
    assert publishers.get_publisher("simulated").id == "simulated"
    for name in ("meta", "tiktok", "youtube"):
        with pytest.raises(publishers.PublisherNotConfigured) as error:
            publishers.get_publisher(name)
        assert str(error.value) == f"The {name} publisher is not configured."


def test_the_server_runs_the_scheduler(monkeypatch):
    monkeypatch.setattr(scheduler, "INTERVAL_SECONDS", 0.05)
    post = approved_post(when=datetime.now(UTC) - timedelta(minutes=1))

    async def serve():
        async with main.app.router.lifespan_context(main.app):
            for _ in range(40):
                await asyncio.sleep(0.05)
                if social.get_post(main.database(), post.post_id).status == "published":
                    return True
        return False

    assert asyncio.run(serve())
