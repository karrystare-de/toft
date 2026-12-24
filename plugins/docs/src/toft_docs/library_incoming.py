"""Where a file that goes into the library comes from: bytes that a program has or a page sends
(`Sent`), or a file outside toft, to be copied or moved (`OnDisk`).

**One whole copy at every moment.** A file gets into the library in one order, whichever way it
comes (`toft_docs.library_adding`):

1. What can be refused is refused, before a byte of it moves.
2. `ready`: its bytes are on the library's disk, in a temp scope, and read through. One that is
   moved on one disk is only read through where it is.
3. It is listed: its artifact, and its row.
4. `place`: it is put where its row says, by one rename.
5. `leave`: one that was moved from another disk is deleted where it was, last of all, and only
   while it is what the library has by now.

So what stops, or fails, before the rename leaves the file where it was, as it was; and after it
the library has it, and lists it. A kill between 3 and 4 leaves a library file whose file is
missing, and the file itself where it was: adding it again gives it back."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from typing import IO, Protocol

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import OTHER_CLOCK_S, home_hidden, seen
from toft.core.paths import Seen as Stamp
from toft.core.scoped_paths import OutsidePath, ScopedPath
from toft.core.sizes import human_size
from toft.core.terminal import ask
from toft.dispatch import HandlerContext
from toft.dispatch.files import onto_disk
from toft_docs.library import CHUNK, FILES, Seen, Shelf, look_at, new_place, read_through
from toft_docs.outside import ASIDE
from toft_docs.unsaved import LIBRARY

# what storage says of a copy names its own command: here the file is added by docs'
_HINTS = {
    "COPY_NOT_CONFIRMED": "Nothing was added. Run it again with --confirm (confirm=True), or "
    "--dry-run to see the size first.",
    "DISK_FULL": "Nothing was added, and the file is as it was. Free space on the disk that holds "
    "TOFT_HOME, then add it again.",
    "RESOURCE_BUSY": "Close the program that has the file open, or leave out --mode move to add "
    "a copy.",
    "MOVE_NOT_PERMITTED": "Leave out --mode move to add a copy, or move it as a user who may "
    "change that folder.",
    "MOVE_SOURCE_HAS_LINKS": "Pass the file itself, or leave out --mode move to add a copy.",
    "HARD_LINKED_FILE": "Make a copy of the file, and add that.",
}


def said(error: Issue) -> HandlerError:
    """What refused a copy into the library, in this operation's own words."""
    return HandlerError(
        error.category, error.code, error.message, _HINTS.get(error.code, error.hint)
    )


def refuse_name(name: str) -> None:
    """INVALID_NAME for a name that is no text: a disk on Linux takes any bytes, and no catalog
    keeps them."""
    try:
        name.encode()
    except UnicodeEncodeError:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_NAME",
            "the file's name holds a character that is no text, so toft can't keep it",
            "Nothing was added. Give the file another name, then add it.",
        ) from None


def confirmed(question: str | None) -> None:
    """Ask, when there is something to ask; COPY_NOT_CONFIRMED when the answer is no yes."""
    if question is None or ask(f"{question} [y/N] ").strip().lower() in ("y", "yes"):
        return
    raise HandlerError(
        ErrorCategory.PERMISSION,
        "COPY_NOT_CONFIRMED",
        "the copy was not confirmed",
        _HINTS["COPY_NOT_CONFIRMED"],
    )


class Incoming(ABC):
    """A file on its way into the library."""

    name: str  # its name, as it was
    bytes: int
    came_from: str | None  # where it was, when the owner names no source

    @abstractmethod
    def look(self) -> Seen:
        """What it holds, read through."""

    def refuse(self, shelf: Shelf) -> str | None:
        """Raise what storing it would refuse, storing nothing. What to ask the person at the
        terminal first, when it is as large as that (`confirmed`)."""
        return None

    @abstractmethod
    @contextmanager
    def ready(self) -> Iterator[Seen]:
        """Have it ready for `place`, within the block: what the library gets then. Where it comes
        from it is as it was."""

    @abstractmethod
    def place(self, stored: str) -> tuple[Issue, ...]:
        """Put it at `stored` in the library, by one rename; what is to be said of that. When this
        fails, nothing is there."""

    def is_sure(self, file: ScopedPath) -> bool:
        """Whether the stored file is surely what `ready` said."""
        return True

    def leave(self, id_: str, holds: Seen) -> tuple[bool, Issue | None]:
        """Whether it is gone from where it was, as it was to be moved; and why it is still
        there. `id_`: the library file that has it; `holds`: what that one's file does."""
        return False, None


class Source(Protocol):
    """Where a file's bytes are read from as they come, `b""` at their end."""

    def read(self, size: int, /) -> bytes: ...


