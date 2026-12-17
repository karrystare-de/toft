"""Where a path lies under `TOFT_HOME`, decided by file identity (`os.path.samefile`) and
on-disk names, never by spelling: on a case-insensitive volume `TENANTS/Acme` is the same
folder as `tenants/acme`, and a link is followed to where it leads."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

# TOFT_HOME's layout: the one place its folders' names are spelled.
# TOFT_HOME/tenants/<tenant>/{catalogs,files,temp}/
TENANTS = "tenants"
CATALOGS = "catalogs"
FILES = "files"
TEMP = "temp"
OWN_AREAS = (CATALOGS, FILES, TEMP)

# outside: not under TOFT_HOME; above: holds TOFT_HOME; home: in TOFT_HOME but in no
# tenant's folder; tenants: the tenants folder itself; tenant: another tenant's folder;
# own: the tenant's own folder, outside its three; catalogs, files, temp: one of those three
Area = Literal[
    "outside", "above", "home", "tenants", "tenant", "own", "catalogs", "files", "temp"
]  # fmt: skip

type Listing = dict[Path, frozenset[str]]  # each folder's names, listed once per call


class ReadOnlyPath(Path):
    """A path in a level that is only read: personal, as a tenant session reads it. Every
    path made from one (`/`, `parent`, `with_name`) is one too, and a `Catalog` opened at
    one is read-only, however it was made. `Path(p)` or `str(p)` drops the mark: only toft's
    own code does that, on purpose."""


@dataclass(frozen=True)
class Place:
    area: Area
    tenant: str | None = None  # the tenant whose folder it is in, by its on-disk name
    rest: str = ""  # the POSIX path below the area's folder, in on-disk names


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def case_insensitive(folder: Path) -> bool:
    """Whether the volume holding `folder` ignores case. The probe only works for an
    existing folder whose name has letters: it looks the name up in the other case."""
    swapped = folder.parent / folder.name.swapcase()
    return swapped.exists() and _same(swapped, folder)


def _disk_name(parent: Path, name: str, cache: Listing) -> str:
    """`name`'s spelling on disk inside `parent` (it exists); asked only on a
    case-insensitive volume, where the given spelling may differ."""
    if parent not in cache:
        try:
            cache[parent] = frozenset(os.listdir(parent))
        except OSError:
            cache[parent] = frozenset()
    entries = cache[parent]
    if name in entries:
        return name
    folded = name.casefold()
    for entry in sorted(entries):
        if entry.casefold() == folded and _same(parent / entry, parent / name):
            return entry
    return name


def _eq(a: str, b: str, insensitive: bool) -> bool:
    return a.casefold() == b.casefold() if insensitive else a == b


def locate(home: Path, own: str, path: Path, cache: Listing | None = None) -> Place:
    """The area `path` (links followed) lies in, for the tenant `own`. Pass one `cache` for
    many paths (a folder's files) so each folder is listed once."""
    cache = {} if cache is None else cache
    real = Path(path).resolve()
    tail: list[str] = []  # the parts that do not exist, outermost first, as given
    cur = real
    while not cur.exists() and cur != cur.parent:
        tail.insert(0, cur.name)
        cur = cur.parent
    if not home.exists():
        return Place("outside")
    if not tail and any(_same(h, cur) for h in (home, *home.parents)):
        return Place("home" if _same(home, cur) else "above")
    for ancestor in (cur, *cur.parents):
        if _same(ancestor, home):
            # Probe a folder with letters in its name once a tenant exists; home otherwise.
            probe = home / TENANTS if (home / TENANTS).is_dir() else home
            insensitive = case_insensitive(probe)
            names, folder = [], ancestor
            for part in cur.relative_to(ancestor).parts:
                names.append(_disk_name(folder, part, cache) if insensitive else part)
                folder = folder / names[-1]
            return _interpret([*names, *tail], own, insensitive)
    return Place("outside")


def _interpret(names: list[str], own: str, insensitive: bool) -> Place:
    if not names or not _eq(names[0], TENANTS, insensitive):
        return Place("home", rest="/".join(names))
    if len(names) == 1:
        return Place("tenants")
    tenant, rest = names[1], names[2:]
    if not _eq(tenant, own, insensitive):
        return Place("tenant", tenant, "/".join(rest))
    for area in OWN_AREAS:
        if rest and _eq(rest[0], area, insensitive):
            return Place(area, own, "/".join(rest[1:]))
    return Place("own", own, "/".join(rest))
