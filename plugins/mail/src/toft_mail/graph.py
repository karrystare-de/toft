"""A mailbox in Exchange Online, read through Microsoft Graph (light: `toft.dispatch.http` sends
the requests).

- **Only GET.** Every request to Graph is a GET, which changes nothing in a mailbox: a message
  stays unread, and where it is. The one POST a job sends asks for its token, at `login_url`.
- **One place.** A page's link to the next (`@odata.nextLink`) is followed on Graph's own address
  only, and no page twice.
- **What comes is held to its limits and its shape**: an answer of too many bytes, or that is not
  what Graph's documentation says, is refused, and an id is sent back only when it can be one.
- **A list of messages is asked for with their attachments** (`$expand`, never their bytes).
  Microsoft documents that of one message alone, so where Graph refuses it, or sends more than it
  was asked for, the messages are listed plainly and each is asked for its attachments.
- A message's id is asked for as one that stays the same wherever the message is moved in the
  mailbox (`Prefer: IdType="ImmutableId"`), for its files are named after it.

Ported from debox dc3289409f21 (`modules/transfer/types/owa.py`), which asked the person for a
code while it ran and searched with Graph's `$search`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import IO, Any
from urllib.parse import quote

from toft.core.errors import HandlerError
from toft.dispatch.http import Answer, Body, Call, HttpClient
from toft_mail import errors
from toft_mail.configs import MailConfig
from toft_mail.errors import MailErrors
from toft_mail.mailbox import (
    Attachment,
    Clock,
    Folder,
    Kind,
    Message,
    WellKnown,
    cut,
    in_the_text,
    kept,
    named_address,
    pace,
    utc_second,
)
from toft_mail.query import label_of

IMMUTABLE_IDS = ("Prefer", 'IdType="ImmutableId"')
FOLDERS_A_PAGE = 100
MESSAGES_A_PAGE = 500  # Graph takes 1,000 at most
MESSAGES_ALONG = 100  # a page of them with their attachments
# as many attachments as this may be the first of more: a page of Graph's own holds ten where the
# request says nothing, and nothing says how many an expansion brings
FULL = 10
OF_AN_ATTACHMENT = "id,name,size,contentType,isInline"  # without it each comes with its bytes
MAX_PAGES = 10_000  # of one list: more than any mailbox a call may look through has
_ID = re.compile(r"[A-Za-z0-9_=+/-]{1,2048}")
_KINDS = {"file": Kind.FILE, "item": Kind.MESSAGE, "reference": Kind.LINK}
_LONG_AGO = datetime(1900, 1, 1, tzinfo=UTC)


class _NotAsAsked(Exception):
    """Graph gives a list of messages without their attachments, or with their bytes too."""


class GraphMailbox:
    """One mailbox, through `client`, whose requests all go to Graph's address, its times
    measured by `clock`."""

    def __init__(
        self,
        client: HttpClient,
        address: str,
        *,
        server: str,
        own: MailErrors,
        config: MailConfig,
        clock: Clock,
    ) -> None:
        self._client, self._server, self._own = client, server, own
        self._config, self._clock = config, clock
        self._tick = pace(clock, config.max_list_s, own.list_too_long(config))
        self._user = f"/users/{quote(address, safe='')}"
        self._along = True  # whether a list of messages brings their attachments

    @property
    def _profile(self) -> str:
        return self._client.profile

    # -- the seam (`toft_mail.mailbox.Mailbox`) ----------------------------------------------

    def well_known(self, name: WellKnown) -> Folder:
        query = (("$select", "id,displayName"),)
        target = self._client.target(f"{self._user}/mailFolders/{name}", query)
        try:
            return self._folder(self._get(target, "the mailbox"), "the mailbox")
        except HandlerError as exc:
            raise self._no_mailbox(exc) from None

    def folders(self, parent: Folder | None) -> Iterator[Folder]:
        path, place = f"{self._user}/mailFolders", "the mailbox's folders"
        if parent is not None:
            path = f"{path}/{_quoted(parent.key)}/childFolders"
        query = (("$select", "id,displayName"), ("$top", str(FOLDERS_A_PAGE)))
        try:
            for record in self._records(path, query, place):
                yield self._folder(record, place)
        except HandlerError as exc:
            raise (self._no_mailbox(exc) if parent is None else exc) from None

    def messages(
        self, folder: Folder, *, since: datetime | None, until: datetime | None
    ) -> Iterator[Message]:
        # Graph sorts by what the filter names first, and by nothing else (InefficientFilter)
        wanted = [f"receivedDateTime ge {utc_second(since or _LONG_AGO)}"]
        if until is not None:
            wanted.append(f"receivedDateTime lt {utc_second(until)}")
        query = (
            ("$filter", " and ".join(wanted)),
            ("$orderby", "receivedDateTime desc"),
            ("$select", "id,subject,from,receivedDateTime,hasAttachments"),
        )
        path, place = f"{self._user}/mailFolders/{_quoted(folder.key)}/messages", "the messages"
        given = set[str]()
        if self._along:
            along = (("$expand", f"attachments($select={OF_AN_ATTACHMENT})"),)
            top = (("$top", str(MESSAGES_ALONG)),)
            try:
                for record in self._records(path, query + along + top, place):
                    message = self._one(record, place, self._held(record, place))
                    given.add(message.key)
                    yield message
                return
            except _NotAsAsked:
                pass
            except HandlerError as exc:
                if exc.code not in ("HTTP_ERROR", "RESPONSE_TOO_LARGE"):
                    raise
            self._along = False
        for record in self._records(path, (*query, ("$top", str(MESSAGES_A_PAGE))), place):
            message = self._one(record, place, None)
            if message.key not in given:
                yield message

    def attachments(self, message: Message) -> Iterator[Attachment]:
        place = f"the attachments of message {label_of(message)}"
        query = (("$select", OF_AN_ATTACHMENT),)
        for record in self._records(f"{self._message(message)}/attachments", query, place):
            yield self._attachment(record, place)

    def read(self, message: Message, attachment: Attachment, sink: IO[bytes], room: int) -> int:
        path = f"{self._message(message)}/attachments/{_quoted(attachment.key)}/$value"
        name = f"`{cut(attachment.name)}`"
        late = errors.file_too_slow(self._profile, name, self._config)
        tick = pace(self._clock, self._config.max_file_s, late)  # over every try

        def save(answer: Answer, body: Body) -> int:
            sink.seek(0)  # a try that broke off left its beginning
            sink.truncate()
            for piece in body.chunks():
                tick()
                sink.write(piece)
            if not (answer.header("Content-Length") or answer.header("Transfer-Encoding")):
                raise self._own.incomplete(name)  # its end may be where the connection broke
            return body.size

        call = Call(method="GET", target=self._client.target(path), accept="*/*")
        return self._client.exchange(
            call,
            save,
            place=name,
            limit=room,
            raised_by="max_download_bytes",
            seconds=None,
        )

    def close(self) -> None:
        """Each request has a connection of its own."""

    # -- one request ---------------------------------------------------------------------------

    def _message(self, message: Message) -> str:
        return f"{self._user}/messages/{_quoted(message.key)}"

    def _records(
        self, path: str, query: tuple[tuple[str, str], ...], place: str
    ) -> Iterator[Mapping[str, Any]]:
        """The records of every page, asked for one at a time."""
        target, seen = self._client.target(path, query), set[str]()
        while True:
            seen.add(target)
            page = self._get(target, place)
            records = page.get("value")
            if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
                raise errors.unreadable(self._profile, place, "holds no list")
            yield from records
            link = page.get("@odata.nextLink")
            if link is None:
                return
            if not isinstance(link, str):
                raise errors.unreadable(self._profile, place, "has a next page that is no address")
            target = self._client.same_site(link, target, place, "a next page")
            if target in seen or len(seen) >= MAX_PAGES:
                raise self._own.no_last_page(place)

    def _get(self, target: str, place: str) -> Mapping[str, Any]:
        def whole(answer: Answer, body: Body) -> bytes:
            page = bytearray()
            for piece in body.chunks():
                self._tick()
                page += piece
            return bytes(page)

        self._tick()
        data = self._client.exchange(
            Call(method="GET", target=target),
            whole,
            place=place,
            limit=self._config.max_page_bytes,
            raised_by="max_page_bytes",
        )
        try:
            document = json.loads(data)
        except (ValueError, RecursionError):
            document = None
        if not isinstance(document, dict):
            raise errors.unreadable(self._profile, place, "is no JSON object")
        return document

    def _no_mailbox(self, exc: HandlerError) -> HandlerError:
        """The error for a mailbox's own address that is not there, or `exc` for any other."""
        if exc.code != "MAIL_NOT_FOUND":
            return exc
        return errors.mailbox_not_found(self._profile, self._server)

    # -- one record ----------------------------------------------------------------------------

    def _folder(self, record: Mapping[str, Any], place: str) -> Folder:
        return Folder(self._id(record, place), _text(record.get("displayName")))

    def _one(
        self, record: Mapping[str, Any], place: str, held: tuple[Attachment, ...] | None
    ) -> Message:
        return Message(
            key=self._id(record, place),
            subject=_text(record.get("subject")),
            sender=_sender(record.get("from")),
            received=self._moment(record.get("receivedDateTime"), place),
            held=held,
        )

    def _held(self, record: Mapping[str, Any], place: str) -> tuple[Attachment, ...] | None:
        """The attachments a message brought along; None when there may be more of them."""
        came: Sequence[Any] | None = record.get("attachments")
        if not isinstance(came, list) or not all(isinstance(one, dict) for one in came):
            raise _NotAsAsked
        if any("contentBytes" in one for one in came):
            raise _NotAsAsked
        some = record.get("hasAttachments") is True and not came
        if some or len(came) >= FULL or "attachments@odata.nextLink" in record:
            return None
        return tuple(self._attachment(one, place) for one in came)

    def _attachment(self, record: Mapping[str, Any], place: str) -> Attachment:
        name = _text(record.get("name"))
        return Attachment(
            key=self._id(record, place),
            name=name,
            size=_size(record.get("size")),
            kind=_kind(record.get("@odata.type")),
            picture=in_the_text(
                inline=record.get("isInline") is True,
                kind=_text(record.get("contentType")),
                name=name,
            ),
        )

    def _id(self, record: Mapping[str, Any], place: str) -> str:
        """A record's id, which goes into the next request's address."""
        given = record.get("id")
        if not isinstance(given, str) or not _ID.fullmatch(given):
            raise errors.unreadable(self._profile, place, "holds one without a usable id")
        return given

    def _moment(self, value: Any, place: str) -> datetime:
        try:
            moment = datetime.fromisoformat(value)
            return moment.replace(tzinfo=moment.tzinfo or UTC).astimezone(UTC)
        except (TypeError, ValueError, OverflowError):
            raise errors.unreadable(
                self._profile, place, "holds one that does not say when it came"
            ) from None


def _quoted(key: str) -> str:
    return quote(key, safe="")


def _text(value: Any) -> str:
    return kept(value) if isinstance(value, str) else ""


def _size(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _kind(value: Any) -> Kind:
    """`#microsoft.graph.fileAttachment`, with or without its #."""
    name = _text(value).rpartition(".")[2]
    return _KINDS.get(name.removesuffix("Attachment"), Kind.OTHER)


def _sender(value: Any) -> str:
    address = value.get("emailAddress") if isinstance(value, dict) else None
    if not isinstance(address, dict):
        return ""
    return named_address(_text(address.get("name")), _text(address.get("address")))
