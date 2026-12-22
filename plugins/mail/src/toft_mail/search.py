"""Which messages a call means, and which of their attachments (light: the mailbox is asked
through `toft_mail.mailbox`).

Everything a server says is counted as it comes, never after: the messages looked through, the
attachments of each. The server is asked for the messages since a moment; that moment is compared
again here, to the microsecond, and the query is matched here alone.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from itertools import islice

from toft.core.errors import HandlerError
from toft.core.names import same_name_key
from toft.dispatch.files import safe_name
from toft_mail import errors
from toft_mail.configs import MailConfig
from toft_mail.folders import find_folder, folder_parts
from toft_mail.mailbox import ITS_OWN, Attachment, Folder, Kind, Mailbox, Message, cut
from toft_mail.params import MessageParams
from toft_mail.query import (
    Day,
    Query,
    label_of,
    name_matches,
    named_days,
    parse_query,
    parse_since,
    validate_attachment,
)

MAX_ATTACHMENTS = 1_000  # of one message
MAX_FOUND = 100_000  # in all the messages of a call, the ones already there included
MAX_TOLD_OF = 1_000  # attachments a call leaves out that are kept to tell of


@dataclass(frozen=True)
class Wanted:
    """The messages a call asks for, as its params say it: read once in the plan, to refuse
    what can't be, and again in the job."""

    folder: str
    since: datetime | None
    query: Query | None
    days: tuple[Day, ...]  # the messages named one by one
    by_name: bool  # whether the operation takes messages so

    @classmethod
    def of(cls, params: MessageParams) -> Wanted:
        """INVALID_PARAMS for params no message can match."""
        folder_parts(params.folder)
        messages = getattr(params, "messages", ())
        if messages and (params.since is not None or params.query is not None):
            raise errors.invalid(
                "`messages` is given with `since` or `query`, and says already which they are",
                "Give --messages alone, or --since and --query.",
            )
        validate_attachment(getattr(params, "attachment", None))
        since, query = parse_since(params.since), parse_query(params.query)
        by_name = hasattr(params, "messages")
        return cls(params.folder, since, query, named_days(messages), by_name)

    @property
    def fewer(self) -> str:
        """How the call may ask for fewer messages, in options it has: a hint's sentence, with no
        full stop."""
        if self.days:
            return "Name fewer messages in one call (--messages)"
        new = "Look at new messages only (--since 7d)"
        if self.since is not None:
            new = "Look at newer messages only (a later --since)"
        names = ", or name them (--messages, as toft mail list shows them)"
        return new + (names if self.by_name else "")


@dataclass(frozen=True)
class Found:
    """An attachment that is a file, to download. `label` is its message's, and its place among
    those of its name there, so no two of a mailbox's files have both name and label."""

    message: Message
    attachment: Attachment
    label: str

    @property
    def name(self) -> str:
        return self.attachment.name

    @property
    def size(self) -> int | None:
        return self.attachment.size

    @property
    def told(self) -> str:
        """What a person knows it by: its name, and the message's subject."""
        return f"{cut(self.name)} ({cut(self.message.subject) or 'no subject'})"


@dataclass
class Gathered:
    """The attachments of a call's messages: those to download, and why others are not."""

    found: int = 0  # the messages
    messages: int = 0  # those of them with an attachment, whatever it is
    files: list[Found] = field(default_factory=list)
    names: list[str] = field(default_factory=list)  # the first files the pattern leaves out
    others: list[str] = field(default_factory=list)  # the first no files: a message, a link
    no_files: int = 0  # how many of those there are
    pictures: int = 0
    lost: list[HandlerError] = field(default_factory=list)


