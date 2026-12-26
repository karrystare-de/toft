"""What `toft_transfer.server` promises, asked of the fake the unit tests use and of the driver
against a real server: a fake that takes what paramiko refuses would let a fault through.

The driver's half needs paramiko: uv run pytest -m "integration and sftp" plugins/transfer"""

from __future__ import annotations

import contextlib
import gc
import itertools
import queue
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from toft.testing import ctrl_c_at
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


def _asked_for_sftp(*answers: Callable[[Any], None]) -> ServerFailed:
    """How `sftp` fails when the server gives each message of paramiko's one of `answers`: the
    channel asked for, `sftp` on it, and SFTP's first packet.

    The channel is paramiko's own; its transport has no thread and no server. As a connection
    ends, paramiko closes its channels and only then says that it is not active: the transport
    stays active here, so that moment lasts."""
    pytest.importorskip("paramiko")
    import paramiko

    from toft_transfer.server import HostKey
    from toft_transfer.types.sftp import _Connection, _Steps

    given = iter(answers)

    class Told(paramiko.Transport):
        def _send_user_message(self, message: Any) -> None:
            next(given, _nothing)(self)

    ours, theirs = socket.socketpair()
    with ours, theirs:
        transport = Told(ours)
        transport.active = True
        connection = _Connection(_Steps(5), transport, HostKey("ssh-ed25519", b""))
        try:
            with pytest.raises(ServerFailed) as caught:
                connection.sftp()
        finally:
            connection.close()
    return caught.value


def _nothing(transport: Any) -> None:
    """No answer: paramiko's own last words on a channel that is closed."""


def _opens(transport: Any) -> None:
    (channel,) = transport._channels.values()
    transport._parse_channel_open_success(_numbers(channel.chanid, 0, 2**21, 2**15))


def _opens_none(transport: Any) -> None:
    (channel,) = transport._channels.values()
    transport._parse_channel_open_failure(_numbers(channel.chanid, 1, 0, 0))


def _numbers(*numbers: int) -> Any:
    import paramiko

    message = paramiko.Message()
    for number in numbers:
        message.add_int(number)
    message.rewind()
    return message


def _to_no_server(ours: socket.socket) -> None:
    """A connection to a server that can't be reached."""
    from toft_transfer.types.sftp import ParamikoSsh

    with ours, fails(Trouble.UNREACHABLE):
        ParamikoSsh(5).connect("sftp.test", 22)


class _SlowToLetGo:
    """A queue whose helper thread loses its turn as it has answered: it still holds the step."""

    def __init__(self) -> None:
        self._queue: queue.SimpleQueue[Any] = queue.SimpleQueue()
        self.get = self._queue.get

    def put(self, what: Any) -> None:
        self._queue.put(what)
        if threading.current_thread().name == "toft-sftp":
            time.sleep(0.03)


def _to_no_server_slowly(ours: socket.socket) -> None:
    """The same, with the helper thread at its last step for a moment after the press."""
    from toft_transfer.types import sftp

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sftp, "queue", SimpleNamespace(SimpleQueue=_SlowToLetGo, Empty=queue.Empty))
        _to_no_server(ours)


def _closed(ours: socket.socket) -> None:
    """A connection that is closed, as every job ends."""
    _connection(ours).close()


def _connection(ours: socket.socket) -> Connection:
    """One whose socket is `ours`, and whose transport has nothing to do."""
    from toft_transfer.server import HostKey
    from toft_transfer.types.sftp import _Connection, _Steps

    class Quiet:
        def close(self) -> None:
            pass

    steps = _Steps(5)
    steps.take(lambda: steps.owns(ours))
    return _Connection(steps, Quiet(), HostKey("ssh-ed25519", b""))  # type: ignore[arg-type]


def _hangs_up(theirs: socket.socket) -> bool:
    """Whether the socket that `theirs` is the other end of is closed."""
    for seconds in (0.1, 5):
        theirs.settimeout(seconds)
        with contextlib.suppress(TimeoutError):
            return theirs.recv(1) == b""
        gc.collect()  # what the press raised can hold it in a cycle
    return False