class _Staged(Incoming):
    """One that waits in a temp scope of the call's, on the library's disk."""

    context: HandlerContext

    @contextmanager
    def temp(self) -> Iterator[tuple[str, ScopedPath]]:
        """A temp scope that goes as the block ends: its name, and its folder."""
        session = self.context.dispatcher.session_id
        made = self.context.dispatch("storage.temp_create", purpose="library", session=session)
        try:
            yield made.report["scope"], made.value
        finally:
            self.context.dispatch("storage.temp_discard", check=False, scope=made.report["scope"])

    def put(self, staged: ScopedPath, stored: str) -> tuple[Issue, ...]:
        done = self.context.dispatch(
            "storage.write_file",
            check=False,
            scope=LIBRARY,
            path=f"{FILES}/{stored}",
            staged=str(staged.os_path_to_read()),
        )
        if not done.ok:
            raise said(done.errors[0])
        return done.warnings


class Sent(_Staged):
    """A file that a program has, or a page sends: a pasted picture, one dropped on a page. It
    comes into the temp scope a part at a time, before anything is asked of it (`received`)."""

    came_from = None

    def __init__(self, context: HandlerContext, name: str, source: Source, size: int) -> None:
        self.context, self.name, self.source, self.bytes = context, name, source, size
        self._came: tuple[ScopedPath, Seen] | None = None

    @contextmanager
    def received(self) -> Iterator[None]:
        """Take the file in; what the block did not store is deleted as it ends."""
        with self.temp() as (_, folder):
            staged = folder / "file"
            with onto_disk(staged, "the file") as sink:
                looked = read_through(self._parts(), sink)
            if looked.bytes != self.bytes:
                raise HandlerError(
                    ErrorCategory.RESOURCE,
                    "FILE_NOT_WHOLE",
                    f"the file did not come whole: {looked.bytes:,} of {self.bytes:,} bytes",
                    "Nothing was added. Send it again.",
                )
            self._came = staged, looked
            yield

    def _parts(self) -> Iterator[bytes]:
        left = self.bytes + 1  # one more would be another file than was said
        while left > 0 and (part := self.source.read(min(left, CHUNK))):
            left -= len(part)
            yield part

    @property
    def _whole(self) -> tuple[ScopedPath, Seen]:
        assert self._came is not None, "the file is looked at once it was received"
        return self._came

    def look(self) -> Seen:
        return self._whole[1]

    @contextmanager
    def ready(self) -> Iterator[Seen]:
        yield self.look()

    def place(self, stored: str) -> tuple[Issue, ...]:
        return self.put(self._whole[0], stored)


