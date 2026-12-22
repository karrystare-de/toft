"""A mailbox as this module reads one: the seam between what a call asks (`toft_mail.search`) and
the server it asks (`toft_mail.graph`, `toft_mail.types.ews`), and what a test puts in a server's
place (light: no driver).

There is no way through it to change a mailbox: it lists folders and messages, and reads an
attachment's bytes. What a server says is text from outside, and a `Message` or an `Attachment`
holds it as it came: `cut` is how a report or a message says it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import IO, Protocol

from toft.core.errors import HandlerError
from toft.dispatch.downloads import shown

MAX_TOLD = 200  # characters of a subject or a name in a report or a message
MAX_TEXT = 2_000  # characters kept of one: no name of a file, and no line of a mail's, is longer
# the codes of a failure that is one message's own: the others can still be read. A message that
# was moved or deleted since the list is MAIL_NOT_FOUND on every platform, and `search.gather` and
# `mail.list` rely on these to go on with the next
ITS_OWN = frozenset(
    {
        "ACCESS_DENIED",  # the folder's messages were just listed
        "EXCHANGE_ERROR",
        "MAIL_NOT_FOUND",
        "RESPONSE_TOO_LARGE",
        "TOO_MANY_ATTACHMENTS",
    }
)
_PICTURES = (".bmp", ".emf", ".gif", ".heic", ".ico", ".jpeg", ".jpg", ".png", ".svg", ".tif",
             ".tiff", ".webp", ".wmf")  # fmt: skip


def cut(text: str) -> str:
    """Text from outside as a report or a message says it: `shown`, and not without end."""
    return shown(text if len(text) <= MAX_TOLD else text[: MAX_TOLD - 1] + "\u2026")


def kept(text: str) -> str:
    """Text from outside as it is held: a server that sends a subject without end gets no more
    of this computer's memory for it. A name cut here is still too long for a file."""
    return text[:MAX_TEXT]


def named_address(name: str, address: str) -> str:
    """`Ann Example <ann@example.com>`, or the one of the two there is."""
    if not address or not name or name == address:
        return kept(address or name)
    return kept(f"{name} <{address}>")


def in_the_text(*, inline: bool, kind: str, name: str) -> bool:
    """Whether an attachment is a picture shown in its message's text: a logo, a signature. Some
    programs mark every file as shown there (`inline`), so its media type (`kind`) decides, or
    its name where its sender knew no type."""
    kind = kind.partition(";")[0].strip().lower()
    if kind in ("", "application/octet-stream"):
        return inline and name.lower().endswith(_PICTURES)
    return inline and kind.startswith("image/")


def utc_second(moment: datetime) -> str:
    """The second `moment` is in: `2026-12-22T09:30:00Z`."""
    return moment.astimezone(UTC).replace(microsecond=0, tzinfo=None).isoformat() + "Z"


type Clock = Callable[[], float]  # seconds, on a clock that only goes forward


def pace(clock: Clock, seconds: float, late: HandlerError) -> Callable[[], None]:
    """What a step calls while it goes on: it raises `late` once `seconds` have gone by."""
    started = clock()

    def tick() -> None:
        if clock() - started > seconds:
            raise late

    return tick


class WellKnown(StrEnum):
    """The folders every mailbox has, whatever its language calls them."""

    INBOX = "inbox"
    SENT = "sentitems"
    DRAFTS = "drafts"
    DELETED = "deleteditems"
    JUNK = "junkemail"


@dataclass(frozen=True)
class Folder:
    key: str = field(repr=False)  # the server's own id of it
    name: str


class Kind(StrEnum):
    """What an attachment is; the value is how a person is told."""

    FILE = "a file"
    MESSAGE = "a message"
    LINK = "a link to a file elsewhere"
    OTHER = "of a kind toft does not know"


@dataclass(frozen=True, kw_only=True)
class Attachment:
    key: str = field(repr=False)
    name: str
    size: int | None  # as the server says it, which counts more than the file's own bytes
    kind: Kind
    picture: bool = False  # one shown in the message's text (`in_the_text`)


@dataclass(frozen=True, kw_only=True)
class Message:
    """A message, never its text. `key` is the server's id of it, the same as long as it is in
    the mailbox (Exchange Online) or in its folder (Exchange Web Services)."""

    key: str = field(repr=False)
    subject: str
    sender: str
    received: datetime  # in UTC
    held: tuple[Attachment, ...] | None = None  # its attachments; None: ask `attachments`
    whole: bool = True  # False: the subject may be cut short, and the sender lack an address


class Mailbox(Protocol):
    """One mailbox, open. Each step raises a `HandlerError` that says what failed and how to
    fix it."""

    def well_known(self, name: WellKnown) -> Folder: ...

    def folders(self, parent: Folder | None) -> Iterator[Folder]:
        """The folders in `parent`; at the mailbox's top for None."""

    def messages(
        self, folder: Folder, *, since: datetime | None, until: datetime | None
    ) -> Iterator[Message]:
        """The messages in `folder` itself, the newest first, from `since` until just before
        `until`. They come a page at a time, as they are read, with their attachments where the
        server gives them along. Whether a message has any is never the server's word alone: it
        says no of one whose attachments are all marked as part of its text. Read this to its
        end, or no further, before the next step."""

    def attachments(self, message: Message) -> Iterator[Attachment]:
        """A message's attachments, asked for by themselves, in the message's own order. A
        failure that is this message's own has one of the codes in `ITS_OWN`."""

    def read(self, message: Message, attachment: Attachment, sink: IO[bytes], room: int) -> int:
        """Write a file's bytes into `sink`, `room` at most, and give how many there were."""

    def close(self) -> None: ...
