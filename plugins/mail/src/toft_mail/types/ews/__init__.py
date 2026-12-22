"""A mailbox on an organisation's own Exchange servers, read through Exchange Web Services with
exchangelib (the only code that imports it), signed in to with a password over NTLM.

- **Only reads.** It asks for folders, messages and attachments, and `guarded.Watch` stops any
  other request before it is sent: exchangelib can also move, answer and delete.
- **No question asked first.** The server's address is the profile's: exchangelib would look for
  it by itself (autodiscover), in places the profile does not name.
- **The server's own elements** are read here, not exchangelib's objects of them.
- **A message is asked for twice**: `FindItem` finds a folder's messages, and gives of a sender the
  name alone, of a subject its first 255 characters, and no attachments; one `GetItem` then gives
  these for a page of them.
- A message's id is one of its folder: moved to another, it is another message to toft.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from itertools import batched
from typing import IO, TYPE_CHECKING, Any

from toft.core.errors import HandlerError
from toft_mail import errors
from toft_mail.mailbox import (
    ITS_OWN,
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
)
from toft_mail.query import label_of
from toft_mail.types.ews import guarded

if TYPE_CHECKING:
    from toft_mail.configs import MailConfig
    from toft_mail.engines import EwsProfile
    from toft_mail.errors import EwsErrors

MESSAGES_A_PAGE = 100  # as many as exchangelib asks for by their ids at once
FOLDERS_A_PAGE = 500
MAX_PAGES = 10_000  # of one list: more than any mailbox a call may look through has
PREFACE = 1024 * 1024  # bytes an answer with a file may have before the file's first
_T = "{http://schemas.microsoft.com/exchange/services/2006/types}"
_KINDS = {
    f"{_T}FileAttachment": Kind.FILE,
    f"{_T}ItemAttachment": Kind.MESSAGE,
    f"{_T}ReferenceAttachment": Kind.LINK,
}
# what else a mail folder may hold, which nobody sent
_NO_MESSAGES = {f"{_T}{kind}" for kind in ("CalendarItem", "Contact", "DistributionList", "Task")}

# exchangelib logs what it asked and what a server said to it: none of that is for a run's log
logging.getLogger("exchangelib").setLevel(logging.CRITICAL + 1)


class EwsMailbox:
    """`toft_mail.mailbox.Mailbox` over exchangelib, its times measured by `clock`."""

    def __init__(
        self,
        profile: EwsProfile,
        password: str,
        *,
        own: EwsErrors,
        config: MailConfig,
        clock: Clock,
    ) -> None:
        settings = profile.settings
        self._profile, self._own = profile.name, own
        self._config, self._clock = config, clock
        self._tick = pace(clock, config.max_list_s, own.list_too_long(config))
        self._watch = guarded.Watch(settings.site, own, profile.config.timeout_s)
        try:
            self._account = guarded.connected(
                self._watch, settings.mailbox, settings.user, password
            )
            self._services = guarded.services()
        except ModuleNotFoundError:
            raise errors.driver_missing() from None
        except (guarded.Unfamiliar, ImportError, AttributeError, TypeError) as exc:
            raise self._unfamiliar(exc) from None

    # -- the seam ------------------------------------------------------------------------------

    def well_known(self, name: WellKnown) -> Folder:
        service = self._services.folder(account=self._account)
        try:
            with self._listing("the mailbox"):
                (found,) = self._elements(
                    service.call(
                        folders=[self._place(name)],
                        additional_fields=_folder_fields(),
                        shape="IdOnly",
                    )
                )
                return _folder(found)
        except HandlerError as exc:
            if exc.code != "MAIL_NOT_FOUND":
                raise
            server = self._watch.site.netloc
            raise errors.own_mailbox_not_found(self._profile, server) from None

    def folders(self, parent: Folder | None) -> Iterator[Folder]:
        service = self._services.folders(account=self._account, page_size=FOLDERS_A_PAGE)
        place = self._place("msgfolderroot" if parent is None else parent)
        with self._listing("the mailbox's folders"):
            for found in self._elements(
                service.call(
                    folders=[place],
                    additional_fields=_folder_fields(),
                    restriction=None,
                    shape="IdOnly",
                    depth="Shallow",
                    max_items=None,
                    offset=0,
                )
            ):
                yield _folder(found)

    def messages(
        self, folder: Folder, *, since: datetime | None, until: datetime | None
    ) -> Iterator[Message]:
        place = self._place(folder)
        fields = _message_fields("subject", "author", "datetime_received")
        service = self._services.messages(account=self._account, page_size=MESSAGES_A_PAGE)
        with self._listing("the messages"):
            found = self._elements(
                service.call(
                    folders=[place],
                    additional_fields=fields,
                    restriction=_restriction(place, since, until),
                    order_fields=_newest_first(),
                    shape="IdOnly",
                    query_string=None,
                    depth="Shallow",
                    calendar_view=None,
                    max_items=None,
                    offset=0,
                )
            )
            for page in batched(found, MESSAGES_A_PAGE):
                messages = [m for element in page if (m := _message(element)) is not None]
                if messages:
                    yield from self._filled(messages)

    def _filled(self, found: list[Message]) -> Iterator[Message]:
        """`found` with what its search does not give: a sender's address, a long subject's end,
        the attachments. A message the server can't give so stays as it was found."""
        along = True
        try:
            whole = self._by_id(found, "subject", "author", "attachments")
        except HandlerError as exc:
            if exc.code != "RESPONSE_TOO_LARGE":
                raise
            along, whole = False, self._by_id(found, "subject", "author")
        for message, one in zip(found, whole, strict=True):
            if isinstance(one, Exception):
                told = self._told(one, "the messages")
                if told.code not in ITS_OWN:
                    raise told from None
                yield replace(message, whole=False)
            else:
                yield replace(
                    message,
                    subject=kept(_text(one, "Subject")),
                    sender=_sender(one),
                    held=tuple(_held(one)) if along else None,
                )

    def _by_id(self, found: Iterable[Message], *fields: str) -> list[Any]:
        """What the server gives for each message of `found`, in their order: its element, or
        the error it could not be given for."""
        from exchangelib.properties import ItemId

        service = self._services.message(account=self._account)
        items = [ItemId(id=message.key) for message in found]
        answer = service.call(
            items=items, additional_fields=_message_fields(*fields), shape="IdOnly"
        )
        return list(self._answers(answer))

    def attachments(self, message: Message) -> Iterator[Attachment]:
        with self._listing(f"the attachments of message {label_of(message)}"):
            (found,) = self._by_id([message], "attachments")
            if isinstance(found, Exception):
                raise found
            yield from _held(found)

    def read(self, message: Message, attachment: Attachment, sink: IO[bytes], room: int) -> int:
        from exchangelib.attachments import AttachmentId

        name, watch, size = f"`{cut(attachment.name)}`", self._watch, 0
        service = self._services.content(account=self._account)
        limit = PREFACE + room // 3 * 4 + 4  # base64 is four thirds of the file
        late = errors.file_too_slow(self._profile, name, self._config)
        with self._asking(name):
            watch.asking(
                name,
                limit,
                "max_download_bytes",
                pace(self._clock, self._config.max_file_s, late),
                preface=PREFACE,  # all that comes before the file is kept in memory
            )
            with closing(service.stream_file_content(AttachmentId(id=attachment.key))) as pieces:
                for piece in pieces:
                    self._seen()
                    watch.preface = None
                    size += len(piece)
                    if size > room:
                        raise errors.too_much(self._profile, name)
                    sink.write(piece)
        return size

    def close(self) -> None:
        self._account.protocol.close()

    # -- one step --------------------------------------------------------------------------------

    @contextmanager
    def _listing(self, place: str) -> Iterator[None]:
        """A step that lists something: each answer a page, and all of them in time."""
        with self._asking(place):
            most = self._config.max_page_bytes
            self._watch.asking(place, most, "max_page_bytes", self._tick, pages=MAX_PAGES)
            yield

    @contextmanager
    def _asking(self, place: str) -> Iterator[None]:
        """A step that asks the server for something: tell what fails in it."""
        try:
            yield
        except (HandlerError, guarded.NotARead):
            raise
        except Exception as exc:  # whatever exchangelib, requests or a parser makes of an answer
            raise self._told(exc, place) from None

    def _elements(self, answer: Iterable[Any]) -> Iterator[Any]:
        """The elements of an answer that holds nothing else."""
        for found in self._answers(answer):
            if isinstance(found, Exception):
                raise found
            yield found

    def _answers(self, answer: Iterable[Any]) -> Iterator[Any]:
        """The elements of an answer; exchangelib puts an error among them, in the place of what
        it is about."""
        for found in answer:
            self._seen()
            if not isinstance(found, Exception) and not hasattr(found, "tag"):
                raise ValueError("an answer without what was asked for")
            yield found

    def _seen(self) -> None:
        """Whether the answer read now is one the watch let through and held to its limits."""
        if not self._watch.answered:
            raise guarded.Unfamiliar("an answer to a request the watch never saw")

    def _unfamiliar(self, exc: Exception) -> HandlerError:
        return errors.driver_unfamiliar(self._profile, guarded.version(), type(exc).__name__)

    def _told(self, exc: Exception, place: str) -> HandlerError:
        """The error for what exchangelib raised, by its type: its words are the server's."""
        from exchangelib import errors as theirs

        own, name, status = self._own, type(exc).__name__, self._watch.status
        ours = isinstance(exc, (guarded.Unfamiliar, ImportError))
        if ours or (not self._watch.sent and isinstance(exc, (AttributeError, TypeError))):
            return self._unfamiliar(exc)  # it was called as another version of it is
        match exc:
            case guarded.NoLastPage():
                return own.no_last_page(place)
            case _ if 300 <= status < 400:
                return own.redirected(place, status, "POST")
            case _ if status not in (0, 200, 401, 500):  # a fault of Exchange's comes with 500
                return own.status_refused(place, status, login=True)
            case _ if status == 401:
                return errors.password_refused(self._profile, self._watch.site.netloc)
            case (
                theirs.ErrorPasswordExpired()
                | theirs.ErrorPasswordChangeRequired()
                | theirs.ErrorAccountDisabled()
                | PermissionError()  # it asks for a login, and has no NTLM one
            ):
                return errors.password_refused(self._profile, self._watch.site.netloc)
            case theirs.ErrorAccessDenied():
                return own.status_refused(place, 403, login=True)
            case (
                theirs.ErrorNonExistentMailbox()
                | theirs.ErrorItemNotFound()
                | theirs.ErrorFolderNotFound()
                | theirs.ErrorInvalidIdMalformed()
            ):
                return errors.own_not_found(self._profile, place)
            case theirs.ErrorServerBusy() | theirs.ErrorExceededConnectionCount():
                return own.status_refused(place, 429, login=True)
            case theirs.ResponseMessageError():
                return errors.exchange_failed(self._profile, place, name)
            case _ if status == 500:
                return own.status_refused(place, status, login=True)
        why = f"is not what Exchange sends, or broke off ({name}, exchangelib {guarded.version()})"
        return errors.unreadable(self._profile, place, why)

    def _place(self, at: Folder | str) -> Any:
        """A folder as exchangelib takes one: by its id, or one every mailbox has by its name."""
        from exchangelib.folders import Folder as Place
        from exchangelib.properties import DistinguishedFolderId, FolderId, Mailbox

        if isinstance(at, Folder):
            return Place(_id=FolderId(id=at.key))
        mailbox = Mailbox(email_address=self._account.primary_smtp_address)
        return Place(_distinguished_id=DistinguishedFolderId(id=str(at), mailbox=mailbox))


