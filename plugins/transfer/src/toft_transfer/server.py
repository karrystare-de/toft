"""An SFTP server as this plugin sees one: what `types/sftp` does with paramiko, and what a test
does without a network (light: no driver).

An `Ssh` makes one connection. The connection shows the server's key before anything of the
owner's is sent, and it is `toft_transfer.engines` that compares it, then logs in. Each step has
a time limit of its own, whatever the server sends or does not. Nothing here follows a link,
tries anything twice or decides what is allowed.

What a server says is told by a `Trouble` and the error's type, never in its own words: they are
the server's text.
"""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from toft_transfer.credentials import Credential


@dataclass(frozen=True)
class HostKey:
    """The key a server proves it holds, and its fingerprint as ssh-keygen writes it."""

    kind: str
    blob: bytes = field(repr=False)

    @property
    def fingerprint(self) -> str:
        digest = base64.b64encode(hashlib.sha256(self.blob).digest()).decode()
        return "SHA256:" + digest.rstrip("=")


class Kind(StrEnum):
    """What a name on the server is. A link is never followed."""

    FILE = "file"
    FOLDER = "folder"
    LINK = "link"
    OTHER = "other"  # a device, a pipe, a socket
    UNKNOWN = "unknown"  # the server does not say


@dataclass(frozen=True, slots=True)
class Entry:
    """One name in a folder, as the server says it: nothing of it is trusted. A byte of the
    name that is no UTF-8 text is a lone surrogate (`surrogateescape`), in paths too."""

    name: str
    kind: Kind
    size: int | None = None
    modified: int | None = None  # seconds since 1970, UTC


class OpenFile(Protocol):
    """A file open to read: what the server says of the open file itself."""

    @property
    def kind(self) -> Kind: ...

    @property
    def size(self) -> int | None: ...

    def chunks(self) -> Iterator[bytes]:
        """Its bytes in order, for as long as the server gives them: past `size` too."""


class Sftp(Protocol):
    """The files of a server someone is logged in to. Paths have `/`; one with none in front
    starts at the login's own folder."""

    def real_path(self, path: str) -> str: ...

    def look(self, path: str) -> Entry:
        """What is at `path` itself, a link included."""

    def folder(self, path: str, most: int, seconds: float) -> list[Entry]:
        """Every name in the folder but `.` and `..`; TOO_MANY past `most` of them, TOO_LONG
        after `seconds`."""

    def open(self, path: str) -> AbstractContextManager[OpenFile]: ...


class Connection(Protocol):
    @property
    def host_key(self) -> HostKey:
        """The server's key, proven while connecting. Nothing else was sent yet."""

    def login(self, user: str, loaded: Any) -> None: ...

    def sftp(self) -> Sftp: ...

    def close(self) -> None: ...


class Ssh(Protocol):
    def load(self, credential: Credential) -> Any:
        """The credential made ready for `login`: a private key read, from memory alone."""

    def connect(self, host: str, port: int) -> Connection: ...


class Trouble(StrEnum):
    """Why a step failed."""

    UNREACHABLE = "unreachable"  # no such host, no route, refused
    TIMEOUT = "timeout"
    BROKEN = "broken"  # dropped, or no SSH or SFTP at all
    INCOMPATIBLE = "incompatible"  # no algorithm both sides have
    KEY_LOCKED = "key_locked"  # a private key whose passphrase is missing or wrong
    KEY_UNREADABLE = "key_unreadable"
    LOGIN = "login"  # the user, password or key was not accepted
    LOGIN_KIND = "login_kind"  # the server takes no login of this kind
    SECOND_STEP = "second_step"  # it wants another after this one
    NO_SFTP = "no_sftp"
    MISSING = "missing"  # nothing at that path
    DENIED = "denied"
    REFUSED = "refused"  # any other no of the server's
    TOO_MANY = "too_many"  # names in a folder
    TOO_LONG = "too_long"  # a folder's listing, though it goes on


class ServerFailed(Exception):
    """A step that failed: `trouble`, and the error's type in Python's words, never its
    message."""

    def __init__(self, trouble: Trouble, error: str) -> None:
        super().__init__(trouble.value)
        self.trouble, self.error = trouble, error
