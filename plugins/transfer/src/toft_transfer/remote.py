"""What a call finds and reads on a server it is logged in to (light: no driver). Nothing the
server says is trusted: how many names a folder has, what each is, how large a file is and how
much of it comes each have a limit or are compared, and a link is never followed."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import IO

from toft.core.errors import HandlerError
from toft.dispatch.downloads import shown, too_much_data
from toft.dispatch.files import is_pattern
from toft_transfer import errors
from toft_transfer.configs import MODULE, TransferConfig
from toft_transfer.paths import file_path, folder_path, on_server
from toft_transfer.server import Entry, Kind, ServerFailed, Sftp, Trouble

_WHAT = {Kind.FOLDER: "a folder", Kind.LINK: "a link", Kind.OTHER: "a device or a pipe"}
_FILES = (Kind.FILE, Kind.UNKNOWN)  # one the server says nothing of is settled when opened
NEAR_NAMES, NEAR_S = 10_000, 10  # what a hint's close names are worth looking through
# the error a call ends with, for a step that failed at a place (`out/a.csv`)
ErrorOf = Callable[[ServerFailed, str], Exception]


@dataclass(frozen=True)
class Found:
    """What a folder holds under a name or a pattern, by name. `others`: the links, devices
    and pipes, which are never read."""

    files: tuple[Entry, ...] = ()
    folders: tuple[Entry, ...] = ()
    others: tuple[Entry, ...] = ()


class Remote:
    """The files of profile `profile`'s server. A folder is the caller's own text; a name in
    an answer (`Entry.name`) is the server's, and is what `read` takes."""

    def __init__(
        self, profile: str, base_dir: str, sftp: Sftp, limits: TransferConfig, error_of: ErrorOf
    ) -> None:
        self.profile, self._base_dir = profile, base_dir
        self._sftp, self._limits, self._error_of = sftp, limits, error_of

    def home(self) -> str:
        """The folder `dir` starts from, as the server names it; it is opened too, so one
        that is gone or closed to this login is refused."""
        start = "the folder it starts in (base_dir)"
        with contextlib.suppress(ServerFailed):  # TOO_MANY: that it has names is all we ask
            self._listed("", 1, start)
        with self._step(start):
            return self._sftp.real_path(folder_path(self._base_dir, ""))

    def listing(self, folder: str, name: str | None) -> tuple[Found, list[Entry]]:
        """The folder's names, or those `name` is or matches; and all it holds."""
        entries = self._names(folder)
        wanted = entries if name is None else _matching(entries, on_server(name))
        return _sorted(wanted), entries

    def files(self, folder: str, name: str) -> Found:
        """The files `name` is or matches: at least one, or the call is refused. A name with
        no wildcard is looked up by itself, so its folder need not be listed."""
        held = on_server(name)
        if is_pattern(name):
            entries = self._names(folder)
            found = _sorted(_matching(entries, held))
            if not found.files:
                only = found.folders + found.others
                if len(only) == 1:
                    raise self._not_a_file(folder, only[0])
                raise self._nothing(folder, name, entries)
            return found
        path = file_path(folder_path(self._base_dir, folder), held)
        try:
            entry = self._sftp.look(path)
        except ServerFailed as exc:
            if exc.trouble is Trouble.MISSING:
                raise self._nothing(folder, name, self._near(folder)) from None
            raise self._error_of(exc, file_path(folder or ".", name)) from None
        if entry.kind not in _FILES:
            raise self._not_a_file(folder, Entry(held, entry.kind))
        return Found(files=(Entry(held, entry.kind, entry.size, entry.modified),))

    def read(self, folder: str, name: str, sink: IO[bytes], room: int) -> int:
        """Read the file into `sink` and return its size, which is what the server says of
        the open file and what came; `room` is how much may."""
        said = shown(name)
        path = file_path(folder_path(self._base_dir, folder), name)
        with self._step(said), self._sftp.open(path) as file:
            if file.kind not in _FILES:
                raise self._not_a_file(folder, Entry(name, file.kind))
            size = file.size
            if size is None:
                raise errors.size_unknown(self.profile, said)
            if size > room:
                most = self._limits.max_download_bytes
                raise too_much_data(MODULE, self.profile, most - room + size, most)
            came = 0
            for piece in file.chunks():
                came += len(piece)
                if came > size:  # it grows: it is still being written, or never ends
                    raise errors.size_mismatch(self.profile, said, size, None)
                sink.write(piece)
            if came != size:
                raise errors.size_mismatch(self.profile, said, size, came)
            return size

    def _names(self, folder: str) -> list[Entry]:
        most = self._limits.max_names
        try:
            return self._listed(folder, most, errors.place(folder))
        except ServerFailed:
            raise errors.too_many_names(self.profile, folder, most) from None

    def _listed(self, folder: str, most: int, place: str) -> list[Entry]:
        """The folder's names, or the ServerFailed for more than `most`: any other failure is
        the error the call ends with, at `place`."""
        path, seconds = folder_path(self._base_dir, folder), self._limits.max_list_s
        try:
            return self._sftp.folder(path, most, seconds)
        except ServerFailed as exc:
            if exc.trouble is Trouble.TOO_MANY:
                raise
            if exc.trouble is Trouble.TOO_LONG:
                raise errors.list_too_long(self.profile, folder, seconds) from None
            raise self._error_of(exc, place) from None

    def _near(self, folder: str) -> list[Entry] | None:
        """The folder's names for a hint; None for one that can't be listed, or not soon."""
        path = folder_path(self._base_dir, folder)
        try:
            return self._sftp.folder(path, NEAR_NAMES, NEAR_S)
        except ServerFailed:
            return None

    def _nothing(self, folder: str, name: str, entries: Sequence[Entry] | None) -> HandlerError:
        names = None
        if entries is not None:
            names = [shown(e.name) for e in entries if e.kind in _FILES]
        return errors.nothing_matches(self.profile, folder, name, names)

    def _not_a_file(self, folder: str, entry: Entry) -> HandlerError:
        path = file_path(folder or ".", shown(entry.name))
        return errors.not_a_file(self.profile, path, _WHAT[entry.kind])

    @contextmanager
    def _step(self, place: str) -> Iterator[None]:
        try:
            yield
        except ServerFailed as exc:
            raise self._error_of(exc, place) from None


def _matching(entries: Sequence[Entry], name: str) -> list[Entry]:
    """Those `name` is or matches, in its own case. A wildcard is always one: a file called
    `*.csv` must not hide the others."""
    return [e for e in entries if fnmatchcase(e.name, name)]


def _sorted(entries: Sequence[Entry]) -> Found:
    ordered = sorted(entries, key=lambda e: e.name)
    return Found(
        files=tuple(e for e in ordered if e.kind in _FILES),
        folders=tuple(e for e in ordered if e.kind is Kind.FOLDER),
        others=tuple(e for e in ordered if e.kind in (Kind.LINK, Kind.OTHER)),
    )
