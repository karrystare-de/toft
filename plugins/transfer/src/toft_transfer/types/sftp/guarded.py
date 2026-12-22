"""paramiko's own classes where they take a server's word for something: how large a packet is,
how many questions a login asks and attributes a file has, and that every name and message is
UTF-8 text.

They are made inside functions, since paramiko is imported only once a job connects."""

from __future__ import annotations

import errno
from collections.abc import Iterator
from functools import cache
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import paramiko

# bytes read for one packet: what OpenSSH takes at most, and a MAC read along with it
LONGEST_PACKET = 256 * 1024 + 64
MOST_PARTS = 100  # questions of a login, or extensions, in one message
AHEAD = 50  # requests on their way for a folder's names, so a far server is not waited for each
SMALLEST_NAME = 12  # bytes of a name in a listing: two empty texts and no attributes
SMALLEST_ATTRIBUTE = 8  # bytes of an attribute of the server's own: two empty texts


@cache
def packetizer() -> type[paramiko.Packetizer]:
    """How a connection reads its packets. A length is refused before anything of the packet
    is read, and a message that says how many parts it has before paramiko counts to it."""
    import paramiko
    from paramiko.common import MSG_EXT_INFO, MSG_USERAUTH_INFO_REQUEST

    texts_before_the_count = {MSG_USERAUTH_INFO_REQUEST: 3, MSG_EXT_INFO: 0}

    class Guarded(paramiko.Packetizer):
        def read_all(self, n: int, check_rekey: bool = False) -> bytes:
            if n > LONGEST_PACKET:
                raise paramiko.SSHException("a packet longer than any server sends")
            return super().read_all(n, check_rekey)

        def read_message(self) -> tuple[int, paramiko.Message]:
            kind, message = super().read_message()
            if kind in texts_before_the_count:
                told = paramiko.Message(message.asbytes())
                for _ in range(texts_before_the_count[kind]):
                    told.get_string()
                if told.get_int() > MOST_PARTS:
                    raise paramiko.SSHException("a message of more parts than any server sends")
            return kind, message

    return Guarded


@cache
def client() -> type[paramiko.SFTPClient]:
    """An SFTP client to which a name is bytes, and what a server says of a failure is its
    number alone."""
    import paramiko
    from paramiko import sftp

    numbers = {sftp.SFTP_NO_SUCH_FILE: errno.ENOENT, sftp.SFTP_PERMISSION_DENIED: errno.EACCES}

    class Guarded(paramiko.SFTPClient):
        def _request(self, kind: Any, *args: Any) -> tuple[int, Any]:
            kind, answer = super()._request(kind, *args)
            if kind == sftp.CMD_ATTRS:
                _refuse_claimed_attributes(answer)
            return kind, answer

        def real_path(self, path: bytes) -> bytes:
            kind, answer = self._request(sftp.CMD_REALPATH, path)
            if kind != sftp.CMD_NAME or answer.get_int() != 1:
                raise paramiko.SFTPError("not one path")
            return answer.get_binary()

        def names(self, folder: bytes) -> Iterator[tuple[bytes, paramiko.SFTPAttributes]]:
            """What the folder holds but `.` and `..`, as the server lists it."""
            kind, answer = self._request(sftp.CMD_OPENDIR, folder)
            if kind != sftp.CMD_HANDLE:
                raise paramiko.SFTPError("not a handle")
            handle = answer.get_binary()
            answers = _Answers()  # paramiko keeps no strong reference to it
            ended = False
            while not ended:
                for _ in range(AHEAD):
                    self._async_request(answers, sftp.CMD_READDIR, handle)
                for _ in range(AHEAD):  # in whatever order they come: the end may overtake names
                    while not answers:
                        self._read_response()
                    kind, answer = answers.pop()
                    if kind == sftp.CMD_NAME:
                        yield from _names_in(answer)
                    elif kind != sftp.CMD_STATUS:
                        raise paramiko.SFTPError("not names")
                    elif not ended:
                        try:
                            self._convert_status(answer)
                        except EOFError:
                            ended = True
            self._request(sftp.CMD_CLOSE, handle)

        def _convert_status(self, message: Any) -> None:
            code = message.get_int()  # after it, words in whatever encoding: not read
            if code == sftp.SFTP_EOF:
                raise EOFError
            if code != sftp.SFTP_OK:
                raise OSError(numbers.get(code), "refused")

    return Guarded


class _Answers(list[tuple[int, Any]]):
    """The answers to a listing's requests, as paramiko hands each to the one that asked."""

    def _async_response(self, kind: int, said: Any, number: int) -> None:
        self.append((kind, said))


def _names_in(answer: Any) -> Iterator[tuple[bytes, Any]]:
    import paramiko

    count = answer.get_int()
    if count * SMALLEST_NAME > len(answer.asbytes()):
        raise paramiko.SFTPError("more names than the answer has room for")
    for _ in range(count):
        name = answer.get_binary()
        answer.get_binary()  # the line `ls -l` would show
        _refuse_claimed_attributes(answer)
        attributes = paramiko.SFTPAttributes._from_msg(answer)
        if name not in (b".", b".."):
            yield name, attributes


def _refuse_claimed_attributes(answer: Any) -> None:
    """Refuse more attributes of a file than the answer has room for, before paramiko counts to
    the number it claims: 2^32 of them take it two hours. `answer` is read on from where it
    was."""
    import paramiko
    from paramiko import SFTPAttributes as Known

    start = answer.packet.tell()
    flags = answer.get_int()
    if flags & Known.FLAG_EXTENDED:
        before = {
            Known.FLAG_SIZE: 8,
            Known.FLAG_UIDGID: 8,
            Known.FLAG_PERMISSIONS: 4,
            Known.FLAG_AMTIME: 8,
        }
        answer.get_bytes(sum(size for flag, size in before.items() if flags & flag))
        claimed = answer.get_int()
        room = answer.packet.getbuffer().nbytes - answer.packet.tell()
        if claimed * SMALLEST_ATTRIBUTE > room:
            raise paramiko.SFTPError("more attributes than the answer has room for")
    answer.packet.seek(start)
