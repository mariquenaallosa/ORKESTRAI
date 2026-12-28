"""Social posts: a calendar of client posts, human approval, and history.

A post moves through `draft → pending_approval → approved → scheduled →
published | failed`, or ends `rejected` or `cancelled`. Only the API, used by
a person, submits, approves, rejects, edits, or cancels a post; the scheduler
only claims approved posts whose time has come.
"""

from collections.abc import Collection
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    StringConstraints,
    field_validator,
)
from sqlalchemy import Engine, Row, func, insert, select, update

from app import clients, publishers, storage, tools
from app.clients import ClientId
from app.models import POST_STATUSES, social_post_events, social_posts
from app.reel import CREATE_REEL, MEDIA_FILES

PostStatus = Literal[
    "draft",
    "pending_approval",
    "approved",
    "scheduled",
    "published",
    "failed",
    "rejected",
    "cancelled",
]
PublisherId = Literal["simulated", "meta", "tiktok", "youtube"]
Actor = Literal["user", "scheduler", "publisher"]
assert set(PostStatus.__args__) == set(POST_STATUSES)
assert set(PublisherId.__args__) == set(publishers.KNOWN_PUBLISHERS)

# Statuses a person may still edit or cancel, and what an edit leads to.
EDIT_RESULT: dict[str, str] = {
    "draft": "draft",
    "pending_approval": "pending_approval",
    # A changed post needs a new approval.
    "approved": "pending_approval",
    "rejected": "draft",
    "failed": "draft",
}
FINAL_STATUSES = ("published", "cancelled")
MAX_TEXT_LENGTH = 2200
VIDEO_FILES = frozenset(name for name in MEDIA_FILES if name.endswith(".mp4"))

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)
]
Reason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class PostInvalid(ValueError):
    pass


class PostNotFound(LookupError):
    pass


class PostConflict(Exception):
    pass


class PostInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_id: ClientId
    network: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    account: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    text: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_TEXT_LENGTH
        ),
    ]
    run_id: UUID | None = None
    media_file: str | None = None
    scheduled_at: AwareDatetime
    publisher: PublisherId = "simulated"

    @field_validator("scheduled_at")
    @classmethod
    def _utc_seconds(cls, value: datetime) -> datetime:
        return value.astimezone(UTC).replace(microsecond=0)


class PostEdit(PostInput):
    # The version the person edited, so a stale form cannot overwrite changes.
    version: int


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved_by: Name
    # Approving lets the post be published, so it must be confirmed.
    confirm: Literal[True]


class Rejection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Reason


class Cancellation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: Literal[True]


class Post(BaseModel):
    post_id: UUID
    client_id: str
    network: str
    account: str
    text: str
    run_id: UUID | None
    media_file: str | None
    scheduled_at: str
    publisher: str
    status: PostStatus
    version: int
    approved_by: str | None
    result: dict[str, Any] | None
    created_at: str
    updated_at: str
    published_at: str | None


class PostEvent(BaseModel):
    post_id: UUID
    sequence: int
    action: str
    from_status: PostStatus | None
    to_status: PostStatus
    actor: Actor
    reason: str | None
    timestamp: str


def iso(moment: datetime) -> str:
    """The stored form: UTC with seconds, so text order is time order."""
    return moment.astimezone(UTC).replace(microsecond=0).isoformat()


def now() -> str:
    return iso(datetime.now(UTC))


def _post(row: Row) -> Post:
    return Post.model_validate(row._asdict())


def check_input(data: PostInput, engine: Engine) -> None:
    """Refuse accounts, publishers, and files the post cannot use."""
    # Raises ClientNotFound for an unknown client.
    client = clients.get_client(data.client_id)
    if not any(
        account.network.casefold() == data.network.casefold()
        and account.handle == data.account
        for account in client.social
    ):
        raise PostInvalid("Add this account to the client's profile first.")
    try:
        publishers.get_publisher(data.publisher)
    except publishers.PublisherNotConfigured as exc:
        raise PostInvalid(str(exc)) from exc
    if data.media_file is None:
        if data.run_id is not None:
            raise PostInvalid("Choose the file of the production to attach.")
        return
    if data.run_id is None:
        raise PostInvalid("Choose the production the file belongs to.")
    if not _is_finished_video(engine, data.client_id, data.run_id, data.media_file):
        raise PostInvalid("Attach a file from a finished production of this client.")


def _is_finished_video(engine: Engine, client_id: str, run_id: UUID, name: str) -> bool:
    if name not in VIDEO_FILES:
        return False
    run = storage.get_run(engine, run_id)
    if (
        run is None
        or run.workflow_id != CREATE_REEL.id
        or run.client_id != client_id
        or run.status != "completed"
    ):
        return False
    folder = tools.production_dir(client_id, run_id)
    path = folder / name
    return not (
        folder.parent.is_symlink()
        or folder.is_symlink()
        or path.is_symlink()
        or not path.is_file()
    )


def _record(
    connection,
    post_id: UUID,
    *,
    action: str,
    from_status: str | None,
    to_status: str,
    actor: Actor,
    reason: str | None = None,
    timestamp: str,
) -> None:
    sequence = (
        connection.execute(
            select(func.max(social_post_events.c.sequence)).where(
                social_post_events.c.post_id == str(post_id)
            )
        ).scalar()
        or 0
    ) + 1
    connection.execute(
        insert(social_post_events).values(
            post_id=str(post_id),
            sequence=sequence,
            action=action,
            from_status=from_status,
            to_status=to_status,
            actor=actor,
            reason=reason,
            timestamp=timestamp,
        )
    )


def _fields(data: PostInput) -> dict[str, Any]:
    return {
        "network": data.network,
        "account": data.account,
        "text": data.text,
        "run_id": str(data.run_id) if data.run_id else None,
        "media_file": data.media_file,
        "scheduled_at": iso(data.scheduled_at),
        "publisher": data.publisher,
    }


