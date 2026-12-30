"""A level's `catalogs/` and `files/` replaced by others, whole or not at all: the renames of a
restore, and what settles them when the restorer was killed (the design, "Settled when it was
built (ticket 79): the restore").

- `Restore` is a restore while it runs: it holds `restore/lock` and stages the new folders in
  `restore/new/`. `close` closes the level to every other call, `swap` renames, `finish` opens
  it again. Leaving the `with` block in between puts the level back as it was.
- `restore/journal.json` is there from `close` to `finish`, and says what a killed restore had
  got to. A copy of it in the stage has the renames too, should a failing disk cost the first:
  which of them are made, the folders themselves say. `settle`, which
  `TenantContext.catalog_path` and `files_root` call, finishes or undoes it. While its restorer
  lives, a call waits, then is LEVEL_BEING_RESTORED.
- The level as it was goes to `replaced/<name>/`, and stays.
- A level whose folder is gone gets one here, and until `swap` it has no `catalogs/`: it is as
  missing as before (`TenantContext.missing`). `with` leaves nothing of it when it ends before."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sys
import time
from collections.abc import Collection, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import IO, Any, Self

from toft.core.catalog import close_kept
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import finishes
from toft.core.level_copy import flush, is_full
from toft.core.locks import MAKE_TRIES, POLL_S, drop, try_lock, unlock, wait_for
from toft.core.paths import (
    CATALOGS,
    FILES,
    WIN_ACCESS_DENIED,
    held_open,
    long_form,
    make_private_folder,
    real_path,
    while_held,
    write_atomic,
)

RESTORE, REPLACED = "restore", "replaced"
LOCK, JOURNAL, UNFINISHED, STAGE = "lock", "journal.json", "unfinished.json", "new"
WAIT_S = 10.0  # how long a call waits for a restore that is swapping the level
RENAME_S = 5.0  # how long a rename Windows refuses is tried again
ROOM = ("the backup beside the level", "TOFT_HOME")  # what a full disk has none for, and where
_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")  # a name in a path of the journal's

# the level this thread restores (its folder): the restorer's own calls go in while it is closed
_inside: ContextVar[str | None] = ContextVar("toft-restoring", default=None)


class State(StrEnum):
    CLOSED = "closed"  # nothing is renamed yet
    MOVING = "moving"  # every rename to come is in the journal
    MOVED = "moved"  # the new level is in place; its secrets and settings are not back yet


@dataclass(frozen=True)
class Move:
    """A rename to make, by paths below the level's folder. `rebuilt`: of the package store,
    which toft can make again, so the level is whole without it (an empty folder does)."""

    source: str
    target: str
    rebuilt: bool = False


@dataclass(frozen=True)
class Journal:
    """What a restore had got to: the backup it restores, the name the level as it was goes
    under in `replaced/`, and every rename. `secrets`: whether the backup's are to come back too."""

    state: State
    backup: str
    replaced: str = ""
    moves: tuple[Move, ...] = ()
    secrets: bool = True

    def text(self) -> bytes:
        return json.dumps(asdict(self), indent=2).encode()

    @classmethod
    def read(cls, path: Path) -> Journal | None:
        """The journal at `path`, or None for what toft did not write: it writes one whole, so a
        failing disk or another program changed it."""
        text = path.read_bytes()
        try:
            found = json.loads(text)
            moves = tuple(Move(**m) for m in found["moves"])
            names = str(found["backup"]), str(found["replaced"])
            read = cls(State(found["state"]), *names, moves, _with_secrets(found))
        except (ValueError, TypeError, KeyError, RecursionError):
            return None
        named = [str(p) for m in moves for p in (m.source, m.target)]
        parts = [part for path in named for part in path.split("/")]
        parts += [read.replaced] if read.replaced else []
        return read if all(_PART.fullmatch(part) for part in parts) else None

    def write(self, path: Path) -> None:
        write_atomic(path, self.text(), flush=True)


def _with_secrets(journal: Mapping[str, Any]) -> bool:
    """An older toft's says nothing of them: they were always to come back."""
    return journal.get("secrets") is not False


@dataclass(frozen=True)
class Unfinished:
    """A restore that ended before all was back that is not in the level's folders: the settings of
    its `backup`, and its `secrets` unless it was asked to leave them out."""

    backup: str
    secrets: bool = True

    @property
    def waits_for(self) -> str:
        return "secrets and settings" if self.secrets else "settings"

    @property
    def command(self) -> str:
        """What puts them back."""
        return f"toft backup restore {self.backup}{'' if self.secrets else ' --without-secrets'}"