def _helpers_left() -> list[threading.Thread]:
    def helpers() -> list[threading.Thread]:
        return [thread for thread in threading.enumerate() if thread.name == "toft-sftp"]

    for _ in range(100):  # 5 seconds
        if not helpers():
            break
        gc.collect()  # as above; again, as the thread itself can hold its last step till now
        for thread in helpers():
            thread.join(0.05)
    return helpers()


def test_a_connection_that_nobody_closes_ends_when_it_is_dropped():
    pytest.importorskip("paramiko")
    ours, theirs = socket.socketpair()
    with theirs:
        _connection(ours)
        assert not _helpers_left()
        assert _hangs_up(theirs)


# outside a call Python drops a press that comes as it drops the connection, and says so
@pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")
@pytest.mark.parametrize("act", [_to_no_server, _to_no_server_slowly, _closed])
def test_ctrl_c_at_any_step_ends_the_helper_thread_and_closes_the_socket(
    monkeypatch, act: Callable[[socket.socket], None]
):
    pytest.importorskip("paramiko")
    from toft_transfer.types import sftp

    def nobody(*_args: Any, **_more: Any) -> socket.socket:
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "create_connection", nobody)
    for step in itertools.count():
        steps, (ours, theirs) = itertools.count(), socket.socketpair()
        with theirs:
            with ctrl_c_at(lambda steps=steps, step=step: next(steps) == step, sftp) as got:
                act(ours)
            del ours
            assert not _helpers_left(), got.pressed
            assert _hangs_up(theirs), got.pressed
        if not got.pressed:
            break
    assert step > 10


def _takes(transport: Any) -> None:
    (channel,) = transport._channels.values()
    channel._request_success(None)


def _refuses(transport: Any) -> None:
    (channel,) = transport._channels.values()
    channel._request_failed(None)


def _closes(transport: Any) -> None:
    (channel,) = transport._channels.values()
    channel._handle_close(None)


def _drops(transport: Any) -> None:
    """The connection is gone, with no word of it."""
    transport.saved_exception = EOFError()
    _disconnects(transport)


def _disconnects(transport: Any) -> None:
    """The server says that it ends the connection: no error to paramiko."""
    for channel in transport._channels.values():
        channel._unlink()


def _ended(transport: Any) -> None:
    _drops(transport)
    transport.active = False


def _both(*answers: Callable[[Any], None]) -> Callable[[Any], None]:
    """One after the other, before paramiko's caller sees the first."""

    def answer(transport: Any) -> None:
        for each in answers:
            each(transport)

    return answer


@pytest.mark.integration
@pytest.mark.sftp
@pytest.mark.parametrize(
    "answers",
    [
        pytest.param([_both(_opens, _drops)], id="once the channel is open"),
        pytest.param([_opens, _drops], id="asked for sftp"),
        pytest.param([_opens, _disconnects], id="asked for sftp, and says so"),
        pytest.param([_opens, _both(_takes, _drops)], id="once sftp is taken"),
        pytest.param([_opens, _takes, _drops], id="at the first packet"),
    ],
)
def test_a_server_that_hangs_up_as_sftp_begins_has_not_refused_it(answers):
    """Before paramiko says that the connection is gone, too."""
    assert _asked_for_sftp(*answers).trouble is Trouble.BROKEN


@pytest.mark.integration
@pytest.mark.sftp
@pytest.mark.parametrize(
    "answers",
    [
        pytest.param([_opens_none], id="no channel"),
        pytest.param([_opens, _refuses], id="no sftp"),
        pytest.param([_opens, _closes], id="closes the channel for an answer"),
        pytest.param([_opens, _both(_takes, _closes)], id="takes it, and closes the channel"),
        pytest.param([_opens, _takes, _closes], id="closes it at the first packet"),
        pytest.param([_opens, _both(_refuses, _ended)], id="no sftp, and hangs up"),
    ],
)
def test_a_server_that_says_no_to_sftp_has_refused_it(answers):
    assert _asked_for_sftp(*answers).trouble is Trouble.NO_SFTP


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
