"""The `sftp` engine: `toft_transfer.server` with paramiko.

paramiko does the protocol, and never its own policy: the server's key is handed back for
`toft_transfer.engines` to compare, and no known hosts, key file, `~/.ssh` or agent is read.

Every call of it runs in the connection's one helper thread with a time limit (`_Steps`).
paramiko's own limits don't hold against a server that means harm: one that sends a byte a
second is never late for it. A step that is late ends the connection, and the thread is left
behind: it is a daemon, and ends with the job's process at the latest. No other is left: a
connection that a Ctrl-C kept from whoever would close it ends when it is dropped. What paramiko
would read or count without end (one short answer that claims 2^32 attributes is two hours of
work, a closed connection or not) is refused first (`guarded`).
"""

from __future__ import annotations

import contextlib
import errno
import io
import logging
import queue
import socket
import stat
import threading
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from toft.core.interrupts import start_thread
from toft_transfer.credentials import Credential, Password, PrivateKey
from toft_transfer.errors import driver_missing
from toft_transfer.server import Entry, HostKey, Kind, ServerFailed, Trouble
from toft_transfer.types.sftp import guarded

if TYPE_CHECKING:
    import paramiko

PIECE = 64 * 1024  # of a file, handed on at a time
# asked for ahead, so that a far server is not waited for once per piece; it is also all that is
# still on its way for a file that is given up
WINDOW = 8 * 1024 * 1024
CLOSE_S = 5
LONGEST_NAME = 1024  # bytes; no system has a file's name above 255 characters
LOG = "toft_transfer.ssh"

# paramiko logs what a server says, and Python writes a warning nobody handles to stderr
_log = logging.getLogger(LOG)
_log.addHandler(logging.NullHandler())
_log.propagate = False


class ParamikoSsh:
    """`toft_transfer.server.Ssh`, each step limited to `timeout_s`."""

    def __init__(self, timeout_s: float) -> None:
        try:
            import paramiko  # noqa: F401 (the runtime's own: missing is told here)
        except ImportError:
            raise driver_missing() from None
        self._timeout_s = timeout_s

    def load(self, credential: Credential) -> Any:
        return credential if isinstance(credential, Password) else _private_key(credential)

    def connect(self, host: str, port: int) -> _Connection:
        steps = _Steps(self._timeout_s)
        try:
            transport = _reached(steps, host, port, self._timeout_s)
            key = steps.take(transport.get_remote_server_key)  # none once the server is gone
            return _Connection(steps, transport, HostKey(key.get_name(), key.asbytes()))
        except BaseException:
            steps.end()
            raise


class _Steps:
    """Runs one step after another in a daemon thread, each with a time limit. After a late
    one, and after `end`, the socket is closed and nothing more is run; also once nobody holds
    this any more."""

    def __init__(self, timeout_s: float) -> None:
        self.timeout_s, self._ended = timeout_s, False
        self._socks: list[socket.socket] = []  # one, once the server is reached
        self._work: queue.SimpleQueue[Any] = queue.SimpleQueue()
        weakref.finalize(self, _end, self._work, self._socks).atexit = False
        try:
            start_thread(
                threading.Thread(target=_do_each, args=(self._work,), name="toft-sftp", daemon=True)
            )
        except BaseException:  # Ctrl-C, with the thread begun
            self.end()
            raise

    def take[T](
        self,
        step: Callable[[], T],
        *,
        seconds: float | None = None,
        late: Trouble = Trouble.TIMEOUT,
    ) -> T:
        """What `step` returns, or its ServerFailed; `late` when it takes longer than
        `seconds` (default: the profile's timeout_s)."""
        if self._ended:
            raise ServerFailed(Trouble.BROKEN, "ConnectionAbortedError")
        answer: queue.SimpleQueue[tuple[Any, BaseException | None]] = queue.SimpleQueue()
        self._work.put((step, answer))
        try:
            value, failed = answer.get(timeout=self.timeout_s if seconds is None else seconds)
        except queue.Empty:
            self.end()
            raise ServerFailed(late, "TimeoutError") from None
        if failed is not None:
            why = _server_failed(failed)
            if why.trouble is Trouble.TIMEOUT:  # paramiko's own limit came first: late as well
                self.end()
            raise why from None
        return value

    def owns(self, sock: socket.socket) -> socket.socket:
        """Close `sock` when the steps end, or now when they have (it came too late)."""
        self._socks.append(sock)
        if self._ended:
            sock.close()
        return sock

    def end(self) -> None:
        self._ended = True
        _end(self._work, self._socks)


def _end(work: queue.SimpleQueue[Any], socks: list[socket.socket]) -> None:
    work.put(None)
    for sock in socks:
        with contextlib.suppress(OSError):
            sock.close()