# -- what every call meets ------------------------------------------------------------------------


def settle(root: Path) -> None:
    """Return once the level at `root` is whole: at once unless a restore closed it. One whose
    restorer was killed is finished or undone here, by whoever comes first; one that runs is
    waited for, up to WAIT_S, then LEVEL_BEING_RESTORED."""
    journal = os.path.join(root, RESTORE, JOURNAL)
    if not os.path.lexists(journal) or _inside.get() == _key(root):
        return
    real = Path(os.fspath(root))  # writable, whoever reads: this only ends what was begun

    def take() -> IO[bytes] | bool | None:
        if not os.path.lexists(journal):
            return True  # its restorer opened the level again
        return try_lock(real / RESTORE / LOCK)

    got = wait_for(take, wait_s=WAIT_S)
    if got is None:
        raise being_restored(real.name)
    if isinstance(got, bool):
        return
    try:
        if os.path.lexists(journal):
            _settle(real)
    finally:
        unlock(got)


def is_restoring(root: Path) -> bool:
    """Whether a restore has the level at `root` closed, or was killed as it had: for who only
    looks, and neither waits for it nor settles it."""
    return os.path.lexists(os.path.join(root, RESTORE, JOURNAL))


def being_restored(level: str) -> HandlerError:
    """What a call gets that waited long enough for a restore: later, it may be made. It names
    the level, as a call in a tenant may read personal, or promote to it."""
    return HandlerError(
        ErrorCategory.RESOURCE,  # for now only, as a locked catalog
        "LEVEL_BEING_RESTORED",
        f"{level} is being restored from a backup",
        "Try again when the restore is over: toft backup restore says when it is.",
    )


def _settle(root: Path) -> None:
    """Finish or undo a restore whose process is gone, holding its lock."""
    journal = _journal_of(root)
    if journal.state is State.CLOSED:
        _reopen(root, journal)
    elif journal.state is State.MOVING and (refused := _forward(root, journal.moves)) is not None:
        if not _back(root, journal.moves):
            raise _half_restored(root, f"a rename is refused ({type(refused).__name__})")
        _reopen(root, journal)
        _say(f"a restore of {journal.backup} was cut short, and is undone: the level is as it was")
    else:
        _unfinish(root, journal)
        left = Unfinished(journal.backup, journal.secrets)
        _say(
            f"a restore of {left.backup} was cut short, and is finished but for its "
            f"{left.waits_for}: run {left.command} again to put them back"
        )
    remove_folder(root / RESTORE / STAGE)


def _journal_of(root: Path) -> Journal:
    """The journal of a killed restore; when it is none toft wrote, its copy in the stage. The copy
    is there before the first rename, so without one nothing is renamed: the level is as it was."""
    at, copy = root / RESTORE / JOURNAL, root / RESTORE / STAGE / JOURNAL
    try:
        if (journal := Journal.read(at)) is not None:
            return journal
    except OSError as exc:  # a program has it open
        raise _half_restored(root, f"its journal can't be opened ({type(exc).__name__})") from None
    untouched = Journal(State.CLOSED, "")
    try:
        journal = Journal.read(copy)
    except FileNotFoundError:
        return untouched
    except OSError:
        journal = None
    if journal is None and not (_folders(root) and _folders(copy.parent)):
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "LEVEL_HALF_RESTORED",
            "a restore of this level was cut short while it moved folders, and neither its "
            "journal nor the journal's copy can be read",
            f"Nothing is lost. Move `catalogs` and `files` into {root} by hand, both from one "
            f"place: {root / REPLACED} has the level as it was (the newest folder there), "
            f"{copy.parent} the backup's. Then delete {at}.",
        )
    return journal or untouched


def _folders(root: Path) -> bool:
    return (root / CATALOGS).is_dir() and (root / FILES).is_dir()


def _unfinish(root: Path, journal: Journal) -> None:
    """Open the level though its secrets and settings are not all back, and note which backup has
    them (`unfinished`). A full disk keeps no level shut: the journal itself is the note then."""
    at, note = root / RESTORE / JOURNAL, root / RESTORE / UNFINISHED
    try:
        journal.write(note)
    except OSError as exc:
        if not is_full(exc):
            raise
        os.replace(at, note)
    at.unlink(missing_ok=True)


