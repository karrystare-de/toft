"""A trash, a drop, a restore and a scope's new name: each moves one file or folder in one
rename, and writes the rows that say where it lies now. A process may be ended between the two
(killed, or the power goes). What it began is then finished by whoever opens the storage catalog
next, or it was never begun.

- `moving` is the way each of them is made, in one write transaction of the catalog. First a note
  is kept, `temp/moves/<id>.json`, with all that the rows need; then come the rows, then the
  rename, then the commit. Then the note goes.
- `settle` takes the catalog's write lock before it looks at a note. So it never meets a move that
  is under way in another process: that one has committed by then, or it is gone. What lies where
  says whether the rename was made. If it was, the rows are written from the note; if not, nothing
  was begun. It moves nothing, and it follows no link.
- `StorageCatalog.for_tenant` settles, so each call sees what is there. With no note that is one
  look at an empty folder, and nothing that goes wrong in it stops a call.
- A whole scope is an artifact too, which follows once its rows are committed. So its note stays
  until then, as `<id>.done.json`: the call that moved it takes it away (`followed`), or, where that
  one was stopped or killed before, the next session that opens or closes brings the artifact in
  step (`registration.caught_up`)."""

from __future__ import annotations

import contextlib
import json
import os
import re
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Any

from toft.core.catalog import brief_waits, held_catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.paths import long_form, one_wait, when_let_go, write_atomic
from toft.core.tenant import TenantContext
from toft.storage import temp_folders
from toft.storage.catalog import ScopeRow, StorageCatalog, TrashRow

MOVES = "moves"  # temp/moves/: a note of each move under way
TRASH = "trash"  # temp/trash/: one slot per entry
DATA = "data"  # in a slot: what went, as it was
ORIGIN = "origin.json"  # and beside it, for who looks in the slot: where it came from
WAIT_MS = 1000  # how long a call waits for a move under way before it reads the rows as they are
SCHEMA = 1  # of a note: one of another is another toft's, and stays
_NOTE = re.compile(r"^[0-9A-Z]{26}\.json$")
_DONE = ".done.json"  # what its rows are written for, and its artifact is not in step yet


class What(StrEnum):
    TRASH = "trash"
    RESTORE = "restore"
    RENAME = "rename"


@dataclass(frozen=True)
class Move:
    """A move, with all that its rows need. `entry`: the trash's row of what goes there, or comes
    back; `scope`: a whole scope's row, as it was (as it is once it is back, of a restore); `to`:
    the scope's new name, or of a path that comes back where in its scope; `thing`: which file or
    folder it is, by its volume and its number there."""

    what: What
    entry: TrashRow | None = None
    scope: ScopeRow | None = None
    to: str | None = None
    thing: tuple[int, int] | None = None

    def places(self, tenant: TenantContext) -> tuple[Path, Path]:
        """Where it moves from, and to."""
        files = long_form(tenant.files_root)
        if self.entry is None:
            assert self.scope is not None and self.to is not None  # a scope's new name
            return _under(files, self.scope.name), _under(files, self.to)
        slot = long_form(tenant.temp) / TRASH / self.entry.id / DATA
        if self.what is What.TRASH:
            return _under(files, self.entry.scope, self.entry.relative_path), slot
        if self.scope is not None:
            return slot, _under(files, self.scope.name)
        return slot, _under(files, self.entry.scope, self.to)

    def made(self, tenant: TenantContext) -> bool:
        """Whether the rename was made, by what is there."""
        source, target = self.places(tenant)
        left, came = _look(source), _look(target)
        if self.what is What.TRASH:  # nobody else puts anything in its slot
            return came is not None
        if self.what is What.RESTORE:  # POSIX gives a file its new name before it takes the old
            return left is None or (came is not None and _one(left, came))
        if came is None:
            return False
        return left is None or (self.thing is not None and _number(came) == self.thing)

    @property
    def has_artifact(self) -> bool:
        """Whether it is of a whole scope that is an artifact, which has to follow."""
        return self.scope is not None and self.scope.artifact_type is not None

    def written(self, cat: StorageCatalog) -> bool:
        """Whether its rows are committed, or what they were of is gone."""
        if self.entry is not None:
            return (cat.trash_item(self.entry.id) is not None) is (self.what is What.TRASH)
        assert self.scope is not None
        row = cat.scope_with_id(self.scope.id)
        return row is None or row.name != self.scope.name

    def write(self, cat: StorageCatalog) -> None:
        """Its rows, in the caller's transaction."""
        if self.entry is None:
            assert self.scope is not None
            cat.changed(self.scope.name, {"name": self.to})
        elif self.what is What.TRASH:
            cat.trashed(self.entry)
            if self.scope is not None:
                cat.removed(self.scope.name)
        else:
            cat.untrashed(self.entry.id)
            if self.scope is not None:
                cat.add(self.scope)

    def kept(self) -> bytes:
        return json.dumps({"schema": SCHEMA, **asdict(self)}).encode()

    @classmethod
    def read(cls, note: Path) -> Move | None:
        """The move of a note; None for one that is gone, or is no note of this toft."""
        try:
            said: dict[str, Any] = json.loads(note.read_bytes())
            if said.pop("schema") != SCHEMA:
                return None
            entry, scope, thing = said["entry"], said["scope"], said["thing"]
            move = cls(
                What(said["what"]),
                TrashRow(**entry) if entry is not None else None,
                ScopeRow(**scope) if scope is not None else None,
                said["to"],
                (int(thing[0]), int(thing[1])) if thing is not None else None,
            )
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError):
            return None
        renames = move.what is What.RENAME
        whole = move.scope is not None and move.to is not None if renames else True
        return move if whole and renames is (move.entry is None) else None


