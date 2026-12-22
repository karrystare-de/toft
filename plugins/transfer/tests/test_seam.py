"""What `toft_transfer.server` promises, asked of the fake the unit tests use and of the driver
against a real server: a fake that takes what paramiko refuses would let a fault through.

The driver's half needs paramiko: uv run pytest -m "integration and sftp" plugins/transfer"""

from __future__ import annotations

import contextlib
import socket
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any

import pytest

from toft_transfer.credentials import Password
from toft_transfer.server import Connection, Entry, Kind, ServerFailed, Sftp, Trouble

from .fakes import FakeServer

PASSWORD = "pw-marker/7f3a=="
REAL = pytest.param("driver", marks=[pytest.mark.integration, pytest.mark.sftp])
type Connect = Callable[[], AbstractContextManager[Connection]]


@pytest.fixture(params=["fake", REAL])
def connect(request, tmp_path) -> Iterator[Connect]:
    """A connection to a server that holds `top.csv` and, in `out`, a file and a folder."""
    opened = _fake() if request.param == "fake" else _driver(tmp_path)
    with opened as make:

        @contextmanager
        def one() -> Iterator[Connection]:
            connection = make()
            try:
                yield connection
            finally:
                connection.close()

        yield one


@contextmanager
def _fake() -> Iterator[Callable[[], Connection]]:
    files: dict[str, Any] = {"out/a.csv": b"id\n1\n", "top.csv": b"t"}
    server = FakeServer(files=files, folders={"out", "out/old"}, password=PASSWORD)
    yield lambda: server.connect("sftp.test", 22)


@contextmanager
def _driver(root: Path) -> Iterator[Callable[[], Connection]]:
    pytest.importorskip("paramiko")
    from toft_transfer.types.sftp import ParamikoSsh

    from .sftp_server import serves, sftp_server

    (root / "out" / "old").mkdir(parents=True)
    (root / "out" / "a.csv").write_bytes(b"id\n1\n")
    (root / "top.csv").write_bytes(b"t")
    with sftp_server(serves(root, password=PASSWORD)) as running:
        yield lambda: ParamikoSsh(5).connect("127.0.0.1", running.port)


@contextmanager
def logged_in(connect: Connect) -> Iterator[Sftp]:
    with connect() as connection:
        connection.login("ann", Password(PASSWORD))
        yield connection.sftp()


@contextmanager
def fails(*troubles: Trouble) -> Iterator[None]:
    with pytest.raises(ServerFailed) as caught:
        yield
    assert caught.value.trouble in troubles


def said(entries: list[Entry]) -> list[tuple[str, Kind]]:
    return sorted((e.name, e.kind) for e in entries)


def test_what_is_at_a_path(connect):
    with logged_in(connect) as sftp:
        file = sftp.look("out/a.csv")
        assert (file.name, file.kind, file.size) == ("a.csv", Kind.FILE, 5)
        assert sftp.look("out").kind is Kind.FOLDER
        for gone in ("out/none.csv", "out/a.csv/b"):
            with fails(Trouble.MISSING):
                sftp.look(gone)


def test_what_a_folder_holds(connect):
    with logged_in(connect) as sftp:
        inside = [("a.csv", Kind.FILE), ("old", Kind.FOLDER)]
        assert said(sftp.folder("out", 9, 5)) == inside
        assert said(sftp.folder("out", 2, 5)) == inside  # as many as it may hold
        with fails(Trouble.TOO_MANY):
            sftp.folder("out", 1, 5)
        assert said(sftp.folder(".", 9, 5)) == [("out", Kind.FOLDER), ("top.csv", Kind.FILE)]
        for none in ("nope", "out/a.csv"):
            with fails(Trouble.MISSING, Trouble.REFUSED):
                sftp.folder(none, 9, 5)


def test_a_file_s_bytes(connect):
    with logged_in(connect) as sftp:
        with sftp.open("out/a.csv") as file:
            assert (file.kind, file.size) == (Kind.FILE, 5)
            assert b"".join(file.chunks()) == b"id\n1\n"
        with fails(Trouble.MISSING), sftp.open("nope"):
            pass


