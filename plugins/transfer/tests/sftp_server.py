"""A disposable SFTP server for the integration tests: paramiko's own server classes, in this
process, on 127.0.0.1 with a free port and a host key made for the test. `Honest` serves a
folder; `Hostile` speaks the protocol by hand, and lies in the way its `case` says."""

from __future__ import annotations

import contextlib
import os
import socket
import stat
import struct
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import paramiko
from paramiko import SFTPAttributes, SFTPHandle, SFTPServerInterface

PASSWORD = "pw-marker/7f3a=="
SAYS = "server-words-marker"  # in every message the server sends


@dataclass
class Policy:
    """How the server takes a login, and what it does then."""

    ways: str = "password,publickey"
    password: str = PASSWORD
    keys: list[Any] = field(default_factory=list)
    questions: tuple[str, ...] = ()  # keyboard-interactive: each its own round
    partial: bool = False  # the first step is taken, and another wanted
    drops_login: bool = False
    drops_at_once: bool = False  # as soon as its key is proven
    claims_questions: int = 0  # one request that says it holds so many, and holds none
    subsystem: tuple[type, tuple[Any, ...]] | None = None


@dataclass
class Running:
    port: int
    fingerprint: str
    policy: Policy
    logins: list[tuple[str, str]] = field(default_factory=list)  # (way, what was given)
    transports: list[paramiko.Transport] = field(default_factory=list)

    def settings(self, **more: Any) -> dict[str, Any]:
        given = {"host": "127.0.0.1", "port": self.port, "user": "ann"}
        return {**given, "fingerprint": self.fingerprint, **more}


class _Logins(paramiko.ServerInterface):
    def __init__(self, running: Running, transport: paramiko.Transport) -> None:
        self.running, self.policy, self.transport = running, running.policy, transport
        self.round = 0

    def get_allowed_auths(self, username: str) -> str:
        return self.policy.ways

    def _answer(self, right: bool) -> int:
        if self.policy.drops_login:
            self.transport.close()
        while self.policy.drops_at_once and self.transport.is_active():
            time.sleep(0.001)  # the thread that hangs up may come late: no login is taken till then
        if right and self.policy.partial:
            return paramiko.AUTH_PARTIALLY_SUCCESSFUL
        return paramiko.AUTH_SUCCESSFUL if right else paramiko.AUTH_FAILED

    def check_auth_password(self, username: str, password: str) -> int:
        self.running.logins.append(("password", password))
        if "password" not in self.policy.ways.split(","):
            return paramiko.AUTH_FAILED
        return self._answer(password == self.policy.password)

    def check_auth_publickey(self, username: str, key: Any) -> int:
        if "publickey" not in self.policy.ways.split(","):
            return paramiko.AUTH_FAILED
        self.running.logins.append(("publickey", key.get_name()))
        return self._answer(key in self.policy.keys)

    def check_auth_interactive(self, username: str, submethods: str) -> Any:
        if self.policy.claims_questions:
            asks = paramiko.Message()
            asks.add_byte(bytes([60]))  # USERAUTH_INFO_REQUEST
            for _ in range(3):
                asks.add_string(b"")
            asks.add_int(self.policy.claims_questions)
            self.transport._send_message(asks)
        if not self.policy.questions:
            return paramiko.AUTH_FAILED
        return self._question()

    def check_auth_interactive_response(self, responses: list[str]) -> Any:
        self.running.logins.append(("interactive", *responses))
        if responses != [self.policy.password]:
            return paramiko.AUTH_FAILED
        self.round += 1
        done = self.round == len(self.policy.questions)
        return paramiko.AUTH_SUCCESSFUL if done else self._question()

    def _question(self) -> paramiko.InteractiveQuery:
        return paramiko.InteractiveQuery("", SAYS, (self.policy.questions[self.round], False))

    def check_channel_request(self, kind: str, chanid: int) -> int:
        return paramiko.OPEN_SUCCEEDED


class _Handle(SFTPHandle):
    def stat(self) -> SFTPAttributes:
        return SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))


