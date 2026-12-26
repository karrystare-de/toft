"""Reading across scopes: `storage.search` finds files by name and text in any scope, lakes
and module scopes included, and `storage.entries` lists a folder's for the shell's Tab. Both
walk a scope through scoped paths: a folder link or junction is never entered, and a file link
is read only when it stays in its scope.

A search of the whole tenant leaves out runtimes and the store (installed code, not data);
naming one still searches it. A temp scope is storage's, and never searched."""

from __future__ import annotations

import fnmatch
import itertools
import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from toft.core.ages import parse_age
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath, unservable
from toft.core.search import folded, folded_words, holds_words
from toft.core.sizes import human_size
from toft.core.tenant import TenantContext
from toft.dispatch import Outcome, Request
from toft.storage.base import SCOPE_FIELD, StorageHandler
from toft.storage.catalog import ScopeRow, StorageCatalog, read_catalog
from toft.storage.scopes import Requester, find_scope, refuse_temp, scoped

TEXT_MAX_BYTES = 10 * 2**20  # a text search skips bigger files
LINES_PER_FILE = 5
LINE_CHARS = 200
BINARY_PROBE = 8192  # a NUL byte in this much of a file makes it binary
MAX_ENTRIES = 200  # more is no list to pick from
SKIP_DIRS = frozenset({".git", ".venv", "node_modules", "__pycache__"})  # rebuildable, or git's


@dataclass(frozen=True, kw_only=True)
class SearchParams(Params):
    scope: str | None = field(
        default=None,
        metadata={"help": "Only this scope (default: every scope).", "complete": "scope"},
    )
    name: str | None = field(
        default=None,
        metadata={
            "help": "A file name glob (*.csv), or words of the name in any order, in any case "
            "and with or without their marks."
        },
    )
    text: str | None = field(
        default=None,
        metadata={
            "help": "Text inside files, in any case and with or without its marks; shows the "
            "matched lines."
        },
    )
    limit: int = field(default=200, metadata={"help": "At most this many matches."})
    newer_than: str | None = field(
        default=None, metadata={"help": "Only files changed within this age, e.g. 2d."}
    )
    older_than: str | None = field(
        default=None, metadata={"help": "Only files not changed for this age, e.g. 30d."}
    )
    min_bytes: int | None = field(default=None, metadata={"help": "Only files at least this big."})
    max_bytes: int | None = field(default=None, metadata={"help": "Only files at most this big."})


@dataclass(frozen=True)
class Window:
    """Which files a search takes by change time and size."""

    low: float
    high: float
    min_bytes: int | None
    max_bytes: int | None

    def takes(self, found: os.stat_result) -> bool:
        if not self.low <= found.st_mtime <= self.high:
            return False
        size = found.st_size
        return not (
            (self.min_bytes is not None and size < self.min_bytes)
            or (self.max_bytes is not None and size > self.max_bytes)
        )


def window(p: SearchParams) -> Window:
    now = datetime.now(UTC)
    low = (now - parse_age(p.newer_than, "newer_than")).timestamp() if p.newer_than else None
    high = (now - parse_age(p.older_than, "older_than")).timestamp() if p.older_than else None
    for key, value, lowest in (
        ("limit", p.limit, 1),
        ("min_bytes", p.min_bytes, 0),
        ("max_bytes", p.max_bytes, 0),
    ):
        if value is not None and value < lowest:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`{key}` must be {lowest} or more",
                "e.g. --limit 200, --min-bytes 1024",
            )
    return Window(
        float("-inf") if low is None else low,
        float("inf") if high is None else high,
        p.min_bytes,
        p.max_bytes,
    )


def name_matches(name: str, pattern: str) -> bool:
    if any(c in pattern for c in "*?["):
        return fnmatch.fnmatch(folded(name), folded(pattern))
    return holds_words(name, folded_words(pattern))


def walk(folder: ScopedPath) -> Iterator[ScopedPath]:
    """The files and links under `folder`, by name; a folder link or junction is listed, never
    entered, and SKIP_DIRS are left out."""
    with os.scandir(folder.os_path_to_read()) as listing:
        entries = sorted(
            (e.name, e.is_dir(follow_symlinks=False) and not e.is_junction()) for e in listing
        )
    for name, is_folder in entries:
        if is_folder:
            if name not in SKIP_DIRS:
                yield from walk(folder / name)
        else:
            yield folder / name


def grep(path: ScopedPath, needle: str) -> list[tuple[int, str]] | None:
    """The lines holding `needle` (`folded`), number and text, at most LINES_PER_FILE; None for a
    binary file. It is one text, its spaces too, since a line of code is looked for as it is."""
    data = path.read_bytes()
    if b"\0" in data[:BINARY_PROBE]:
        return None
    hits = []
    for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
        if needle in folded(line):
            hits.append((number, line.strip()[:LINE_CHARS]))
            if len(hits) == LINES_PER_FILE:
                break
    return hits


def to_search(cat: StorageCatalog | None, scope: str | None, who: Requester) -> list[ScopeRow]:
    """The scopes a search walks: the one named, or every scope but runtimes, the store and
    temp scopes."""
    if scope is not None:
        row = find_scope(cat, scope, who.reserved)
        refuse_temp(row, "searching")
        return [row]
    if cat is None:
        return []
    return [r for r in cat.scopes() if not r.is_sealed]