def _do_each(work: queue.SimpleQueue[Any]) -> None:
    """The thread of a `_Steps`, which it doesn't hold: that would never be dropped then."""
    while (job := work.get()) is not None:
        step, answer = job
        try:
            answer.put((step(), None))
        except BaseException as exc:  # reported by `take`, in the thread that asked
            answer.put((None, exc))
        del job, step, answer  # what they hold goes now, not when the next one comes


class _Connection:
    """`toft_transfer.server.Connection`: a transport whose server proved its key."""

    def __init__(self, steps: _Steps, transport: paramiko.Transport, host_key: HostKey) -> None:
        self._steps, self._transport, self._host_key = steps, transport, host_key

    @property
    def host_key(self) -> HostKey:
        return self._host_key

    def login(self, user: str, loaded: Any) -> None:
        if isinstance(loaded, Password):
            more = self._take(lambda: self._password(user, loaded.text))
        else:
            more = self._take(lambda: self._transport.auth_publickey(user, loaded))
        if more:
            raise ServerFailed(Trouble.SECOND_STEP, "PartialAuthentication")

    def sftp(self) -> _Sftp:
        import paramiko

        def begin() -> Any:
            channel = None
            try:
                channel = self._transport.open_session()
                channel.invoke_subsystem("sftp")
                return guarded.client()(channel)
            except (paramiko.SSHException, EOFError, OSError) as exc:
                # an OSError is a packet sent on a channel that is closed by then
                no = isinstance(exc, paramiko.ChannelException) or _closed_by_server(channel)
                trouble = Trouble.NO_SFTP if no else Trouble.BROKEN
                raise ServerFailed(trouble, type(exc).__name__) from None

        client = self._take(begin)
        channel = client.get_channel()
        assert channel is not None
        channel.settimeout(self._steps.timeout_s)  # an answer among a listing's many
        return _Sftp(client, self._take)

    def close(self) -> None:
        try:
            with contextlib.suppress(ServerFailed):
                self._steps.take(self._transport.close, seconds=CLOSE_S)
        finally:  # after a Ctrl-C too
            self._steps.end()

    def _take[T](self, step: Callable[[], T], **limits: Any) -> T:
        """A step on this connection. When the connection is gone, that is why it failed,
        whatever paramiko made of it (a login refused, a socket's error)."""
        try:
            return self._steps.take(step, **limits)
        except ServerFailed as exc:
            vague = (Trouble.LOGIN, Trouble.REFUSED)
            if exc.trouble in vague and not self._transport.is_active():
                raise ServerFailed(Trouble.BROKEN, exc.error) from None
            raise

    def _password(self, user: str, password: str) -> list[str]:
        """Log in with a password: asked for by itself or, as many servers do, as the one
        question of a dialog. Any other question is a second step, and gets no answer."""
        import paramiko

        try:
            return self._transport.auth_password(user, password, fallback=False)
        except paramiko.BadAuthenticationType as exc:
            if "keyboard-interactive" not in exc.allowed_types:
                raise
        asked: list[int] = []

        def answers(title: str, instructions: str, fields: list[tuple[str, bool]]) -> list[str]:
            if fields:
                asked.append(len(fields))
            return [password] if asked == [1] and fields else [""] * len(fields)

        try:
            more = self._transport.auth_interactive(user, answers)
        except paramiko.AuthenticationException:
            if asked and asked != [1]:
                raise ServerFailed(Trouble.SECOND_STEP, "AuthenticationException") from None
            raise
        return more


class _Sftp:
    """`toft_transfer.server.Sftp`."""

    def __init__(self, client: Any, take: Callable[..., Any]) -> None:
        self._client, self._take = client, take

    def real_path(self, path: str) -> str:
        return _text(self._take(lambda: self._client.real_path(_bytes(path))))

    def look(self, path: str) -> Entry:
        attributes = self._take(lambda: self._client.lstat(_bytes(path)))
        return _entry(path.rpartition("/")[2], attributes)

    def folder(self, path: str, most: int, seconds: float) -> list[Entry]:
        def names() -> list[Entry]:
            entries: list[Entry] = []
            for name, attributes in self._client.names(_bytes(path)):
                if len(entries) == most:
                    raise ServerFailed(Trouble.TOO_MANY, "")
                if len(name) > LONGEST_NAME:
                    raise ServerFailed(Trouble.BROKEN, "NameTooLong")
                entries.append(_entry(_text(name), attributes))
            return entries

        return self._take(names, seconds=seconds, late=Trouble.TOO_LONG)

    @contextmanager
    def open(self, path: str) -> Iterator[_Open]:
        file = self._take(lambda: self._client.open(_bytes(path), "rb"))
        file._prefetch_thread = _quietly(file._prefetch_thread)
        try:
            yield _Open(file, self._take(file.stat), self._take)
        finally:
            # what came is judged by its size, and a connection that is gone fails the next step
            with contextlib.suppress(ServerFailed):
                self._take(file.close)