# -- what is asked for ---------------------------------------------------------------------------


def _message_fields(*names: str) -> list[Any]:
    from exchangelib import Message as Item
    from exchangelib.fields import FieldPath

    return [FieldPath(field=Item.get_field_by_fieldname(name)) for name in names]


def _folder_fields() -> list[Any]:
    from exchangelib.fields import FieldPath
    from exchangelib.folders import Folder as Place

    return [FieldPath(field=Place.get_field_by_fieldname("name"))]


def _newest_first() -> list[Any]:
    from exchangelib.fields import FieldOrder

    (received,) = _message_fields("datetime_received")
    return [FieldOrder(field_path=received, reverse=True)]


def _restriction(place: Any, since: datetime | None, until: datetime | None) -> Any:
    from exchangelib import EWSDateTime, Q
    from exchangelib.restriction import Restriction

    wanted: dict[str, Any] = {}
    if since is not None:
        since = since.astimezone(UTC).replace(microsecond=0)
        wanted["datetime_received__gte"] = EWSDateTime.from_datetime(since)
    if until is not None:
        wanted["datetime_received__lt"] = EWSDateTime.from_datetime(until.astimezone(UTC))
    if not wanted:
        return None
    return Restriction(Q(**wanted), folders=[place], applies_to=Restriction.ITEMS)


