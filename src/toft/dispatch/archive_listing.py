"""What an archive may hold, for whoever opens one (light: the standard library). files.unpack and
files.pack open a zip or a tar (`toft_files.archives`), and a parcel is a zip
(`toft_parcel.zipped`): each reads the entries of its own, and every rule on them is here.

**The ratio rule** a zip's member, a compressed tar, a workbook's part and a Parquet column
are held to: a small file can declare parts that unpack to gigabytes, so anything over `SMALL`
that unpacks to more than `RATIO` times its packed size is refused before it is read. Each
caller keeps its own code (WORKBOOK_UNSAFE, PARQUET_UNSAFE, and here ARCHIVE_BOMB).

**The listing** takes an archive's entries one at a time and refuses, never repairs, on the
first problem:

- at most `MAX_MEMBERS` members, folders counted (ARCHIVE_TOO_MANY_MEMBERS); an encrypted
  member is ARCHIVE_ENCRYPTED, one compressed in a way zipfile does not read
  ARCHIVE_FORMAT_UNSUPPORTED;
- a link, a device or a FIFO is ARCHIVE_UNSAFE_MEMBER, as are a zip's folder that holds bytes
  (folders are not written, so they would be lost), two members that are one file where case,
  or the way an accent is written, does not matter (`core.names.same_name_key`), and a file
  another member needs as a folder;
- a path that is absolute, names a drive, holds `..`, a backslash or an empty name is
  ARCHIVE_UNSAFE_PATH, as is one deeper or longer than any system takes (a `.` folder is
  dropped: `tar -czf x.tgz .` lists `./a.csv`); a name Windows refuses (`name_problem`)
  ARCHIVE_UNSAFE_NAME;
- declared sizes: a zip member past the ratio rule, or an archive that unpacks to more than it
  allows for the archive's own size, is ARCHIVE_BOMB; more in all than its caller allows
  (`FilesConfig.max_unpack_bytes`) ARCHIVE_TOO_LARGE.

Messages name the archive and members as it lists them (quoted, so no control character
reaches a terminal), never a member's content.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import WINDOWS_NAME_RULE, name_problem, same_name_key
from toft.core.sizes import human_size

RATIO = 100  # how many times its packed size a part may unpack to
SMALL = 2**20  # parts up to this size are never a bomb, however well they compress
MAX_MEMBERS = 10_000  # an archive's members, folders counted: what unpack takes
MAX_DEPTH = 100  # folders one inside another in a member's path
MAX_PATH_BYTES = 4_096  # a member's whole path: Linux takes no longer one
SHOWN = 120  # a member's name in a message, at most (in characters)
FROM_ELSEWHERE = (
    "unpack it with your system's tool or 7-Zip, then copy the files in with toft storage "
    "copy-in SCOPE PATH"
)


def expands_too_much(size: int, packed: int) -> bool:
    """Whether `size` bytes unpacked from `packed` is past the ratio rule."""
    return size > SMALL and size > RATIO * packed


def shown(name: str) -> str:
    """A member's name for a message: quoted, its control characters escaped (a name from an
    archive could hold a terminal's escape codes), and cut at `SHOWN` characters."""
    return repr(name if len(name) <= SHOWN else name[:SHOWN] + "...")


def refusal(
    code: str, message: str, hint: str, category: ErrorCategory = ErrorCategory.INVALID_INPUT
) -> HandlerError:
    """An error about an archive: its maker's or the caller's to fix, unless `category` says
    otherwise."""
    return HandlerError(category, code, message, hint)


@dataclass(frozen=True)
class Member:
    """A file in an archive: its name as the archive lists it, the path it unpacks to (`/`
    between folders, `.` folders dropped), its declared size, and the library's entry."""

    name: str
    path: str
    size: int
    entry: Any  # a ZipInfo or a TarInfo; None: a file pack will add


