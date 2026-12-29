"""A project's files as they were before uv changed them: after a dry run, and after a call that was
ended part way (Cancel, Ctrl-C, a console that stops). uv writes `pyproject.toml` before it asks the
index anything, and takes that back when it fails, but not when it is ended.

The owner may save the same file meanwhile. So a file is put back only while it differs from what it
was by no more than what this call asked uv to write (`uvs_own`): an edit of the owner's stays, with
what uv wrote beside it, and that is said."""

from __future__ import annotations

import contextlib
import re
import sys
import tomllib
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from typing import IO, Any

from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import unbroken
from toft.core.packages import package_name
from toft.core.scoped_paths import ScopedPath
from toft.storage import uv

PYPROJECT, LOCK = uv.WATCHED
PYTHON = ".python-version"
FILES = (*uv.WATCHED, PYTHON)  # what uv writes in a project beside its venv
_QUOTED = re.compile(r'"(?:\\.|[^"\\])*"|\'[^\']*\'')


@dataclass(frozen=True)
class Asked:
    """What a call asks uv to write in a project's files: the `packages` it adds, takes out or
    upgrades (requirements), and the `python` it pins."""

    packages: tuple[str, ...] = ()
    python: str | None = None


NOTHING = Asked()


# -- whose a change is -----------------------------------------------------------------------


def uvs_own(before: bytes | None, now: bytes | None, packages: Sequence[str]) -> bool:
    """Whether `pyproject.toml` differs from what it was by no more than uv adding `packages` or
    taking them out: their requirements and sources, and main's indexes. How it is laid out does
    not count, as uv lays a list out anew; a comment does."""
    if before == now:
        return True
    if before is None or now is None:
        return False
    names = frozenset(map(package_name, packages))
    indexes = frozenset(uv.main_indexes(uv.index_variables()))
    try:
        return _besides(before, names, indexes) == _besides(now, names, indexes)
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):  # nothing uv writes
        return False


def _besides(
    data: bytes, names: Collection[str], indexes: Collection[str]
) -> tuple[Any, list[str]]:
    """What a `pyproject.toml` says besides those packages and indexes, and its comments."""
    text = data.decode("utf-8-sig")
    meta = tomllib.loads(text)
    for listed in uv.requirement_lists(meta).values():
        if isinstance(listed, list):
            listed[:] = [one for one in listed if not _names(one, names)]
    settings = meta.get("tool", {}).get("uv", {})
    if isinstance(settings.get("index"), list):
        settings["index"] = [i for i in settings["index"] if not _is_mains(i, indexes)]
    if isinstance(settings.get("sources"), dict):
        settings["sources"] = {
            name: at for name, at in settings["sources"].items() if not _names(name, names)
        }
    return _filled(meta), _comments(text, names)


def _names(requirement: Any, names: Collection[str]) -> bool:
    return isinstance(requirement, str) and package_name(requirement) in names


def _is_mains(index: Any, indexes: Collection[str]) -> bool:
    return isinstance(index, dict) and str(index.get("url", "")).rstrip("/") in indexes


def _filled(value: Any) -> Any:
    """`value` without the tables and lists in it that hold nothing: uv makes one to write in."""
    if isinstance(value, dict):
        kept = {key: _filled(one) for key, one in value.items()}
        return {key: one for key, one in kept.items() if one not in ({}, [])}
    return [_filled(one) for one in value] if isinstance(value, list) else value


def _comments(text: str, names: Collection[str]) -> list[str]:
    """The comments in `text`, but one beside a package of `names`, which goes with its line."""
    found = []
    for line in text.splitlines():
        if any(_names(quoted[1:-1], names) for quoted in _QUOTED.findall(line)):
            continue
        _, mark, said = _QUOTED.sub("", line).partition("#")
        if mark:
            found.append(said.strip())
    return found


# -- a call that was ended part way ----------------------------------------------------------


class Before:
    """A project's files as they are before a call changes them."""

    def __init__(self, project: uv.Project, asked: Asked) -> None:
        self._files, self._asked = project.files, asked
        self._were = {name: _read(self._files / name) for name in FILES}

    def put_back(self) -> None:
        """Put back each file that holds what the call wrote, and say so in the run's log; one the
        owner changed meanwhile stays, and a changed `pyproject.toml` keeps the `uv.lock` that is
        there."""
        now = {name: _read(self._files / name) for name in FILES}
        changed = [name for name in FILES if now[name] != self._were[name]]
        theirs = [name for name in changed if not self._ours(name, now[name])]
        if PYPROJECT in theirs and LOCK in changed:
            theirs.append(LOCK)
        put, stuck = [], []
        for name in changed:
            if name not in theirs:
                try:
                    _write(self._files / name, self._were[name])
                except (OSError, HandlerError):
                    stuck.append(name)
                else:
                    put.append(name)
        if put:
            _say(f"{_listed(put)} as before the call: toft put back what uv wrote")
        if theirs:
            _say(f"{_listed(theirs)} not put back, as you changed it meanwhile: look what uv wrote")
        if stuck:
            _say(f"{_listed(stuck)} could not be put back: git shows what uv wrote")

    def _ours(self, name: str, now: bytes | None) -> bool:
        if name == PYPROJECT:
            return uvs_own(self._were[name], now, self._asked.packages)
        if name == PYTHON:
            return now is not None and now.decode("utf-8", "replace").strip() == self._asked.python
        return True  # uv.lock: only uv writes it