def _under(files: Path, scope: str, relative: str | None = None) -> Path:
    return files.joinpath(*scope.split("/"), *(relative.split("/") if relative else ()))


def _look(path: Path) -> os.stat_result | None:
    """What is at `path`, a link as itself."""
    try:
        return os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None


def _number(found: os.stat_result) -> tuple[int, int] | None:
    """Which file or folder it is on its volume; None where the volume doesn't number them."""
    return (found.st_dev, found.st_ino) if found.st_ino else None


def _one(a: os.stat_result, b: os.stat_result) -> bool:
    """Whether two names are one file's; False where the volume can't tell."""
    return (number := _number(a)) is not None and number == _number(b)


# -- making one -------------------------------------------------------------------------------


class Mover:
    """What `moving` gives its block, to make the one move of the transaction."""

    def __init__(self, cat: StorageCatalog, tenant: TenantContext) -> None:
        self._cat, self._tenant = cat, tenant
        self._move: Move | None = None
        self._note = Path()

    def make(self, move: Move, go: Callable[[], object]) -> None:
        """Keep `move`, write its rows, and `go`, which renames."""
        source = _look(move.places(self._tenant)[0])
        move = replace(move, thing=_number(source) if source is not None else None)
        folder = temp_folders.made(self._tenant, MOVES)
        self._note = Path(folder.os_path_to_write()) / f"{new_id()}.json"
        write_atomic(self._note, move.kept(), flush=True)  # on the disk before what it is of moves
        self._move = move
        move.write(self._cat)
        go()

    def put_back(self) -> None:
        """What was moved, back to where it was, while the lock is held; and its note goes. What
        can't go back stays with its note: the next call finishes the move."""
        move, self._move = self._move, None
        if move is None:
            return
        source, target = move.places(self._tenant)
        if _look(source) is None and _look(target) is not None:
            try:
                when_let_go(lambda: os.rename(target, source))
            except OSError as exc:
                raise _stranded(move) from exc
        self._drop_note()

    def not_committed(self) -> None:
        """The commit failed: `put_back`, with the lock taken again, unless another process
        finished the move by now. While the lock can't be had, the note stays too."""
        move = self._move
        if move is None:
            return
        try:
            with self._cat.transaction():
                if self._note.exists() and not move.written(self._cat):
                    self.put_back()
        except HandlerError as exc:
            raise _stranded(move) from exc

    def over(self) -> None:
        """The rows are committed: the note goes, or waits for the artifact of a whole scope."""
        if self._move is None:
            return
        if not self._move.has_artifact:
            self._drop_note()
            return
        with contextlib.suppress(OSError):  # as it is, the next call finds that its rows are there
            when_let_go(lambda: _wait_for_artifact(self._note))

    def _drop_note(self) -> None:
        with contextlib.suppress(OSError):  # one that stays: the next call takes it away
            when_let_go(lambda: self._note.unlink(missing_ok=True))