def _say(line: str) -> None:
    print(f"toft: {line}", file=sys.stderr, flush=True)


def _half_restored(root: Path, why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "LEVEL_HALF_RESTORED",
        f"a restore of this level was cut short, and can be neither finished nor undone: {why}",
        "Close every program that has a file of the level open (an editor, Excel, a terminal in "
        f"its folder), then run any command again. Nothing is lost: {root / RESTORE / JOURNAL} "
        "says which folder goes where.",
    )


# -- the renames -----------------------------------------------------------------------------------


def _made(root: Path, moves: Sequence[Move]) -> int:
    """How many of the renames are made: they are made in order, so all up to the last one
    whose folder is at its new name alone. (An earlier one's old name is taken again by then:
    the new `catalogs/` stands where today's was.) The package store tells nothing: the level
    may have one at that name before any."""

    def is_made(move: Move) -> bool:
        source, target = root / move.source, root / move.target
        return not move.rebuilt and not os.path.lexists(source) and os.path.lexists(target)

    return max((n for n, move in enumerate(moves, 1) if is_made(move)), default=0)


def _forward(root: Path, moves: Sequence[Move]) -> OSError | None:
    """Make each rename that is not made yet; the error of the one that is refused."""
    for move in moves[_made(root, moves) :]:
        source, target = root / move.source, root / move.target
        if move.rebuilt:
            with contextlib.suppress(OSError):
                if os.path.lexists(source):
                    rename_folder(source, target)
            with contextlib.suppress(OSError):  # its scope's folder, for toft to fill again
                os.makedirs(target, exist_ok=True)
            continue
        try:
            rename_folder(source, target)
        except OSError as exc:
            return exc
    return None


def _back(root: Path, moves: Sequence[Move]) -> bool:
    """Undo each rename that is made, the last one first; whether the level is as it was."""
    made = moves[: _made(root, moves)]
    if len(made) == len([m for m in moves if not m.rebuilt]):
        for move in moves[len(made) :]:  # the package store goes back with its own files
            with contextlib.suppress(OSError):
                rename_folder(root / move.target, root / move.source)
    try:
        for move in reversed(made):
            rename_folder(root / move.target, root / move.source)
    except OSError:
        return False
    return True


def rename_folder(source: Path, target: Path) -> None:
    """Rename a folder to a name nothing has. Windows refuses while any program has a file in
    it open (a virus scanner, for a moment): it is tried again for RENAME_S."""

    def rename() -> None:
        if os.path.lexists(target):  # POSIX would put it over an empty folder
            raise FileExistsError(target)
        os.rename(source, target)

    def passing(exc: PermissionError) -> bool:
        return getattr(exc, "winerror", None) == WIN_ACCESS_DENIED or held_open(exc)

    while_held(rename, passing=passing, for_s=RENAME_S)


def _reopen(root: Path, journal: Journal) -> None:
    """The level is as it was: drop what was made for the restore, then its journal. A folder in
    `replaced/` that has a level in it is no restore's to drop, whatever the journal says."""
    names = [journal.replaced] if journal.replaced else [f.name for f in replaced(root)]
    for name in names:
        aside = root / REPLACED / name
        if not any(os.path.lexists(aside / folder) for folder in (CATALOGS, FILES)):
            remove_folder(aside)
    (root / RESTORE / JOURNAL).unlink(missing_ok=True)