class OnDisk(_Staged):
    """A file outside toft, copied, or moved when the owner says so."""

    def __init__(
        self,
        context: HandlerContext,
        file: OutsidePath,
        given: str,
        *,
        move: bool = False,
        confirm: bool = False,
    ) -> None:
        """`given`: the name of the param that has the path."""
        self.context, self.file, self.given = context, file, f"`{given}`"
        self.move, self.confirm = move, confirm
        try:
            if file.is_dir():
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "NOT_A_FILE",
                    f"{self.given} is a folder, and the library takes files",
                    "Add its files one by one, or keep the folder in a scope: "
                    "toft storage copy-in SCOPE FOLDER",
                )
            if not file.is_file():
                raise HandlerError(
                    ErrorCategory.NOT_FOUND,
                    "FILE_NOT_FOUND",
                    f"{self.given} names no file",
                    "Check the path; a relative one is taken from the folder you run toft in.",
                )
            self.bytes = file.stat().st_size
        except OSError as exc:  # its text names the file, and so the title: its type only
            raise self.unread(exc) from None
        self.name = file.name
        for secret in (self.name, file.absolute, home_hidden(file.absolute)):
            context.mark_secret(secret)  # storage's runs name the file it copies
        refuse_name(self.name)
        # a folder on its way may have a name that is no text: it is written out
        self.came_from = home_hidden(file.absolute).encode("utf-8", "backslashreplace").decode()
        self._looked: Seen | None = None
        self._stamp: Stamp | None = None  # as it was before it was read, or copied
        self._renames = False  # whether a rename moves it: `refuse` finds that out
        self._staged: ScopedPath | None = None

    def look(self) -> Seen:
        if self._looked is None:
            self._stamp = self._now()
            try:
                self._looked = look_at(self.file)
            except OSError as exc:
                raise self.unread(exc) from None
        return self._looked

    def refuse(self, shelf: Shelf) -> str | None:
        if self.move and self.file.is_link():
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "MOVE_SOURCE_HAS_LINKS",
                f"{self.given} is a link, so moving it would leave the file it leads to",
                _HINTS["MOVE_SOURCE_HAS_LINKS"],
            )
        if shelf.folder is not None and shelf.folder.is_dir():
            return self._asks(LIBRARY, f"{FILES}/{new_place(self.name)}", shelf.folder)
        # the first file makes the folder: until then a temp scope, on its disk, stands for it
        with self.temp() as (scope, folder):
            return self._asks(scope, "file", folder)

    def _asks(self, scope: str, path: str, folder: ScopedPath) -> str | None:
        self._renames = self.is_renamed(folder)
        if self._renames:  # it has no limit either
            return None
        if not self._copied(scope, path, dry_run=True).report["would_prompt"]:
            return None
        verb = "Move" if self.move else "Copy"
        return f"{verb} {human_size(self.bytes)} from {self.came_from} into the library?"

    def is_renamed(self, folder: ScopedPath) -> bool:
        """Whether a rename takes the file to `folder`'s disk. Another user's file is copied, and
        deleted: a rename keeps its owner, who could change it later."""
        if not self.move:
            return False
        try:
            found = self.file.stat()
        except OSError as exc:
            raise self.unread(exc) from None
        mine = not hasattr(os, "getuid") or found.st_uid == os.getuid()
        return mine and same_disk(self.file, folder)

    @contextmanager
    def ready(self) -> Iterator[Seen]:
        if self._renames:
            yield self.look()
            return
        with self.temp() as (scope, folder):
            before = self._now()
            self._copied(scope, "file")
            if before.moved(self._now()):
                raise changed_meanwhile()
            self._staged, self._stamp = folder / "file", before
            self._looked = look_at(self._staged)
            yield self._looked

    def place(self, stored: str) -> tuple[Issue, ...]:
        if self._staged is not None:
            return self.put(self._staged, stored)
        return self._copied(LIBRARY, f"{FILES}/{stored}", mode="move").warnings

    def is_sure(self, file: ScopedPath) -> bool:
        """A file that was moved here by a rename was read before that. Its time says whether it was
        written to since, but for one that was saved just before."""
        if self._staged is not None:
            return True
        return self._is_as_read(seen(file.stat, rests_s=0))

    def _is_as_read(self, now: Stamp) -> bool:
        """Whether the time of the file says that it is what was read; not when it was saved just
        before that. Its other times change as it is moved."""
        was = self._stamp
        assert was is not None, "it is read before it is moved"
        return was.rests and not was.moved(now) and was.which[:2] == now.which[:2]

    def leave(self, id_: str, holds: Seen) -> tuple[bool, Issue | None]:
        if not self.move:
            return False, None
        if self._staged is None and not self.file.lexists():
            return True, None  # the rename took it
        more = (
            f"Compare the two, and add it as a file of its own: toft docs library-add FILE. If "
            f"you want no older one: toft docs library-delete {id_}"
        )
        try:
            left = self.file.unlink_if(partial(self._holds, holds))
        except FileNotFoundError:
            return True, None
        except (OSError, HandlerError):
            if not self.file.lexists():
                return True, None
            why = "it could not be deleted there: it is in use, or read-only"
            more = "The library has all of it. Delete it where it was once it is free."
        else:
            if left is None:
                return True, None
            why = "it was saved again after it was read, so what is there is newer"
            if left != self.name:
                more = (
                    "Another program saved a file under its name meanwhile, so the one that is "
                    f"newer is beside it, its name ending in {left[-ASIDE:]}. {more}"
                )
        return False, Issue(
            "ORIGINAL_KEPT",
            f"the file is in the library, and still where it was too: {why}",
            more,
            ErrorCategory.CONFLICT,
        )

    def _holds(self, holds: Seen, opened: IO[bytes]) -> bool:
        """Whether the open file is what the library has: by its time, else by all it holds."""
        now = seen(partial(os.fstat, opened.fileno()), rests_s=0)
        if self._staged is not None and self._is_as_read(now):
            return True
        parts = iter(partial(opened.read, CHUNK), b"")
        return now.size == holds.bytes and read_through(parts).sha256 == holds.sha256

    def _now(self) -> Stamp:
        try:
            return seen(self.file.stat, rests_s=OTHER_CLOCK_S)
        except OSError as exc:
            raise self.unread(exc) from None

    def _copied(
        self, scope: str, path: str, *, mode: str = "copy", dry_run: bool = False
    ) -> ExecutionResult:
        done = self.context.dispatch(
            "storage.copy_in",
            check=False,
            scope=scope,
            # the bound, absolute path: one named like SCOPE:PATH is never read in a scope
            source=self.file.absolute,
            path=path,
            mode=mode,
            confirm=self.confirm or not dry_run,  # who had to be asked was
            dry_run=dry_run,
        )
        if done.status not in (Status.SUCCESS, Status.PARTIAL):
            raise said(done.errors[0]) from None
        return done

    def unread(self, exc: OSError) -> HandlerError:
        return HandlerError(
            ErrorCategory.RESOURCE,
            "FILE_NOT_READ",
            f"could not read {self.given} ({type(exc).__name__})",
            "Check that you can read it: a file another program holds open can refuse it.",
        )


def same_disk(file: OutsidePath, folder: ScopedPath) -> bool:
    """Whether a rename can take the file into the folder (a seam: a test has one disk)."""
    ours, theirs = file.os_path_to_read(), folder.os_path_to_read()
    return os.stat(ours).st_dev == os.stat(theirs).st_dev


def changed_meanwhile() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "SOURCE_CHANGED",
        "the file changed while it was copied, so the copy was not kept",
        "Something wrote to it meanwhile: run this again once it is finished. The file itself is "
        "untouched.",
    )