class Honest(SFTPServerInterface):
    """The folder `root`, read only; `/` and the login's own folder are both its top."""

    def __init__(self, server: Any, root: Path) -> None:
        super().__init__(server)
        self.root = root

    def _at(self, path: str) -> Path:
        return self.root / self.canonicalize(path).lstrip("/")

    def list_folder(self, path: str) -> Any:
        try:
            return [
                SFTPAttributes.from_stat(each.stat(follow_symlinks=False), each.name)
                for each in os.scandir(self._at(path))
            ]
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def lstat(self, path: str) -> Any:
        try:
            return SFTPAttributes.from_stat(os.lstat(self._at(path)))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def open(self, path: str, flags: int, attr: Any) -> Any:
        handle = _Handle(flags)
        try:
            handle.readfile = open(self._at(path), "rb")  # noqa: SIM115 (the handle closes it)
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        return handle


def _u32(n: int) -> bytes:
    return struct.pack(">I", n)


def _text(data: bytes) -> bytes:
    return _u32(len(data)) + data


FILE_MODE = stat.S_IFREG | 0o644
DATA = os.urandom(32 * 1024)
ATTRIBUTES = 2_000_000  # a second or two of paramiko's work, where 2^32-1 are two hours of it


class Hostile(paramiko.SubsystemHandler):
    """SFTP by hand. Every file is `size` bytes of DATA over and over, `case` aside:

    `endless names`, `endless nothing`, `attributes` (one name that claims ATTRIBUTES of them
    and holds none), `claims names` (2^32-1 of them, and holds one), `latin-1`, `long name`,
    `no list` (it never answers); `stall`, `drip` and `drop` in a file's middle; `mute` for its
    bytes; `grows`, `no size`, `no kind`, `pipe`; `garbage` for an answer; `latin-1 words` with
    which it says there is no such file. `asked` is every request, its kind and its text."""

    def __init__(
        self, channel: Any, name: str, server: Any, case: str, size: int,
        asked: list[tuple[int, bytes]],
    ) -> None:  # fmt: skip
        super().__init__(channel, name, server)
        self.case, self.size, self.listed, self.buffer = case, size, 0, b""
        self.asked = asked

    def start_subsystem(self, name: str, transport: Any, channel: Any) -> None:
        self.channel, self.transport = channel, transport
        with contextlib.suppress(EOFError, OSError, paramiko.SSHException):
            while True:
                (length,) = struct.unpack(">I", self._take(4))
                self._answer(self._take(length))

    def _take(self, n: int) -> bytes:
        while len(self.buffer) < n:
            got = self.channel.recv(65536)
            if not got:
                raise EOFError
            self.buffer += got
        out, self.buffer = self.buffer[:n], self.buffer[n:]
        return out

    def _send(self, kind: int, body: bytes) -> None:
        self.channel.sendall(_u32(len(body) + 1) + bytes([kind]) + body)

    def _status(self, asked: bytes, code: int) -> None:
        words = SAYS.encode() + "\u00fc".encode("latin-1")
        self._send(101, asked + _u32(code) + _text(words) + _text(b""))

    def _answer(self, packet: bytes) -> None:
        kind, asked = packet[0], packet[1:5]
        self.asked.append((kind, packet[9:]))
        if kind == 1:  # INIT
            self._send(2, _u32(3))
        elif self.case == "garbage":
            self.channel.sendall(b"\xff" * 64)
        elif kind == 16:  # REALPATH
            self._send(104, asked + _u32(1) + _text(b"/x\x1b[2J") + _text(b"") + _u32(0))
        elif kind in (3, 11):  # OPEN, OPENDIR
            self._send(102, asked + _text(b"handle"))
        elif kind == 4:  # CLOSE
            self._status(asked, 0)
        elif kind == 12:
            self._names(asked)
        elif kind == 7 and self.case == "latin-1 words":
            self._status(asked, 2)
        elif kind in (7, 8):  # LSTAT, FSTAT
            self._send(105, asked + self._attributes())
        elif kind == 5:
            self._bytes(asked, packet)
        else:
            self._status(asked, 8)

    def _attributes(self) -> bytes:
        mode = {"no kind": 0o644, "pipe": stat.S_IFIFO | 0o644}.get(self.case, FILE_MODE)
        if self.case == "attributes":
            return _u32(0x80000000) + _u32(ATTRIBUTES)
        if self.case == "no size":
            return _u32(4) + _u32(mode)
        return _u32(5) + struct.pack(">Q", self.size) + _u32(mode)

    def _names(self, asked: bytes) -> None:
        self.listed += 1
        nothing = _text(b"") + _u32(0)
        if self.case == "endless names":
            names = [b"n%09d" % (self.listed * 100 + i) for i in range(100)]
        elif self.case == "endless nothing":
            names = []
        elif self.case == "no list":
            return
        elif self.listed > 1:
            self._status(asked, 1)
            return
        elif self.case == "claims names":
            self._send(104, asked + _u32(2**32 - 1) + _text(b"a.csv") + nothing)
            return
        elif self.case == "attributes":
            self._send(104, asked + _u32(1) + _text(b"a.csv") + _text(b"") + self._attributes())
            return
        else:
            odd = {
                "latin-1": [name.encode("latin-1") for name in ("caf\u00e9.csv", "caf\u00ea.csv")],
                "long name": [b"x" * 5000],
            }
            names = [*odd.get(self.case, [b"b.csv"]), b"a.csv"]
        self._send(104, asked + _u32(len(names)) + b"".join(_text(n) + nothing for n in names))

    def _bytes(self, asked: bytes, packet: bytes) -> None:
        (handle,) = struct.unpack(">I", packet[5:9])
        at, count = struct.unpack(">QI", packet[9 + handle : 21 + handle])
        middle = at >= self.size // 2
        if (self.case == "stall" and middle) or self.case == "mute":
            return
        if self.case == "drop" and middle:
            self.transport.close()
            raise EOFError
        if at >= self.size and self.case != "grows":
            self._status(asked, 1)
            return
        left = count if self.case == "grows" else min(count, self.size - at)
        body = asked + _text(DATA[:left])
        if self.case == "drip" and middle:
            for byte in _u32(len(body) + 1) + b"\x67" + body:
                self.channel.sendall(bytes([byte]))
                time.sleep(0.2)
        self._send(103, body)


