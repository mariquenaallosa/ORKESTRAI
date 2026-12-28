"""Publishers hand an approved post to a social network.

Only the simulated publisher exists for now: it never leaves the machine and
records a result marked as not published. Meta, TikTok, and YouTube are known
names without an integration, so choosing them is refused until they are built
with real credentials and explicit authorization.
"""

from typing import TYPE_CHECKING, Protocol

from pydantic import BaseModel

if TYPE_CHECKING:
    from app.social import Post

KNOWN_PUBLISHERS = ("simulated", "meta", "tiktok", "youtube")


class PublisherNotConfigured(LookupError):
    pass


class PublishError(Exception):
    """A publisher could not publish the post; the message is shown to people."""


class PublishResult(BaseModel):
    publisher: str
    simulated: bool
    published_externally: bool
    message: str
    external_id: str | None = None


class Publisher(Protocol):
    id: str

    def publish(self, post: "Post") -> PublishResult: ...


class SimulatedPublisher:
    """Pretends to publish: nothing is sent anywhere."""

    id = "simulated"

    def publish(self, post: "Post") -> PublishResult:
        return PublishResult(
            publisher=self.id,
            simulated=True,
            published_externally=False,
            message=f"Simulated: not published to {post.network}.",
        )


PUBLISHERS: dict[str, Publisher] = {"simulated": SimulatedPublisher()}


def get_publisher(publisher_id: str) -> Publisher:
    publisher = PUBLISHERS.get(publisher_id)
    if publisher is None:
        raise PublisherNotConfigured(f"The {publisher_id} publisher is not configured.")
    return publisher