def _stranded(move: Move) -> HandlerError:
    what = f"scope {move.scope.name!r}" if move.scope is not None else "it"
    return HandlerError(
        ErrorCategory.RESOURCE,
        "MOVE_STRANDED",
        f"{what} was moved, its rows were not written, and moving it back failed",
        "The next toft command finishes the move: toft storage trash-list and toft storage list "
        "then say where it is.",
    )


@contextlib.contextmanager
def moving(cat: StorageCatalog, tenant: TenantContext) -> Iterator[Mover]:
    """A write transaction for one move and its rows, both or neither. What another process left
    half done is settled first, so what the block looks up is so until it ends."""
    mover = Mover(cat, tenant)
    try:
        with cat.transaction():
            settled = _settle_in(cat, tenant)
            try:
                yield mover
            except BaseException:
                mover.put_back()  # before anybody else can take its note for a finished move's
                raise
    except BaseException:
        mover.not_committed()
        raise
    for one in settled:
        one.over(tenant)
    mover.over()


# -- finishing one ----------------------------------------------------------------------------


@dataclass(frozen=True)
class _Settled:
    """A note that says nothing more once the transaction is committed. `scope`: whether its move
    was made, and of a whole scope, whose artifact has to follow."""

    note: Path
    move: Move
    scope: bool

    def over(self, tenant: TenantContext) -> None:
        """What is open meanwhile is waited for by nobody, as each call would: the next one that
        finds the note is here again."""
        with one_wait(0), contextlib.suppress(OSError, HandlerError):
            self._drop_old_name(tenant)
            if self.move.entry is not None:
                _drop_slot(tenant, self.move.entry.id)
            if self.scope:
                _wait_for_artifact(self.note)
            else:
                self.note.unlink(missing_ok=True)

    def _drop_old_name(self, tenant: TenantContext) -> None:
        """Of a file that came back and has its name in the trash yet (POSIX): that name goes."""
        if self.move.what is not What.RESTORE:
            return
        source, target = self.move.places(tenant)
        left, came = _look(source), _look(target)
        if left is not None and came is not None and _one(left, came):
            source.unlink()


def settle(tenant: TenantContext) -> None:
    """Finish what a process that is gone began, or drop its note. It raises nothing: a level that
    is only read, or whose catalog is locked, is read as it is."""
    if tenant.read_only or not _notes(tenant) or held_catalog() is not None:
        return
    with contextlib.suppress(HandlerError, OSError):
        if not any(Move.read(note) for note in _notes(tenant)):
            return
        catalog = StorageCatalog(tenant.catalog_path(StorageCatalog.NAME))
        if not catalog.path.exists():
            return
        with brief_waits(WAIT_MS), catalog:
            with catalog.transaction():
                settled = _settle_in(catalog, tenant)
            for one in settled:
                one.over(tenant)


def _notes(tenant: TenantContext) -> list[Path]:
    folder = tenant.temp / MOVES
    try:
        return [folder / name for name in sorted(os.listdir(folder)) if _NOTE.fullmatch(name)]
    except OSError:  # nearly always: there is none
        return []