def create_post(engine: Engine, data: PostInput) -> Post:
    check_input(data, engine)
    post_id = uuid4()
    timestamp = now()
    with engine.begin() as connection:
        connection.execute(
            insert(social_posts).values(
                post_id=str(post_id),
                client_id=data.client_id,
                **_fields(data),
                status="draft",
                version=1,
                created_at=timestamp,
                updated_at=timestamp,
            )
        )
        _record(
            connection,
            post_id,
            action="created",
            from_status=None,
            to_status="draft",
            actor="user",
            timestamp=timestamp,
        )
    return get_post(engine, post_id)


def get_post(engine: Engine, post_id: UUID) -> Post:
    with engine.connect() as connection:
        row = connection.execute(
            select(social_posts).where(social_posts.c.post_id == str(post_id))
        ).first()
    if row is None:
        raise PostNotFound(post_id)
    return _post(row)


def list_posts(
    engine: Engine,
    client_id: str,
    *,
    network: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[Post]:
    """One client's posts in time order, optionally within [start, end)."""
    query = select(social_posts).where(social_posts.c.client_id == client_id)
    if network is not None:
        query = query.where(func.lower(social_posts.c.network) == network.casefold())
    if start is not None:
        query = query.where(social_posts.c.scheduled_at >= iso(start))
    if end is not None:
        query = query.where(social_posts.c.scheduled_at < iso(end))
    query = query.order_by(social_posts.c.scheduled_at, social_posts.c.created_at)
    with engine.connect() as connection:
        return [_post(row) for row in connection.execute(query)]


def history(engine: Engine, post_id: UUID, after: int = 0) -> list[PostEvent]:
    get_post(engine, post_id)
    with engine.connect() as connection:
        rows = connection.execute(
            select(social_post_events)
            .where(
                social_post_events.c.post_id == str(post_id),
                social_post_events.c.sequence > after,
            )
            .order_by(social_post_events.c.sequence)
        )
        return [PostEvent.model_validate(row._asdict()) for row in rows]


def transition(
    engine: Engine,
    post_id: UUID,
    *,
    action: str,
    allowed: Collection[str],
    to_status: str,
    actor: Actor,
    reason: str | None = None,
    values: dict[str, Any] | None = None,
    version: int | None = None,
    due_by: str | None = None,
) -> Post:
    """Move a post to `to_status` if it is in an allowed status, atomically.

    The update matches the version read in the same transaction, so of two
    concurrent changes only one succeeds and the other raises PostConflict.
    """
    timestamp = now()
    with engine.begin() as connection:
        row = connection.execute(
            select(social_posts).where(social_posts.c.post_id == str(post_id))
        ).first()
        if row is None:
            raise PostNotFound(post_id)
        if row.status not in allowed:
            raise PostConflict(
                f"A {row.status.replace('_', ' ')} post cannot be {action}."
            )
        if version is not None and version != row.version:
            raise PostConflict("The post changed since you opened it. Reload it first.")
        if due_by is not None and row.scheduled_at > due_by:
            raise PostConflict("The post is not due yet.")
        changed = connection.execute(
            update(social_posts)
            .where(
                social_posts.c.post_id == str(post_id),
                social_posts.c.version == row.version,
            )
            .values(
                status=to_status,
                version=row.version + 1,
                updated_at=timestamp,
                **(values or {}),
            )
        ).rowcount
        if changed != 1:
            raise PostConflict("The post changed since you opened it. Reload it first.")
        _record(
            connection,
            post_id,
            action=action,
            from_status=row.status,
            to_status=to_status,
            actor=actor,
            reason=reason,
            timestamp=timestamp,
        )
    return get_post(engine, post_id)


def edit_post(engine: Engine, post_id: UUID, data: PostEdit) -> Post:
    current = get_post(engine, post_id)
    if data.client_id != current.client_id:
        raise PostInvalid("A post cannot move to another client.")
    if current.status not in EDIT_RESULT:
        raise PostConflict(f"A {current.status} post cannot be edited.")
    check_input(data, engine)
    return transition(
        engine,
        post_id,
        action="edited",
        allowed=(current.status,),
        to_status=EDIT_RESULT[current.status],
        actor="user",
        values={**_fields(data), "approved_by": None, "result": None},
        version=data.version,
    )


def submit_post(engine: Engine, post_id: UUID) -> Post:
    return transition(
        engine,
        post_id,
        action="submitted",
        allowed=("draft",),
        to_status="pending_approval",
        actor="user",
    )


def approve_post(engine: Engine, post_id: UUID, approval: Approval) -> Post:
    return transition(
        engine,
        post_id,
        action="approved",
        allowed=("pending_approval",),
        to_status="approved",
        actor="user",
        reason=f"Approved by {approval.approved_by}.",
        values={"approved_by": approval.approved_by},
    )


def reject_post(engine: Engine, post_id: UUID, rejection: Rejection) -> Post:
    return transition(
        engine,
        post_id,
        action="rejected",
        allowed=("pending_approval",),
        to_status="rejected",
        actor="user",
        reason=rejection.reason,
    )


def cancel_post(engine: Engine, post_id: UUID) -> Post:
    return transition(
        engine,
        post_id,
        action="cancelled",
        allowed=tuple(EDIT_RESULT),
        to_status="cancelled",
        actor="user",
    )


def claim_post(engine: Engine, post_id: UUID, *, due_by: str) -> Post:
    """Take a due approved post for publishing; only one caller succeeds."""
    return transition(
        engine,
        post_id,
        action="claimed",
        allowed=("approved",),
        to_status="scheduled",
        actor="scheduler",
        due_by=due_by,
    )