def search(
    cat: StorageCatalog | None, tenant: TenantContext, p: SearchParams, who: Requester
) -> dict[str, Any]:
    limits = window(p)
    needle = folded(p.text) if p.text else None
    matches: list[dict[str, Any]] = []
    skipped = {"skipped_large": 0, "skipped_binary": 0, "skipped_links": 0}
    truncated = False
    for row in to_search(cat, p.scope, who):
        root = scoped(tenant, row, "", writable=False)
        if not root.is_dir():
            continue
        for path in walk(root):
            try:
                found = os.stat(path.os_path_to_read())
            except HandlerError:  # a link out of the scope, or a hard-linked file
                skipped["skipped_links"] += 1
                continue
            except FileNotFoundError:  # gone meanwhile, or a dangling link
                continue
            if not stat.S_ISREG(found.st_mode):  # a folder link: never entered
                continue
            if (p.name and not name_matches(path.name, p.name)) or not limits.takes(found):
                continue
            hit = {"scope": row.name, "path": path.relative}
            if needle is None:
                matches.append({**hit, "bytes": found.st_size})
            elif found.st_size > TEXT_MAX_BYTES:
                skipped["skipped_large"] += 1
            elif (lines := grep(path, needle)) is None:
                skipped["skipped_binary"] += 1
            else:
                matches += [{**hit, "line": n, "text": t} for n, t in lines]
            if len(matches) > p.limit:
                matches, truncated = matches[: p.limit], True
                break
        if truncated:
            break
    report: dict[str, Any] = {"matches": matches, "truncated": truncated}
    if needle is not None:
        report.update(
            skipped_large=skipped["skipped_large"], skipped_binary=skipped["skipped_binary"]
        )
        if skipped["skipped_large"]:
            report["note"] = f"files over {human_size(TEXT_MAX_BYTES)} are not searched for text"
    report["skipped_links"] = skipped["skipped_links"]
    return report


class Search(StorageHandler):
    """Find files by name or text, in one scope or in all of them (lakes and modules' too).

    A text match shows its lines with their numbers."""

    name = "storage.search"
    params_cls = SearchParams
    safety_tier = "S0"
    history_keys = ("truncated",)

    def on_handle(self, request: Request) -> Outcome:
        p: SearchParams = request.params
        with read_catalog(self.tenant) as cat:
            report = search(cat, self.tenant, p, self.requester(request))
        return Outcome(report=report)


@dataclass(frozen=True, kw_only=True)
class EntriesParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
    dir: str = field(
        default="", metadata={"help": "The folder in the scope the paths are under, or `.`."}
    )
    typed: str = field(
        default="", metadata={"help": "What each path starts with: a folder in it is listed."}
    )
    deep: bool = field(
        default=False,
        metadata={"help": "Every file below the folder, rather than what is right in it."},
    )


class Entries(StorageHandler):
    """The paths in a folder of a scope that start with what is typed so far (for the shell's
    Tab), at most 200. A folder's path ends in `/`; a link that leaves the scope is left out."""

    name = "storage.entries"
    params_cls = EntriesParams
    safety_tier = "S0"
    hidden = True
    history_keys = ("truncated",)

    def on_handle(self, request: Request) -> Outcome:
        p: EntriesParams = request.params
        inside, _, start = p.typed.rpartition("/")
        with read_catalog(self.tenant) as cat:
            row = find_scope(cat, p.scope, self.requester(request).reserved)
            refuse_temp(row, "listing its files")
        base = scoped(self.tenant, row, "" if p.dir == "." else p.dir.strip("/"), writable=False)
        folder = base / inside if inside else base
        found: list[dict[str, str]] = []
        if folder.is_dir():
            paths = _files_below(folder, start) if p.deep else _entries(folder, start)
            under = f"{base.relative}/" if base.relative else ""
            for path, kind in itertools.islice(paths, MAX_ENTRIES + 1):
                shown = path.relative.removeprefix(under) + ("/" if kind == "folder" else "")
                found.append({"path": shown, "name": path.name, "kind": kind})
        return Outcome(
            report={"entries": found[:MAX_ENTRIES], "truncated": len(found) > MAX_ENTRIES}
        )


def _entries(folder: ScopedPath, start: str) -> Iterator[tuple[ScopedPath, str]]:
    """What is right in `folder` with a name that starts with `start`, by name, and whether it
    is a file or a folder; a dotted name only when `start` has its dot."""
    with os.scandir(folder.os_path_to_read()) as listing:
        entries = sorted(
            (e.name, e.is_dir(follow_symlinks=False) and not e.is_junction())
            for e in listing
            if e.name.startswith(start) and (start or not e.name.startswith("."))
        )
    for name, is_folder in entries:
        if unservable(name):
            continue
        if is_folder:
            yield folder / name, "folder"
        elif _is_file(folder / name):
            yield folder / name, "file"


def _files_below(folder: ScopedPath, start: str) -> Iterator[tuple[ScopedPath, str]]:
    """The files below `folder`, as a search walks them, whose path in it starts with
    `start`."""
    under = len(folder.relative) + 1 if folder.relative else 0
    for path in walk(folder):
        if path.relative[under:].startswith(start) and _is_file(path):
            yield path, "file"


def _is_file(path: ScopedPath) -> bool:
    """Whether a read of `path` finds a file: no pipe, no link out of the scope, not gone."""
    try:
        return stat.S_ISREG(os.stat(path.os_path_to_read()).st_mode)
    except (HandlerError, FileNotFoundError):
        return False


HANDLERS = (Search, Entries)