def _settle_in(cat: StorageCatalog, tenant: TenantContext) -> list[_Settled]:
    """Settle each note, in the caller's transaction, which nobody moves anything beside. What it
    can't tell of (a link on the way, a folder it may not look into) it leaves for another time."""
    settled: list[_Settled] = []
    notes = _notes(tenant)
    if not notes:
        return settled
    try:
        temp_folders.folder(tenant, MOVES)
    except HandlerError:  # it is a link: none of these is a note of toft's
        return settled
    for note in notes:
        move = Move.read(note)
        if move is None:
            continue
        with contextlib.suppress(OSError):
            if _on_a_link(tenant, move):
                continue
            made = move.written(cat) or (move.made(tenant) and _finish(cat, tenant, move))
            settled.append(_Settled(note, move, made and move.has_artifact))
    return settled


def _on_a_link(tenant: TenantContext, move: Move) -> bool:
    """Whether a link is on the way to where it moved: what is behind one says nothing."""
    from toft.storage.scopes import checked_folder  # it imports this module

    try:
        if move.entry is not None:
            temp_folders.folder(tenant, TRASH)
        if move.scope is not None:
            checked_folder(tenant, move.scope.name)
            checked_folder(tenant, move.to or move.scope.name)
    except HandlerError:
        return True
    return False


def _finish(cat: StorageCatalog, tenant: TenantContext, move: Move) -> bool:
    """Write the rows of a move that was made. False where that is not to be done, or not whole:
    another scope has its name by now, or this one is there again."""
    source, _ = move.places(tenant)
    if move.what is What.TRASH:
        row = cat.scope(move.scope.name) if move.scope is not None else None
        goes = move.scope is None or (
            row is not None and row.id == move.scope.id and _look(source) is None
        )
        (move if goes else replace(move, scope=None)).write(cat)
        return goes
    if move.scope is not None:
        name = move.to or move.scope.name
        mine = move.scope.name if move.what is What.RENAME else None
        if cat.scope(name) is not None or cat.nested(name, mine) is not None:
            return False
    if move.what is What.RESTORE and move.scope is not None:
        alias = move.scope.alias
        if cat.scope_with_id(move.scope.id) is not None or (alias and cat.alias_user(alias)):
            return False
    move.write(cat)
    if move.what is What.RESTORE and move.scope is not None and move.scope.is_lake:
        from toft.storage.scopes import write_lake_toml  # it imports this module

        with contextlib.suppress(HandlerError):  # the doctor names one that is out of step
            write_lake_toml(tenant, move.scope)
    return True


def tidy(tenant: TenantContext, trash_id: str) -> None:
    """Take away slot `trash_id` of the trash once nothing is in it but what toft put there."""
    with contextlib.suppress(OSError, HandlerError):
        _drop_slot(tenant, trash_id)


def _drop_slot(tenant: TenantContext, trash_id: str) -> None:
    holder = temp_folders.folder(tenant, TRASH)
    slot = holder / trash_id if holder is not None else None
    if slot is None or not slot.lexists() or slot.is_link() or (slot / DATA).lexists():
        return
    (slot / ORIGIN).unlink(missing_ok=True)
    slot.rmdir()


# -- its artifact -----------------------------------------------------------------------------


def _wait_for_artifact(note: Path) -> None:
    os.replace(note, note.with_name(note.stem + _DONE))


def followed(tenant: TenantContext, what: What, scope_id: str) -> None:
    """The artifact of a whole scope was asked to follow this move of it: its note goes."""
    for note, move in finished(tenant):
        if move.what is what and move.scope is not None and move.scope.id == scope_id:
            with contextlib.suppress(OSError):  # one that stays: once more at the next sweep
                when_let_go(partial(note.unlink, missing_ok=True))


def finished(tenant: TenantContext) -> list[tuple[Path, Move]]:
    """The moves of whole scopes whose rows are committed, with their notes: the artifact of each
    has yet to follow."""
    folder = tenant.temp / MOVES
    try:
        names = sorted(name for name in os.listdir(folder) if name.endswith(_DONE))
    except OSError:
        return []
    found = [(folder / name, Move.read(folder / name)) for name in names]
    return [(note, move) for note, move in found if move is not None and move.scope is not None]