class _Open:
    """`toft_transfer.server.OpenFile`."""

    def __init__(self, file: paramiko.SFTPFile, attributes: Any, take: Callable[..., Any]) -> None:
        self._file, self._take = file, take
        said = _entry("", attributes)
        self.kind, self.size = said.kind, said.size

    def chunks(self) -> Iterator[bytes]:
        size, at, asked = self.size or 0, 0, 0
        while True:
            if at == asked < size:
                asked = min(size, at + WINDOW)
                self._file.prefetch(asked)  # sent by a thread of paramiko's: no waiting here
            piece = self._take(lambda: self._file.read(PIECE))
            if not piece:
                return
            at += len(piece)
            yield piece


def _closed_by_server(channel: paramiko.Channel | None) -> bool:
    """Whether the server closed `channel`, or said no to what was asked on it. Its error is the
    same when the whole connection ends, and `is_active` says so only a moment later. But only a
    server's own word sets these two: paramiko answers its no, or its close, with an EOF."""
    return channel is not None and bool(channel.eof_received or channel.eof_sent)


def _quietly(asks: Callable[..., None]) -> Callable[..., None]:
    """`asks`, which paramiko runs in a thread of its own to ask for a file's bytes ahead.
    Closing the connection of a file that is given up fails it, and Python would write its
    traceback to stderr; any other failure is the next read's too."""

    def quiet(*args: Any) -> None:
        with contextlib.suppress(Exception):
            asks(*args)

    return quiet


def _reached(steps: _Steps, host: str, port: int, timeout_s: float) -> paramiko.Transport:
    """A transport to the server, its key exchanged and proven; nothing of the owner's sent."""
    import paramiko

    def reach() -> socket.socket:
        try:
            return steps.owns(socket.create_connection((host, port), timeout=timeout_s))
        except (OSError, UnicodeError) as exc:  # UnicodeError: a host name no DNS name can be
            raise ServerFailed(Trouble.UNREACHABLE, type(exc).__name__) from None

    sock = steps.take(reach, late=Trouble.UNREACHABLE)
    transport = paramiko.Transport(sock, packetizer_class=guarded.packetizer())
    transport.set_log_channel(LOG)
    # `_Steps` ends a step that is late; paramiko's own limits would call it something else
    for limit in ("banner_timeout", "handshake_timeout", "auth_timeout", "channel_timeout"):
        setattr(transport, limit, 2 * timeout_s)
    steps.take(transport.start_client)
    return transport


def _private_key(credential: PrivateKey) -> paramiko.PKey:
    """The key, read from memory. KEY_LOCKED when it has a passphrase that is not given, or is
    another; KEY_UNREADABLE for one no kind of key takes."""
    import paramiko

    locked = False
    for passphrase in dict.fromkeys((credential.passphrase, None)):
        for kind in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
            try:
                return kind.from_private_key(io.StringIO(credential.text), password=passphrase)
            except paramiko.PasswordRequiredException:
                locked = True
            except Exception:  # paramiko and cryptography raise a dozen types for "not this kind"
                continue
    trouble = Trouble.KEY_LOCKED if locked else Trouble.KEY_UNREADABLE
    raise ServerFailed(trouble, "SSHException")


def _bytes(path: str) -> bytes:
    """A path as it is sent: a lone surrogate is one byte, whatever the server's encoding."""
    return path.encode("utf-8", "surrogateescape")


def _text(name: bytes) -> str:
    return name.decode("utf-8", "surrogateescape")


def _entry(name: str, attributes: Any) -> Entry:
    return Entry(name, _kind(attributes.st_mode), attributes.st_size, attributes.st_mtime)


def _kind(mode: int | None) -> Kind:
    kinds = {stat.S_IFREG: Kind.FILE, stat.S_IFDIR: Kind.FOLDER, stat.S_IFLNK: Kind.LINK}
    said = stat.S_IFMT(mode or 0)
    return kinds.get(said, Kind.OTHER) if said else Kind.UNKNOWN


def _server_failed(exc: BaseException) -> ServerFailed:
    """What a step's error means, its type kept and never its words. A status the server sent
    is an OSError: with ENOENT or EACCES for the two SFTP has a number for, else with none."""
    import paramiko

    if isinstance(exc, ServerFailed):
        return exc
    match exc:
        case TimeoutError():
            trouble = Trouble.TIMEOUT
        case paramiko.BadAuthenticationType():
            trouble = Trouble.LOGIN_KIND
        case paramiko.AuthenticationException():
            trouble = Trouble.LOGIN
        case paramiko.ssh_exception.IncompatiblePeer():
            trouble = Trouble.INCOMPATIBLE
        case OSError(errno=errno.ENOENT):
            trouble = Trouble.MISSING
        case OSError(errno=errno.EACCES):
            trouble = Trouble.DENIED
        case OSError(errno=None):
            trouble = Trouble.REFUSED
        case _:
            trouble = Trouble.BROKEN
    return ServerFailed(trouble, type(exc).__name__)