@dataclass(frozen=True)
class Entry:
    """What the listing reads of one entry of a zip or a tar: its name as the archive gives
    it, before any library changed it."""

    name: str
    kind: str  # file, folder, link or special file
    size: int  # a folder's: the bytes a zip holds for it, which there should be none of
    packed: int | None = None  # a zip member's compressed size; a tar's members have none
    encrypted: bool = False
    method: int | None = None  # a zip member's compression, when zipfile does not read it
    entry: Any = None


# -- what a listing may hold ------------------------------------------------------------------

RAISE_THE_LIMIT = "toft.init(files=FilesConfig(max_unpack_bytes=N))"


class Listing:
    """An archive's entries taken one at a time, and the files the rules let through."""

    def __init__(self, label: str, cap: int, size: int | None, most: int) -> None:
        self.label, self.cap, self.most = label, cap, most
        # the archive file's size, which its declared total is held to (None: not made yet)
        self.size = size
        self.count = self.total = 0
        self.files: list[Member] = []
        self._files: dict[str, Member] = {}  # each file by its key (`same_name_key`)
        self._folders: dict[str, str] = {}  # each folder's key: a file listed inside it

    def add(self, e: Entry) -> None:
        self.count += 1
        if self.count > self.most:
            raise too_many(self.label, self.most)
        path = self._path(e)
        if e.kind == "folder":
            if e.size:
                raise refusal(
                    "ARCHIVE_UNSAFE_MEMBER",
                    f"{self.label}: member {shown(e.name)} is marked as a folder and holds "
                    f"{human_size(e.size)}, which unpacking it would lose",
                    "Make the archive again from regular files and folders.",
                )
            return
        self._readable(e)
        member = Member(e.name, path, e.size, e.entry)
        self._unique(member)
        self._size(e)
        self.files.append(member)

    def _path(self, e: Entry) -> str:
        """The relative path `e` unpacks to, every segment looked at; "" for the archive's own
        top folder (`./`)."""
        folder = e.kind == "folder"
        raw = e.name.rstrip("/") if folder else e.name
        why = _unsafe(e.name, raw)
        parts = [part for part in raw.split("/") if part != "."]
        if why is None and not parts and not folder:
            why = "names no file"
        if why is not None:
            raise refusal(
                "ARCHIVE_UNSAFE_PATH",
                f"{self.label}: member {shown(e.name)} {why}",
                "Unpack archives whose members have relative paths with / between names: no "
                "`..`, drive, leading / or backslash, and no empty name. Make the archive "
                "again from the folder that holds its files.",
            )
        if any(name_problem(part) is not None for part in parts):
            raise refusal(
                "ARCHIVE_UNSAFE_NAME",
                f"{self.label}: member {shown(e.name)} has a name Windows refuses",
                f"Rename it in the archive (unpack never rewrites a name): {WINDOWS_NAME_RULE}; "
                "then unpack again.",
            )
        return "/".join(parts)

    def _readable(self, e: Entry) -> None:
        """A regular file the library can read: never a link, a device or a FIFO."""
        if e.kind != "file":
            raise refusal(
                "ARCHIVE_UNSAFE_MEMBER",
                f"{self.label}: member {shown(e.name)} is a {e.kind}: links and special files "
                "are never unpacked",
                "Make the archive again from regular files and folders: copy the file a link "
                "points at in its place.",
            )
        if e.encrypted:
            raise refusal(
                "ARCHIVE_ENCRYPTED",
                f"{self.label}: member {shown(e.name)} is encrypted",
                "toft does not unpack encrypted archives: unpack it with your system's tool "
                "or 7-Zip, which ask for its password, then copy the files in with toft "
                "storage copy-in SCOPE PATH.",
                ErrorCategory.UNSUPPORTED,
            )
        if e.method is not None:
            raise refusal(
                "ARCHIVE_FORMAT_UNSUPPORTED",
                f"{self.label}: member {shown(e.name)} is compressed with a method Python's "
                f"zipfile does not read (method {e.method})",
                f"Make the archive again with deflate (any zip tool's default), or "
                f"{FROM_ELSEWHERE}.",
                ErrorCategory.UNSUPPORTED,
            )

    def _unique(self, member: Member) -> None:
        """One member per file, where case does not matter too, and no file where another
        member needs a folder."""
        name = member.name
        key = same_name_key(member.path)
        other = self._files.get(key)
        if other is not None:
            if other.name == name:
                raise clash(f"{self.label} lists {shown(name)} twice")
            if other.path == member.path:  # `./a.csv` and `a.csv`
                why = "which are one path"
            elif other.path.casefold() == member.path.casefold():
                why = "one file where case does not matter (Windows, macOS)"
            else:
                why = "one file where an accent written two ways is one name (macOS)"
            raise clash(f"{self.label} has {shown(other.name)} and {shown(name)}, {why}")
        inside = self._folders.get(key)
        if inside is not None:
            raise clash(f"{self.label} has {shown(name)}, and {shown(inside)} needs it as a folder")
        parts = key.split("/")
        for end in range(1, len(parts)):
            folder = "/".join(parts[:end])
            if folder in self._files:
                raise clash(
                    f"{self.label} has {shown(self._files[folder].name)}, and {shown(name)} "
                    "needs it as a folder"
                )
            self._folders.setdefault(folder, name)
        self._files[key] = member

    def _size(self, e: Entry) -> None:
        if e.packed is not None:
            refuse_bomb(e.size, e.packed, f"{self.label}: member {shown(e.name)}")
        self.total += e.size
        if self.size is not None:
            refuse_bomb(self.total, self.size, self.label)
        if self.total > self.cap:
            raise refusal(
                "ARCHIVE_TOO_LARGE",
                f"{self.label} unpacks to more than FilesConfig max_unpack_bytes allows "
                f"({human_size(self.cap)})",
                f"Unpack a smaller archive, or raise the limit: {RAISE_THE_LIMIT}.",
            )