# -- what comes ------------------------------------------------------------------------------------


def _text(element: Any, *path: str) -> str:
    found = element.find("/".join(f"{_T}{name}" for name in path))
    return "" if found is None else (found.text or "")


def _key(element: Any, name: str) -> str:
    """The id in `element`, which goes into the next request."""
    key = element.find(f"{_T}{name}").get("Id")
    if not key:
        raise ValueError("an element without its id")
    return str(key)


def _folder(element: Any) -> Folder:
    return Folder(_key(element, "FolderId"), kept(_text(element, "DisplayName")))


def _message(element: Any) -> Message | None:
    """A message as it is found; None for what is none: a contact kept in a mail folder."""
    if element.tag in _NO_MESSAGES:
        return None
    moment = datetime.fromisoformat(_text(element, "DateTimeReceived"))
    return Message(
        key=_key(element, "ItemId"),
        subject=kept(_text(element, "Subject")),
        sender=_sender(element),
        received=moment.replace(tzinfo=moment.tzinfo or UTC).astimezone(UTC),
    )


def _sender(element: Any) -> str:
    who = ("From", "Mailbox")
    name, address = _text(element, *who, "Name"), _text(element, *who, "EmailAddress")
    if name and _text(element, *who, "RoutingType") == "EX":
        address = ""  # Exchange's own name of someone (/O=ORG/OU=...): no address to write to
    return named_address(name, address)


def _held(element: Any) -> Iterator[Attachment]:
    held = element.find(f"{_T}Attachments")
    return map(_attachment, () if held is None else held)


def _attachment(element: Any) -> Attachment:
    size, name = _text(element, "Size"), kept(_text(element, "Name"))
    return Attachment(
        key=_key(element, "AttachmentId"),
        name=name,
        size=int(size) if size.isascii() and size.isdigit() else None,
        kind=_KINDS.get(element.tag, Kind.OTHER),
        picture=in_the_text(
            inline=_text(element, "IsInline") == "true",
            kind=_text(element, "ContentType"),
            name=name,
        ),
    )