def test_only_the_right_password_logs_in(connect):
    with connect() as connection:
        with fails(Trouble.LOGIN):
            connection.login("ann", Password("another"))
        connection.login("ann", Password(PASSWORD))


def test_no_files_before_a_login(connect):
    with connect() as connection, fails(Trouble.NO_SFTP, Trouble.BROKEN):
        connection.sftp()


def test_nothing_after_the_connection_is_closed(connect):
    with connect() as connection:
        connection.login("ann", Password(PASSWORD))
        sftp = connection.sftp()
        connection.close()
        for late in (lambda: sftp.look("out"), lambda: sftp.folder("out", 9, 5), connection.sftp):
            with fails(Trouble.BROKEN):
                late()


# -- the driver alone -------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.sftp
def test_a_step_that_is_late_ends_the_connection():
    """Its thread may never come back, so nothing more is asked through it."""
    pytest.importorskip("paramiko")
    from toft_transfer.types.sftp import ParamikoSsh

    from .sftp_server import lies, sftp_server

    with sftp_server(lies("stall", password=PASSWORD)) as running:
        connection = ParamikoSsh(1).connect("127.0.0.1", running.port)
        connection.login("ann", Password(PASSWORD))
        sftp = connection.sftp()
        with fails(Trouble.TIMEOUT), sftp.open("a.csv") as file:
            for _ in file.chunks():
                pass
        with fails(Trouble.BROKEN):
            sftp.look("a.csv")
        (server_side,) = running.transports
        server_side.join(5)
        assert not server_side.is_active()  # the socket is closed, whoever still waits for it
        connection.close()


@pytest.mark.integration
@pytest.mark.sftp
def test_an_answer_that_paramiko_calls_late_ends_the_connection_too():
    """A listing may take longer than one of its answers, so paramiko's own limit is first."""
    pytest.importorskip("paramiko")
    from toft_transfer.types.sftp import ParamikoSsh

    from .sftp_server import lies, sftp_server

    with sftp_server(lies("no list", password=PASSWORD)) as running:
        connection = ParamikoSsh(1).connect("127.0.0.1", running.port)
        connection.login("ann", Password(PASSWORD))
        sftp = connection.sftp()
        with fails(Trouble.TIMEOUT):
            sftp.folder("out", 9, 30)
        with fails(Trouble.BROKEN):
            sftp.look("a.csv")
        (server_side,) = running.transports
        server_side.join(5)
        assert not server_side.is_active()
        connection.close()


@pytest.mark.integration
@pytest.mark.sftp
def test_a_socket_that_comes_too_late_is_closed(monkeypatch):
    pytest.importorskip("paramiko")
    from toft_transfer.types.sftp import ParamikoSsh

    came, real = threading.Event(), socket.create_connection

    def slow(*args: Any, **more: Any) -> socket.socket:
        came.wait(20)
        return real(*args, **more)

    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(20)
        monkeypatch.setattr(socket, "create_connection", slow)
        with fails(Trouble.UNREACHABLE):
            ParamikoSsh(0.2).connect("127.0.0.1", listener.getsockname()[1])
        came.set()
        server_side, _ = listener.accept()
        with server_side:
            server_side.settimeout(20)
            assert server_side.recv(1) == b""


@pytest.mark.integration
@pytest.mark.sftp
def test_a_file_given_up_says_nothing_on_stderr(monkeypatch):
    """paramiko asks ahead in a thread of its own, which the closed connection fails."""
    pytest.importorskip("paramiko")
    from toft_transfer.types.sftp import ParamikoSsh

    from .sftp_server import lies, sftp_server

    raised: list[Any] = []
    monkeypatch.setattr(threading, "excepthook", raised.append)
    with sftp_server(lies("", 2**30, password=PASSWORD)) as running:
        for _ in range(5):
            before = set(threading.enumerate())
            connection = ParamikoSsh(5).connect("127.0.0.1", running.port)
            connection.login("ann", Password(PASSWORD))
            with contextlib.suppress(ServerFailed), connection.sftp().open("a.csv") as file:
                next(file.chunks())
                connection.close()
            for thread in set(threading.enumerate()) - before:
                if "_prefetch_thread" in thread.name:
                    thread.join(10)
    assert raised == []