@contextlib.contextmanager
def as_it_was(project: uv.Project, asked: Asked) -> Iterator[None]:
    """The block runs uv on `project`: ended part way, it leaves the project's files as they
    were. uv puts its own changes back when it fails."""
    before = Before(project, asked)
    try:
        yield
    except Exception:
        raise
    except BaseException:
        unbroken(before.put_back)()
        raise


def _read(path: ScopedPath) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def _write(path: ScopedPath, data: bytes | None) -> None:
    if data is None:
        path.unlink(missing_ok=True)
    else:
        path.write_bytes(data)


def _listed(names: Sequence[str]) -> str:
    return f"{' and '.join(names)} {'is' if len(names) == 1 else 'are'}"


def _say(text: str) -> None:
    sys.stderr.write(f"toft: {text}\n")


# -- dry runs --------------------------------------------------------------------------------

KEPT = "kept"  # the marker: which of uv.WATCHED a dry run found, written after their copies
ASKED = "asked"  # the packages it asked for, one a line
HOLDER = "lock"  # held by the process whose dry run keeps the files


def dry_run(
    runner: uv.Runner,
    project: uv.Project,
    words: Sequence[str],
    failed: uv.Failed,
    kept: ScopedPath,
    asked: Asked,
) -> list[dict[str, str | None]]:
    """What uv `words` would change in uv.lock, by package: uv runs on the project's files,
    which are then put back as they were, whatever uv did (`uv add` and `uv remove` have no
    dry run of their own, uv 0.13.1). Their copies, then a marker, go in `kept` (the
    project's temp folder) before uv starts, so a dry run that dies on the way is put back
    by the next operation on the project (`put_back_left`). EDITED_MEANWHILE when the owner
    changed `pyproject.toml` while it ran: that stays."""
    held = _hold(project.scope, kept)
    try:
        before = _keep(project, kept, asked)
        try:
            uv.run_uv(runner, project, words, failed)
            after = _read(project.files / LOCK)
        finally:
            put_back(project.scope, project.files, kept)
    finally:
        locks.unlock(held)
    return uv.lock_changes(before, after)


def put_back_left(scope: str, files: ScopedPath, kept: ScopedPath) -> None:
    """The project's files (`files`) put back from `kept` when a dry run left its marker
    there and died; DRY_RUN_RUNNING when it still runs, as the files are not yet back."""
    if not (kept / KEPT).is_file():
        return
    held = _hold(scope, kept)
    try:
        put_back(scope, files, kept)
    finally:
        locks.unlock(held)


def _hold(scope: str, kept: ScopedPath) -> IO[bytes]:
    """The lock a dry run holds while it keeps the project's files: an OS lock, which the
    OS drops when the process dies. DRY_RUN_RUNNING when another holds it."""
    held = locks.try_lock((kept / HOLDER).os_path_to_write())
    if held is None:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "DRY_RUN_RUNNING",
            f"a dry run is running in {scope}, and its pyproject.toml and uv.lock are not yet "
            "put back",
            "Wait for it to end, then run this again: it puts both back as they were.",
        )
    return held


def _keep(project: uv.Project, kept: ScopedPath, asked: Asked) -> bytes | None:
    """Copies of the project's WATCHED files in `kept`, then the marker naming those that
    were there: each written beside, then moved in place (os.replace). The uv.lock kept."""
    found = {name: _read(project.files / name) for name in uv.WATCHED}
    there = [name for name, data in found.items() if data is not None]
    for name in there:
        (kept / name).write_bytes(found[name] or b"")
    (kept / ASKED).write_bytes("\n".join(asked.packages).encode("utf-8"))
    (kept / KEPT).write_bytes("\n".join(there).encode("utf-8"))
    return found[LOCK]


def put_back(scope: str, files: ScopedPath, kept: ScopedPath) -> None:
    """The project's WATCHED files as the copies in `kept` hold them (one the marker does
    not name is removed), each written beside, then moved over its file (os.replace); then
    the marker goes. Until it goes, the next operation puts them back again. EDITED_MEANWHILE,
    with nothing put back, when `pyproject.toml` holds more than the dry run's own changes."""
    there = (kept / KEPT).read_bytes().decode("utf-8").split("\n")
    were = {name: (kept / name).read_bytes() if name in there else None for name in uv.WATCHED}
    asked = (_read(kept / ASKED) or b"").decode("utf-8").split("\n")
    packages = [one for one in asked if one]
    if not uvs_own(were[PYPROJECT], _read(files / PYPROJECT), packages):
        (kept / KEPT).unlink()
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "EDITED_MEANWHILE",
            f"{PYPROJECT} of {scope} was changed while a dry run of toft had uv write in it, so "
            "toft left your change, with what uv wrote beside it",
            f"Look for what you did not write in {PYPROJECT} ({', '.join(packages) or 'uv.lock'}) "
            "and take it out, then run this again.",
        )
    for name, data in were.items():
        _write(files / name, data)
    (kept / KEPT).unlink()
