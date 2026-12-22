"""A mailbox a test fills, and the ids a server would give what is in it. The fake servers
(`graph_server.py`, `ews_server.py`) each answer from one, in their own language."""

from __future__ import annotations

import base64
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

MAILBOX = "ann@example.com"
ANN = ("Ann Example", MAILBOX)
WELL_KNOWN = {
    "inbox": "Inbox",
    "sentitems": "Sent Items",
    "drafts": "Drafts",
    "deleteditems": "Deleted Items",
    "junkemail": "Junk Email",
}


@dataclass
class File:
    """An attachment. `kind` is what it is: a file, a message or a link to one elsewhere."""

    name: str | None
    data: bytes = b"id\n1\n"
    kind: Literal["file", "item", "reference"] = "file"
    inline: bool = False
    type: str = "application/octet-stream"
    says: int | None = None  # the size a server gives, where that is a lie

    @property
    def size(self) -> int:
        """What a server says: it counts more than the file's own bytes."""
        return len(self.data) + 180 if self.says is None else self.says


@dataclass
class Mail:
    subject: str | None = "Hello"
    files: list[File] = field(default_factory=list)
    received: str = "2026-12-04T09:15:00Z"
    sender: tuple[str, str] = ANN
    number: int = 0  # its place in the world, set as it is added
    trouble: str = ""  # what an Exchange server can't give it for, as a name of its own

    @property
    def at(self) -> datetime:
        return datetime.fromisoformat(self.received).astimezone(UTC)

    @property
    def id(self) -> str:
        return an_id("message", str(self.number))

    @property
    def has_attachments(self) -> bool:
        """As Exchange says it, which counts none that is marked as part of the text."""
        return any(not f.inline for f in self.files)


def an_id(*parts: str) -> str:
    return "AAMk" + base64.urlsafe_b64encode("/".join(parts).encode()).decode()


class World:
    """Folders by path (`Inbox/Invoices`), each with its messages. Those every mailbox has are
    there from the start; `call_it` gives one another name, as another language does."""

    def __init__(self) -> None:
        self.folders: dict[tuple[str, ...], list[Mail]] = {(n,): [] for n in WELL_KNOWN.values()}
        self.names: dict[str, str] = dict(WELL_KNOWN)
        self._count = 0
        self.after_a_page: list[Callable[[], None]] = []  # what happens as the next pages are read
        self.endless = False  # no page of messages is the last, though none holds any more

    def folder(self, *path: str) -> list[Mail]:
        for depth in range(1, len(path) + 1):
            self.folders.setdefault(path[:depth], [])
        return self.folders[path]

    def add(self, *mails: Mail, folder: tuple[str, ...] = ("Inbox",)) -> None:
        for mail in mails:
            self._count += 1
            mail.number = self._count
            self.folder(*folder).append(mail)

    def call_it(self, known: str, name: str) -> None:
        was, self.names[known] = self.names[known], name
        self.folders = {
            (name, *path[1:]) if path[0] == was else path: mails
            for path, mails in self.folders.items()
        }

    def page_read(self) -> None:
        """A server gave a page of messages."""
        if self.after_a_page:
            self.after_a_page.pop(0)()

    # -- what a server looks up -------------------------------------------------------------

    def path_of(self, key: str) -> tuple[str, ...] | None:
        if key in self.names:
            return (self.names[key],)
        return next((p for p in self.folders if an_id("folder", *p) == key), None)

    def inside(self, path: tuple[str, ...]) -> list[tuple[str, ...]]:
        return [p for p in self.folders if len(p) == len(path) + 1 and p[: len(path)] == path]

    def mails(self) -> Iterator[Mail]:
        for held in self.folders.values():
            yield from held

    def mail(self, key: str) -> Mail | None:
        return next((m for m in self.mails() if m.id == key), None)

    def file(self, mail: Mail, key: str) -> File | None:
        return next(
            (f for n, f in enumerate(mail.files) if an_id("file", str(mail.number), str(n)) == key),
            None,
        )