def remove_folder(folder: Path) -> OSError | None:
    """Delete a folder of toft's own with all in it, read-only files too, following no link: as
    much of it as goes. Returns the first refusal (a file a program has open), or None."""
    refused: list[OSError] = []

    def writable(remove: Any, path: str, _: BaseException) -> None:
        try:
            os.chmod(path, 0o700)
            remove(path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            refused.append(exc)

    if os.path.lexists(folder):
        shutil.rmtree(long_form(folder), onexc=writable)
    return refused[0] if refused else None


def _to_make(root: Path) -> list[Path]:
    """The folders of a level that is gone which a restore makes: its own, and the one it is in. One
    that holds only what a killed restore left there is a restore's as well. An empty one is the
    owner's (the place where a disk is mounted, say), when it stays so: another restore of the level
    has it empty for a moment as it begins and as it ends."""
    for wait_s in (POLL_S, 0):
        try:
            left = set(os.listdir(root))
        except OSError:  # gone, or going
            return [root] if root.parent.is_dir() else [root.parent, root]
        if left:
            return [root] if left <= {RESTORE, REPLACED} else []
        time.sleep(wait_s)
    return []


def _hold(root: Path) -> IO[bytes] | None:
    """The lock of a restore of the level at `root`, None while another restore has it. What is
    missing of its folders is made. Another restore that fails just then takes them away between two
    steps of this one: then they are made again."""

    def take() -> IO[bytes] | None:
        for folder in (root.parent, root, root / RESTORE):
            if not folder.is_dir():
                with contextlib.suppress(FileExistsError):
                    make_private_folder(folder)
        return try_lock(root / RESTORE / LOCK)

    for _ in range(MAKE_TRIES - 1):
        # Windows refuses what is being removed just then
        with contextlib.suppress(FileNotFoundError, PermissionError):
            return take()
        time.sleep(POLL_S)
    return take()


def _let_go(root: Path, lock: IO[bytes] | None, made: Sequence[Path]) -> None:
    """End a restore: unlock the level. Of a level that was gone, whose folder (`made`) the restore
    did not get to fill, nothing stays: it would be in the way of the one that is put back."""
    if not made or (root / CATALOGS).exists():
        if lock is not None:
            unlock(lock)
        return
    if lock is not None:
        drop(lock, root / RESTORE / LOCK)
    for folder in (root / RESTORE, root / REPLACED, *reversed(made)):
        with contextlib.suppress(OSError):  # only an empty one goes, so none that another holds
            folder.rmdir()


# -- the restore -----------------------------------------------------------------------------------


class Restore:
    """A restore of the level at `root` while it runs, in a `with` block: see the module."""

    def __init__(self, root: Path, lock: IO[bytes], made: Sequence[Path] = ()) -> None:
        self.root = root
        self._lock = lock
        self._made = made  # the level's folder, when it was gone, and those above it
        self._journal: Journal | None = None
        self._closed: str | None = None  # the level, once it is closed to every other call

    @classmethod
    def begin(cls, root: Path) -> Self:
        """Hold the level at `root` for a restore, its stage made and empty. The level stays
        open to every call. RESTORE_RUNNING while another process restores it."""
        settle(root)
        root = Path(os.fspath(root))
        made, lock = _to_make(root), None
        try:
            lock = _hold(root)
            if lock is None:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "RESTORE_RUNNING",
                    "another restore of this level is running",
                    "Wait for it to end: one restore of a level runs at a time.",
                )
            if remove_folder(root / RESTORE / STAGE) is not None:  # a dead restore's
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "LEVEL_IN_USE",
                    "another program has a file open that a restore cut short had copied",
                    "Close what works in the level's folder (an editor, Excel, a terminal, a file "
                    "browser), then restore again.",
                )
            make_private_folder(root / RESTORE / STAGE)
            make_private_folder(root / RESTORE / STAGE / CATALOGS)
        except BaseException:
            if lock is not None:  # else the stage is another restore's
                remove_folder(root / RESTORE / STAGE)
            _let_go(root, lock, made)
            raise
        return cls(root, lock, made)

    @property
    def catalogs(self) -> Path:
        """The staged catalogs' folder."""
        return self.root / RESTORE / STAGE / CATALOGS

    @property
    def files(self) -> Path:
        """Where the staged files' folder is to be made."""
        return self.root / RESTORE / STAGE / FILES

    @property
    def today(self) -> Path:
        """The folder of the catalogs the level has now."""
        return self.root / CATALOGS

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        """Let go of the level: as it was, unless `swap` was through."""
        try:
            journal = self._journal
            if journal is not None and journal.state is State.MOVED:
                self.stop()
            elif journal is not None:
                _settle(self.root)
            remove_folder(self.root / RESTORE / STAGE)
        finally:
            if _inside.get() == self._closed:
                _inside.set(None)
            _let_go(self.root, self._lock, self._made)

    def close(self, backup: str, *, secrets: bool = True) -> None:
        """Close the level to every call but this thread's, to restore `backup`; `secrets`: with
        its secrets. Whoever settles this restore tells its owner what is not back by it."""
        self._write(Journal(State.CLOSED, backup, secrets=secrets))
        self._closed = _key(self.root)
        _inside.set(self._closed)

    def keep(self, name: str, files: Mapping[str, bytes]) -> None:
        """Make `replaced/<name>/`, where the level as it is will go, holding `files`."""
        assert self._journal is not None  # `close` comes first
        self._write(replace(self._journal, replaced=name))  # first: a kill leaves none behind
        with contextlib.suppress(FileExistsError):
            make_private_folder(self.root / REPLACED)
        make_private_folder(self.root / REPLACED / name)
        for file, data in files.items():
            write_atomic(self.root / REPLACED / name / file, data, flush=True)

    @finishes  # Ctrl-C waits for the renames: a level is never left between two
    def swap(self, stores: Collection[str] = ()) -> None:
        """Put the staged folders in the level's place, and the level's own in
        `replaced/<name>/`. `stores` are the package stores the level has now, by scope: each is
        moved over where the staged level has an empty folder of its name, as a copy leaves one,
        so nothing is fetched again. LEVEL_IN_USE, and the level as it was, when a program has a
        file of it open."""
        assert self._journal is not None and self._journal.replaced  # `keep` comes first
        aside = f"{REPLACED}/{self._journal.replaced}"
        moves = [Move(f, f"{aside}/{f}") for f in (CATALOGS, FILES) if (self.root / f).exists()]
        moves += [Move(f"{RESTORE}/{STAGE}/{f}", f) for f in (CATALOGS, FILES)]
        for store in stores:
            if (self.root / FILES / store).is_dir() and _emptied(self.files / store):
                moves.append(Move(f"{aside}/{FILES}/{store}", f"{FILES}/{store}", rebuilt=True))
        journal = replace(self._journal, state=State.MOVING, moves=tuple(moves))
        for staged in self.catalogs.iterdir():  # the files' own hashes tell what a power cut cost
            flush(staged)
        copy = self.root / RESTORE / STAGE / JOURNAL
        journal.write(copy)
        self._write(journal)
        close_kept()  # the restore's own run has the history open, and ends in the new one
        refused = _forward(self.root, moves)
        if refused is not None:
            if not _back(self.root, moves):
                self._journal = None  # it stays: the next call settles it
                raise _half_restored(self.root, f"a rename is refused ({type(refused).__name__})")
            with contextlib.suppress(OSError):  # with it alone, the renames would be made after all
                copy.unlink()
            self._write(replace(journal, state=State.CLOSED, moves=()))
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "LEVEL_IN_USE",
                "another program has a file or folder of the level open, so nothing was changed",
                "Close what works in the level's folder (an editor, Excel, a terminal, a file "
                "browser), then restore again.",
            )
        moved = replace(journal, state=State.MOVED)
        try:
            self._write(moved)
        except OSError as exc:
            if not is_full(exc):
                raise
            self._journal = moved  # the one that is there says as much: every rename is made

    def finish(self) -> None:
        """The level is whole, its secrets and settings too: open it."""
        (self.root / RESTORE / UNFINISHED).unlink(missing_ok=True)
        (self.root / RESTORE / JOURNAL).unlink(missing_ok=True)
        self._journal = None

    def stop(self) -> None:
        """Open the level though its secrets and settings are not all back, and say so
        (`unfinished`)."""
        assert self._journal is not None
        _unfinish(self.root, self._journal)
        self._journal = None

    def _write(self, journal: Journal) -> None:
        journal.write(self.root / RESTORE / JOURNAL)
        self._journal = journal


def _emptied(folder: Path) -> bool:
    """Remove `folder` when it is there and empty; whether it was. What holds anything stays."""
    try:
        os.rmdir(folder)
    except OSError:
        return False
    return True


def _key(root: str | os.PathLike[str]) -> str:
    return os.path.normcase(real_path(root))  # one level, by whatever way it is named


# -- what restores left ----------------------------------------------------------------------------


def unfinished(root: Path) -> Unfinished | None:
    """The restore that ended before its secrets and settings were back, if one did."""
    try:
        note = json.loads((root / RESTORE / UNFINISHED).read_bytes())
        backup, secrets = note["backup"], _with_secrets(note)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None
    return Unfinished(backup, secrets) if isinstance(backup, str) else None


def replaced(root: Path) -> list[Path]:
    """The folders the level's earlier states were moved to, by name."""
    try:
        with os.scandir(root / REPLACED) as found:
            names = sorted(
                e.name for e in found if e.is_dir(follow_symlinks=False) and not e.is_junction()
            )
    except FileNotFoundError:
        return []
    return [root / REPLACED / n for n in names if not n.startswith(".")]
