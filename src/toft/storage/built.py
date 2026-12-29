"""What `storage.build` writes into a project's `dist/`: an sdist and a wheel, which are made to be
handed on. None that holds a `.env` file is kept, whatever backend made it: hatchling leaves out
what `.gitignore` names, others take what they are told, or all there is. Only the names in an
archive are read: nothing is unpacked, and no file's text."""

from __future__ import annotations

import contextlib
import tarfile
import zipfile
import zlib
from collections.abc import Iterable
from dataclasses import dataclass

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.storage import template
from toft.storage.catalog import ScopeRow
from toft.storage.uv import DIST

try:
    from lzma import LZMAError
except ImportError:  # a Python built without it: its tarfile refuses an xz by itself

    class LZMAError(Exception): ...


IN_BUILD = "ENV_FILE_IN_BUILD"
SDISTS = (".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")
WHEELS = (".whl", ".zip", ".egg")
SHOWN = 5  # names in one message
# an older sdist of this size is unpacked in a moment for its names; the doctor passes over others
QUICK = 20 * 1024 * 1024
_NO_ARCHIVE = (
    OSError, EOFError, ValueError, tarfile.TarError, zipfile.BadZipFile, zlib.error, LZMAError
)  # fmt: skip


@dataclass(frozen=True)
class Held:
    """A file of `dist/` and the `.env` files in it; `gone`: toft deleted it."""

    name: str
    files: tuple[str, ...]
    gone: bool = False


def written(folder: ScopedPath) -> dict[str, int]:
    """When each file in `folder` was last written, by name (none when it is missing)."""
    if not folder.is_dir() or folder.is_link():
        return {}
    return {f.name: f.stat().st_mtime_ns for f in folder.iterdir() if f.is_file()}


def since(folder: ScopedPath, was: dict[str, int]) -> list[str]:
    """The files in `folder` that were written since it was as `was` says (`written`)."""
    return sorted(name for name, at in written(folder).items() if was.get(name) != at)


def env_files_in(archive: ScopedPath) -> tuple[str, ...]:
    """The `.env` files in an sdist or a wheel, by their paths there; none for another file, and
    for one that is no archive after all."""
    name = archive.name.lower()
    try:
        if name.endswith(WHEELS):
            with archive.open("rb") as file, zipfile.ZipFile(file) as wheel:
                inside = [one.filename for one in wheel.infolist() if not one.is_dir()]
        elif name.endswith(SDISTS):
            with archive.open("rb") as file, tarfile.open(fileobj=file) as sdist:
                inside = [one.name for one in sdist if not one.isdir()]
        else:
            return ()
    except _NO_ARCHIVE:
        return ()
    return tuple(sorted(p for p in inside if template.ENV_FILE.fullmatch(p.rpartition("/")[2])))


def drop(dist: ScopedPath, names: Iterable[str]) -> list[Held]:
    """Delete those of the files `names` in `dist`, which a build has just written, that hold a
    `.env` file, and say which."""
    found = []
    for name in names:
        if files := env_files_in(dist / name):
            gone = False
            with contextlib.suppress(OSError):  # another program has it open: said by its name
                (dist / name).unlink()
                gone = True
            found.append(Held(name, files, gone))
    return found


def refused(row: ScopeRow, found: list[Held]) -> HandlerError:
    """The build of a project whose archives held `.env` files."""
    said = "; ".join(f"{DIST}/{one.name} held {_named(one.files)}" for one in found)
    left = [f"{DIST}/{one.name}" for one in found if not one.gone]
    what = "toft deleted what held one" if not left else "delete what held one"
    then = f" ({', '.join(left)} could not be deleted: a program has it open)" if left else ""
    return HandlerError(
        ErrorCategory.CONFLICT,
        IN_BUILD,
        f"the build of {row.name} put settings and secrets into what others get: {said}. "
        f"{what[0].upper()}{what[1:]}{then}",
        _keep_out(row),
    )


def older(row: ScopeRow, files: ScopedPath) -> tuple[list[str], Issue | None]:
    """The files of project `row`'s `dist/` that hold a `.env` file, for the doctor, and what it
    says of them."""
    dist = files / DIST
    found = []
    for name in sorted(written(dist)):
        if name.lower().endswith(SDISTS) and (dist / name).stat().st_size > QUICK:
            continue
        if held := env_files_in(dist / name):
            found.append(Held(name, held))
    if not found:
        return [], None
    said = "; ".join(f"{DIST}/{one.name} holds {_named(one.files)}" for one in found[:SHOWN])
    issue = Issue(
        IN_BUILD,
        f"settings and secrets are in what a build of {row.name} left: {said}",
        "Delete it in the project's folder, and give it to nobody. If somebody has it, change each "
        f"secret in it where it is used. {_keep_out(row)}",
        ErrorCategory.CONFLICT,
    )
    return [f"{DIST}/{one.name}" for one in found], issue


def _keep_out(row: ScopeRow) -> str:
    return (
        f"To keep them out, add the lines to .gitignore: toft storage project_update {row.name} "
        "(hatchling goes by it). Another backend has a setting of its own: the line "
        "`global-exclude .env*` in MANIFEST.in for setuptools; for uv_build, source-exclude and "
        'wheel-exclude = [".env*"] under [tool.uv.build-backend].'
    )


def _named(files: tuple[str, ...]) -> str:
    shown = ", ".join(files[:SHOWN])
    return shown if len(files) <= SHOWN else f"{shown} and {len(files) - SHOWN} more"
