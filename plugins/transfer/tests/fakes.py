"""A fake SFTP server behind the plugin's own seam (`toft_transfer.server`): no driver, no
network and no waiting. A test fills `files` (a path to its bytes, or to a `Node` that is
something else or lies about itself); the server keeps what reached it, in order (`seen`), so a
test can say that nothing was sent after a refusal. It refuses what paramiko does: another
password than `password`, files before a login, and anything once the connection is closed
(`test_seam.py` asks both the same)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from toft_transfer.credentials import Credential, Password, PrivateKey
from toft_transfer.server import Entry, HostKey, Kind, ServerFailed, Trouble

KEY = HostKey("ssh-ed25519", b"the server's own key")
OTHER_KEY = HostKey("ssh-ed25519", b"another server's key")
NOON = 1_796_212_800  # 2026-12-02T12:00:00Z
UNSAID = object()


@dataclass
class Node:
    """A thing on the server. `chunks` is what reading it gives (default: `data` in pieces),
    an exception among them raised by the read that reaches it; `size` and `kind` are what the
    server says of it."""

    data: bytes = b""
    kind: Kind = Kind.FILE
    size: Any = UNSAID
    chunks: Any = None
    opens_as: Kind | None = None  # what the open file is, when that differs
    refuses: Trouble | None = None  # opening it fails so

    def said(self) -> int | None:
        return len(self.data) if self.size is UNSAID else self.size

    def pieces(self) -> Iterator[bytes]:
        given = [self.data[i : i + 5] for i in range(0, len(self.data), 5)]
        for piece in given if self.chunks is None else self.chunks:
            if isinstance(piece, BaseException):
                raise piece
            yield piece


@dataclass
class FakeOpen:
    kind: Kind
    size: int | None
    node: Node
    server: FakeServer

    def chunks(self) -> Iterator[bytes]:
        for piece in self.node.pieces():
            self.server.sent_bytes += len(piece)
            yield piece


@dataclass
class FakeServer:
    """The `Ssh` every job gets, and the one connection it makes."""

    files: dict[str, bytes | Node] = field(default_factory=dict)
    folders: set[str] = field(default_factory=set)
    home: str = "/home/ann"
    host_key: HostKey = KEY
    # a step's name -> how it fails, or a bug's own exception
    fails: dict[str, Trouble | BaseException] = field(default_factory=dict)
    seen: list[tuple[str, Any]] = field(default_factory=list)
    credentials: list[Credential] = field(default_factory=list)
    limits: list[tuple[int, float]] = field(default_factory=list)  # each listing's
    extra: list[Entry] = field(default_factory=list)  # what every folder says it holds too
    password: str = "pw"
    sent_bytes: int = 0
    open_connections: int = 0
    logged_in: bool = False

    # -- Ssh and its connection --

    def load(self, credential: Credential) -> Credential:
        self._step("load", type(credential).__name__)
        return credential

    def connect(self, host: str, port: int) -> FakeServer:
        self._step("connect", (host, port))
        self.open_connections += 1
        return self

    def login(self, user: str, loaded: Any) -> None:
        self.credentials.append(loaded)
        self._step("login", user)
        if isinstance(loaded, Password) and loaded.text != self.password:
            raise ServerFailed(Trouble.LOGIN, "AuthenticationException")
        self.logged_in = True

    def sftp(self) -> FakeServer:
        self._step("sftp", None)
        if not self.logged_in:
            raise ServerFailed(Trouble.NO_SFTP, "SSHException")
        return self

    def close(self) -> None:
        self.open_connections, self.logged_in = max(0, self.open_connections - 1), False

    # -- Sftp --

    def real_path(self, path: str) -> str:
        self._step("real_path", path)
        return self._full(path)

    def look(self, path: str) -> Entry:
        self._step("look", path)
        node, full = self._node(path), self._full(path)
        return Entry(full.rpartition("/")[2], node.kind, node.said(), NOON)

    def folder(self, path: str, most: int, seconds: float) -> list[Entry]:
        self._step("folder", path)
        self.limits.append((most, seconds))
        full = self._full(path)
        if self._node(path).kind is not Kind.FOLDER:
            raise ServerFailed(Trouble.MISSING, "FileNotFoundError")
        inside = full.rstrip("/") + "/"
        names: dict[str, Entry] = {}
        for at, thing in [
            *self.files.items(),
            *((f, Node(kind=Kind.FOLDER)) for f in self.folders),
        ]:
            at = self._full(at)
            if at.startswith(inside) and "/" not in at[len(inside) :]:
                node = thing if isinstance(thing, Node) else Node(thing)
                names[at] = Entry(at[len(inside) :], node.kind, node.said(), NOON)
        entries = [*names.values(), *self.extra]
        if len(entries) > most:
            raise ServerFailed(Trouble.TOO_MANY, "")
        return entries

    @contextmanager
    def open(self, path: str) -> Iterator[FakeOpen]:
        self._step("open", path)
        node = self._node(path)
        if node.refuses is not None:
            raise ServerFailed(node.refuses, "OSError")
        yield FakeOpen(node.opens_as or node.kind, node.said(), node, self)

    # -- what the tests ask --

    def steps(self, name: str) -> list[Any]:
        return [what for step, what in self.seen if step == name]

    def _step(self, name: str, what: Any) -> None:
        if name not in ("load", "connect") and not self.open_connections:
            raise ServerFailed(Trouble.BROKEN, "ConnectionAbortedError")
        self.seen.append((name, what))
        how = self.fails.get(name)
        if isinstance(how, BaseException):
            raise how
        if how is not None:
            raise ServerFailed(how, "SomeError")

    def _full(self, path: str) -> str:
        full = path if path.startswith("/") else f"{self.home}/{path}"
        return full.removesuffix("/.").rstrip("/") or "/"

    def _node(self, path: str) -> Node:
        full = self._full(path)
        for at, thing in self.files.items():
            if self._full(at) == full:
                return thing if isinstance(thing, Node) else Node(thing)
        known = {self.home, "/", *(self._full(f) for f in self.folders)}
        known |= {self._full(at).rpartition("/")[0] for at in self.files}
        if full in known:
            return Node(kind=Kind.FOLDER, size=None)
        raise ServerFailed(Trouble.MISSING, "FileNotFoundError")


def private_key(credential: Credential) -> PrivateKey:
    assert isinstance(credential, PrivateKey)
    return credential