class Search:
    """One call's look into a mailbox."""

    def __init__(self, box: Mailbox, profile: str, wanted: Wanted, config: MailConfig) -> None:
        self._box, self._profile, self._wanted, self._config = box, profile, wanted, config
        self.looked = 0  # messages looked through
        self.unsure: list[str] = []  # the labels of those the query may match all the same

    def messages(self) -> Iterator[Message]:
        """The messages wanted, the newest first, as they are found."""
        folder = find_folder(self._box, self._profile, self._wanted.folder)
        if self._wanted.days:
            yield from self._named(folder)
            return
        since, query = self._wanted.since, self._wanted.query
        for message in self._look(folder, since, None):
            if since is not None and message.received < since:
                continue
            if query is None or query.matches(message):
                yield message
            elif not message.whole:
                self.unsure.append(label_of(message))

    def _named(self, folder: Folder) -> Iterator[Message]:
        """The messages the call names; MESSAGE_NOT_FOUND when one is not in the folder."""
        missing: set[str] = set()
        for day in self._wanted.days:
            left = set(day.labels)
            for message in self._look(folder, day.start, day.end):
                if (label := label_of(message)) in day.labels:
                    left.discard(label)
                    yield message
            missing |= left
        if missing:
            raise errors.messages_not_found(self._profile, self._wanted.folder, sorted(missing))

    def _look(
        self, folder: Folder, since: datetime | None, until: datetime | None
    ) -> Iterator[Message]:
        """The folder's messages, each once: one that arrives meanwhile comes first and moves the
        last of a page to the next, where the server gives it again."""
        seen: set[str] = set()
        for message in self._box.messages(folder, since=since, until=until):
            self.looked += 1
            if self.looked > (most := self._config.max_messages):
                raise errors.too_many_messages(
                    self._profile, self._wanted.folder, most, self._wanted.fewer
                )
            if message.key not in seen:
                seen.add(message.key)
                yield message

    def gather(self, pattern: str | None) -> Gathered:
        """The attachments of the messages wanted: with a `pattern`, the files whose name is or
        matches it; without, every file but the pictures shown in a message's text. The files of
        the newest message come first. A message whose attachments can't be listed fails alone
        (`lost`)."""
        out, later = Gathered(), []
        for message in self.messages():
            out.found += 1
            if message.held is None:
                later.append(message)  # once the list is read: a mailbox does one thing at a time
            else:
                self._add(message, pattern, out)
        for message in later:
            self._add(message, pattern, out)
        out.files.sort(key=lambda found: found.message.received, reverse=True)
        return out

    def _add(self, message: Message, pattern: str | None, out: Gathered) -> None:
        try:
            held = self.attachments(message)
        except HandlerError as exc:
            if exc.code not in ITS_OWN:
                raise  # the server, not the message
            out.messages += 1
            out.lost.append(exc)
            return
        out.messages += bool(held)
        for found in _labelled(replace(message, held=None), held):  # not all of them for each
            self._sort(found, pattern, out)
        if len(out.files) > MAX_FOUND:
            raise errors.too_many_found(self._profile, MAX_FOUND)

    def attachments(self, message: Message) -> Sequence[Attachment]:
        """A message's attachments, asked for unless they came along; TOO_MANY_ATTACHMENTS past
        MAX_ATTACHMENTS."""
        given = self._box.attachments(message) if message.held is None else message.held
        held = list(islice(given, MAX_ATTACHMENTS + 1))
        if len(held) > MAX_ATTACHMENTS:
            raise errors.too_many_attachments(self._profile, label_of(message), MAX_ATTACHMENTS)
        return held

    @staticmethod
    def _sort(found: Found, pattern: str | None, out: Gathered) -> None:
        kind = found.attachment.kind
        if pattern is not None and not name_matches(found.name, pattern):
            if kind is Kind.FILE and len(out.names) < MAX_TOLD_OF:
                out.names.append(found.name)
        elif kind is not Kind.FILE:
            out.no_files += 1
            if len(out.others) < MAX_TOLD_OF:
                out.others.append(f"{found.told} is {kind}")
        elif pattern is None and found.attachment.picture:
            out.pictures += 1
        else:
            out.files.append(found)


def _labelled(message: Message, held: Sequence[Attachment]) -> Iterator[Found]:
    """Each attachment with its label: the message's, and `-2`, `-3` for the next ones of one
    name, counted over them all so that a pattern changes no label."""
    seen: Counter[str] = Counter()
    for attachment in held:
        key = _name_key(attachment.name)
        seen[key] += 1
        label = label_of(message)
        yield Found(message, attachment, label if seen[key] == 1 else f"{label}-{seen[key]}")


def _name_key(name: str) -> str:
    """What two attachments that would be written to one file have in common."""
    try:
        return same_name_key(safe_name(name))
    except HandlerError:  # it can be no file's name, and is refused when it is downloaded
        return name
