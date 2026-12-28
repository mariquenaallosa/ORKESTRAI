"""The scheduler publishes approved posts whose time has come.

Each cycle claims every due approved post (`approved → scheduled`) with a
conditional update, so a post is claimed once even when cycles overlap, and
then hands it to its publisher. A post left `scheduled` by a stopped server is
marked failed at the next start and never retried on its own: a person edits
it, which sends it back to draft and through approval again.
"""

import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Engine, select

from app import publishers, social
from app.models import social_posts

INTERVAL_SECONDS = 30
INTERRUPTED = (
    "Publishing was interrupted before it finished. Edit the post to schedule it again."
)
logger = logging.getLogger(__name__)


def _ids(engine: Engine, *conditions) -> list[UUID]:
    query = (
        select(social_posts.c.post_id)
        .where(*conditions)
        .order_by(social_posts.c.scheduled_at, social_posts.c.created_at)
    )
    with engine.connect() as connection:
        return [UUID(post_id) for post_id in connection.execute(query).scalars()]


def recover_interrupted(engine: Engine) -> list[social.Post]:
    """Fail posts a previous server claimed but did not finish publishing."""
    recovered = []
    for post_id in _ids(engine, social_posts.c.status == "scheduled"):
        with suppress(social.PostConflict, social.PostNotFound):
            recovered.append(
                social.transition(
                    engine,
                    post_id,
                    action="failed",
                    allowed=("scheduled",),
                    to_status="failed",
                    actor="scheduler",
                    reason=INTERRUPTED,
                )
            )
    return recovered


def _publish(engine: Engine, post: social.Post) -> social.Post:
    try:
        result = publishers.get_publisher(post.publisher).publish(post)
    except (publishers.PublishError, publishers.PublisherNotConfigured) as exc:
        reason = str(exc)
    except Exception:
        logger.exception(
            "Publisher %s failed for post %s", post.publisher, post.post_id
        )
        reason = "The publisher failed unexpectedly."
    else:
        return social.transition(
            engine,
            post.post_id,
            action="published",
            allowed=("scheduled",),
            to_status="published",
            actor="publisher",
            reason=result.message,
            values={"result": result.model_dump(), "published_at": social.now()},
        )
    return social.transition(
        engine,
        post.post_id,
        action="failed",
        allowed=("scheduled",),
        to_status="failed",
        actor="publisher",
        reason=reason,
    )


def run_cycle(
    engine: Engine,
    now: datetime | None = None,
    notify: Callable[[UUID], None] = lambda _post_id: None,
) -> list[social.Post]:
    """Publish every approved post due by `now`; return the published ones."""
    due_by = social.iso(now or datetime.now(UTC))
    published = []
    for post_id in _ids(
        engine,
        social_posts.c.status == "approved",
        social_posts.c.scheduled_at <= due_by,
    ):
        try:
            claimed = social.claim_post(engine, post_id, due_by=due_by)
        except (social.PostConflict, social.PostNotFound):
            # Another cycle claimed it, or a person changed it meanwhile.
            continue
        notify(post_id)
        finished = _publish(engine, claimed)
        notify(post_id)
        if finished.status == "published":
            published.append(finished)
    return published


async def run_forever(
    engine_factory: Callable[[], Engine], notify: Callable[[UUID], None]
) -> None:
    """Run a cycle now and then every INTERVAL_SECONDS until cancelled."""
    loop = asyncio.get_running_loop()

    def notify_soon(post_id: UUID) -> None:
        # Cycles run in a worker thread; the event bus belongs to the loop.
        loop.call_soon_threadsafe(notify, post_id)

    while True:
        try:
            await asyncio.to_thread(run_cycle, engine_factory(), None, notify_soon)
        except Exception:
            logger.exception("Social scheduler cycle failed")
        await asyncio.sleep(INTERVAL_SECONDS)