@contextmanager
def sftp_server(policy: Policy, host_key: Any = None) -> Iterator[Running]:
    """The server while the block runs; its connections are closed after it."""
    key = host_key or paramiko.ECDSAKey.generate()
    from toft_transfer.server import HostKey

    with socket.create_server(("127.0.0.1", 0)) as listener:
        shown = HostKey(key.get_name(), key.asbytes()).fingerprint
        running = Running(listener.getsockname()[1], shown, policy)

        def serve() -> None:
            while True:
                try:
                    sock, _ = listener.accept()
                except OSError:
                    return
                transport = paramiko.Transport(sock)
                transport.set_log_channel("toft_transfer.tests")
                running.transports.append(transport)
                transport.add_server_key(key)
                if policy.subsystem is not None:
                    handler, more = policy.subsystem
                    transport.set_subsystem_handler("sftp", handler, *more)
                with contextlib.suppress(paramiko.SSHException, EOFError, OSError):
                    transport.start_server(server=_Logins(running, transport))
                    if policy.drops_at_once:
                        transport.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            yield running
        finally:
            for transport in running.transports:
                transport.close()
            with contextlib.suppress(OSError):  # Linux: a close alone doesn't end an accept()
                listener.shutdown(socket.SHUT_RDWR)
    thread.join(5)


def serves(root: Path, **policy: Any) -> Policy:
    return Policy(subsystem=(paramiko.SFTPServer, (Honest, root)), **policy)


def lies(
    case: str, size: int = 400_000, *, asked: list[tuple[int, bytes]] | None = None, **policy: Any
) -> Policy:
    """`asked`: the list the server keeps every SFTP request in."""
    kept = [] if asked is None else asked
    return Policy(subsystem=(Hostile, (case, size, kept)), **policy)