def _unsafe(name: str, raw: str) -> str | None:
    """Why a member's path leads out of its folder, names no file in it, or is longer than any
    system takes; None if not. `raw` is the name without a folder's trailing /."""
    if "\\" in name:
        return "holds a backslash, which Windows reads as a folder"
    if name.startswith("/"):
        return "is an absolute path"
    if PureWindowsPath(name).drive:
        return "names a drive"
    parts = raw.split("/")
    if ".." in parts:
        return "leads out of its folder (`..`)"
    if "" in parts:
        return "has an empty name in its path"
    if len(name.encode("utf-8", "surrogatepass")) > MAX_PATH_BYTES:
        return f"is longer than {MAX_PATH_BYTES:,} bytes"
    if len(parts) > MAX_DEPTH + 1:
        return f"is more than {MAX_DEPTH} folders deep"
    return None


def too_many(label: str, most: int) -> HandlerError:
    return refusal(
        "ARCHIVE_TOO_MANY_MEMBERS",
        f"{label} holds more than {most:,} members",
        f"Split it into archives of at most {MAX_MEMBERS:,} members, or {FROM_ELSEWHERE}.",
    )


def clash(message: str) -> HandlerError:
    return refusal(
        "ARCHIVE_UNSAFE_MEMBER", message, "Rename one of them in the archive, then unpack again."
    )


BOMB_HINT = (
    "It expands far more than real data does, as a zip bomb does: nothing was unpacked. "
    "Look at where the archive came from."
)


def refuse_bomb(size: int, packed: int, what: str) -> None:
    """ARCHIVE_BOMB for `what`, which unpacks to `size` from `packed` past the ratio rule."""
    if expands_too_much(size, packed):
        raise refusal(
            "ARCHIVE_BOMB",
            f"{what} unpacks to {human_size(size)} from {human_size(packed)}, more than "
            f"{RATIO} times",
            BOMB_HINT,
        )


def headers_too_large(label: str) -> HandlerError:
    return refusal(
        "ARCHIVE_BOMB",
        f"{label}: its listing alone is larger than any real archive's",
        BOMB_HINT,
    )
