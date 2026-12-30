"""Scopes: named folders in a tenant's `files/`, each with a row in the storage catalog. A
scope's name is its folder's path under `files/`; `/` in a name only groups scopes, as no scope
sits inside another. Storage alone turns a name into a path (`checked_folder`, then a
`ScopedPath`)."""

from __future__ import annotations

import contextlib
import difflib
import errno
import json
import os
import re
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import new_id
from toft.core.interrupts import unbroken
from toft.core.names import free_names, validate_scope_name
from toft.core.paths import (
    LAKE_TOML,
    LONG_PATHS_HINT,
    WIN_ACCESS_DENIED,
    WIN_HELD_OPEN,
    case_insensitive,
    folder_closed,
    held_open,
    locate,
    long_form,
    make_private_folder,
    path_too_long,
    when_let_go,
)
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import RUNTIMES_FOLDER
from toft.storage.catalog import (
    SEALED_KINDS,
    Kind,
    ScopeRow,
    StorageCatalog,
    now,
    read_catalog,
)

# made by toft itself, never by the owner's storage.create
RESERVED_KINDS: tuple[Kind, ...] = ("runtime", "store", "temp")
RUNTIMES = "runtimes"  # the module that makes runtimes and the store, and owns them
STORE = f"{RUNTIMES_FOLDER}/store"  # the tenant's one package store
LAKE_OWNER = "dataset"
_OWNERS: dict[Kind, str] = {"lake": LAKE_OWNER, "runtime": RUNTIMES, "store": RUNTIMES}


@dataclass(frozen=True)
class _Sealed:
    """How the refusals name a sealed kind: what one is, its name's shape, how to make one,
    and how it changes instead."""

    what: str
    shape: str
    made: str
    changes: str


_SEALED: dict[Kind, _Sealed] = {
    "runtime": _Sealed(
        what="a runtime",
        shape=f"{RUNTIMES_FOLDER}/NAME",
        made="Run: toft runtimes create NAME",
        changes=f"Only the {RUNTIMES} module changes a runtime, through storage's runtime "
        "operations, each naming the runtime: toft runtimes install, toft runtimes reset or "
        "toft runtimes remove.",
    ),
    "store": _Sealed(
        what="the package store",
        shape=STORE,
        made="Run: toft runtimes create NAME (the package store comes with the first runtime)",
        changes=f"Only the {RUNTIMES} module changes the package store, through storage's "
        "runtime operations, as it builds runtimes; toft runtimes gc frees the wheels no "
        "runtime uses.",
    ),
}
ALIAS = re.compile(r"^[a-z0-9][a-z0-9_-]{0,99}$")
# DuckDB schema names a lake's alias would shadow
RESERVED_ALIASES = frozenset(
    {"main", "memory", "temp", "scratch", "system", "information_schema", "pg_catalog"}
)
_SURROGATE = re.compile("[\ud800-\udfff]")


@dataclass(frozen=True)
class Filled:
    """What a setup put in a new scope's folder: what it adds to the report, and how to undo
    it."""

    report: dict[str, Any]
    undo: Callable[[], None]


# What fills a new scope's folder before its row is committed (a project's template).
type Setup = Callable[[ScopeRow], Filled]


@dataclass
class Made:
    """What `create` made for a new scope, for a caller that may undo it (`undo_create`): the
    folders it made, and what its setup filled them with."""

    folders: list[Path] = field(default_factory=list)
    filled: Filled | None = None


@dataclass(frozen=True)
class Requester:
    """Who asks storage for something: the module that made the call (`caller`, None for the
    user); the scope names modules keep their own files under (`reserved`: scope name ->
    module), which decide what that caller may name and write; and each module's operations
    that change things (`operations`), which a refusal names."""

    caller: str | None
    reserved: Mapping[str, str]
    operations: Mapping[str, tuple[str, ...]]

    def ways_to_change(self, module: str) -> str:
        """`module`'s operations that change things, as a hint names them."""
        found = self.operations.get(module)
        if found is None:
            return f"the {module} module, which is not installed here (install it to use them)"
        return f"the {module} module's own operations ({', '.join(found)})"


# -- text -----------------------------------------------------------------------------------


def lone_surrogate(text: str) -> bool:
    """Whether `text` holds a lone surrogate: text no catalog or file can keep."""
    return _SURROGATE.search(text) is not None


def validate_text(value: str | None, field: str) -> None:
    """INVALID_PARAMS for text no catalog can keep (a lone surrogate)."""
    if value and lone_surrogate(value):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"`{field}` is not valid Unicode (it has a lone surrogate)",
            f"Fix the text of `{field}`.",
        )


# -- rows ----------------------------------------------------------------------------------


def find_scope(
    cat: StorageCatalog | None, name: str, reserved: Mapping[str, str] | None = None
) -> ScopeRow:
    """Scope `name`'s row; SCOPE_NOT_FOUND with the closest name otherwise, or, for a module's
    own scope (`reserved`) not made yet, saying when its module makes it. `cat` is None when
    the tenant has no storage catalog yet."""
    row = None if cat is None else cat.scope(name)
    if row is not None:
        return row
    module = (reserved or {}).get(name)
    if module is not None:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "SCOPE_NOT_FOUND",
            f"scope {name!r} has not been made yet",
            f"It is the {module} module's own scope: the {module} module makes it on its "
            "first write, and until then it holds nothing.",
        )
    if name == RUNTIMES_FOLDER:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "SCOPE_NOT_FOUND",
            "runtimes is no scope: it is a plain folder holding the runtimes and the package store",
            f"See them: toft storage list --under {RUNTIMES_FOLDER}",
        )
    names = [] if cat is None else cat.names()
    near = difflib.get_close_matches(name, names, n=1)
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "SCOPE_NOT_FOUND",
        f"no scope {name!r}",
        (f"Did you mean `{near[0]}`? " if near else "")
        + (
            f"See them all: toft storage list, or make it: toft storage create {name}"
            if names
            else f"Run: toft storage create {name}"
        ),
    )


def named_folder(files: Path, name: str) -> Path:
    """Where scope `name`'s folder is in the tenant's `files` folder, unchecked: its name is
    its path there."""
    return files.joinpath(*name.split("/"))


def taken(cat: StorageCatalog, files: Path, name: str) -> bool:
    """Whether `name` is a scope, or a folder or file is already at its place."""
    return cat.scope(name) is not None or os.path.lexists(named_folder(files, name))


def exists_error(name: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.CONFLICT, "SCOPE_EXISTS", f"scope {name!r} exists", hint)


def refuse_nested(cat: StorageCatalog, name: str, moving: str | None = None) -> None:
    """SCOPE_NESTED when `name` would sit inside a scope or hold one: `/` only groups. A scope
    `moving` to `name` does not count."""
    other = cat.nested(name, other_than=moving)
    if other is None:
        return
    where = "inside" if name.startswith(other + "/") else "above"
    raise HandlerError(
        ErrorCategory.CONFLICT,
        "SCOPE_NESTED",
        f"{name!r} would sit {where} the scope {other!r}; no scope sits inside another",
        "Pick a name beside it: `/` only groups scopes (work/2026-q3 beside work/2026-q4), "
        "and a scope holds plain folders, not scopes.",
    )


def refuse_reserved_kind(kind: Kind, name: str, who: Requester) -> None:
    """KIND_RESERVED for a kind toft makes itself: temp always (storage makes one for each
    call that needs it), runtime and store from anyone but the runtimes module. A runtime or
    the store it names out of shape is INVALID_NAME."""
    if kind not in RESERVED_KINDS:
        return
    if kind == "temp":
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "KIND_RESERVED",
            "temp scopes are made by toft for each call that needs one, not with create",
            "Nothing to create: toft makes one when a call needs it and removes it afterwards.",
        )
    if who.caller != RUNTIMES:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "KIND_RESERVED",
            f"{kind} scopes are made by the {RUNTIMES} module",
            _SEALED[kind].made,
        )
    refuse_out_of_shape(kind, name)


def _out_of_shape(kind: Kind, name: str) -> str | None:
    """Why `name` is not of the one shape of `kind`, a runtime or the store, or None:
    `runtimes/<name>` for a runtime (never `runtimes/store`), `runtimes/store` for the
    store."""
    top, _, rest = name.partition("/")
    if kind == "store":
        return None if name == STORE else "a tenant has one package store, and it sits there"
    if name == STORE:
        return "'store' is the package store's"
    if top == RUNTIMES_FOLDER and rest and "/" not in rest:
        return None
    return f"a runtime sits right in {RUNTIMES_FOLDER}/, one segment below it"


def refuse_out_of_shape(kind: Kind, name: str) -> None:
    """INVALID_NAME unless `name` has the one shape of its kind (`_out_of_shape`)."""
    why = _out_of_shape(kind, name)
    if why is None:
        return
    shape = _SEALED[kind].shape
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_NAME",
        f"a {kind} scope is named {shape}",
        f"Create it as {shape}: {why}.",
    )


def in_runtimes_folder(name: str) -> bool:
    """Whether `name` is the runtimes folder (a plain folder, side by side with the scopes:
    no scope) or lies in it."""
    return name.partition("/")[0] == RUNTIMES_FOLDER


def _kept_for_runtimes(name: str, kind: Kind) -> bool:
    """Whether `name` is in the runtimes folder, where only a runtime or the store sits."""
    return in_runtimes_folder(name) and kind not in SEALED_KINDS


def _kept_by_other(name: str, who: Requester) -> str | None:
    """The module that keeps its own scope at `name`'s first segment, unless it is `who`."""
    module = who.reserved.get(name.partition("/")[0])
    return None if module is None or module == who.caller else module


def refuse_placement(
    cat: StorageCatalog,
    files: Path,
    name: str,
    who: Requester,
    *,
    kind: Kind = "folder",
    moving: str | None = None,
) -> None:
    """The guard every route that places a scope of `kind` at `name` runs first (create,
    rename and move, a module's own scope, a restore under a new name), whatever is there:
    - SCOPE_RESERVED at `runtimes` or in it for anything but a runtime or the store: it
      only groups them, a plain folder that is no scope and holds no other one;
    - SCOPE_NESTED inside a scope or above one (`moving`, the scope's old name, left out);
    - SCOPE_RESERVED at a module's own scope's name, for anyone but that module.
    A hint offers only names this guard takes and nothing is at yet."""
    if _kept_for_runtimes(name, kind):
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "SCOPE_RESERVED",
            f"{RUNTIMES_FOLDER}/ is a plain folder that holds only the runtimes and the package "
            f"store, which the {RUNTIMES} module makes; it is no scope and holds no other one",
            _such_as(free_places(cat, files, name, who, kind=kind, moving=moving, first=True)),
        )
    refuse_nested(cat, name, moving)
    module = _kept_by_other(name, who)
    if module is not None:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "SCOPE_RESERVED",
            f"{name.partition('/')[0]!r} is the {module} module's own scope",
            _such_as(free_places(cat, files, name, who, kind=kind, moving=moving, first=True)),
        )


def placeable(
    cat: StorageCatalog,
    files: Path,
    name: str,
    who: Requester,
    *,
    kind: Kind = "folder",
    moving: str | None = None,
) -> bool:
    """Whether the placement guard takes `name`, with no scope, folder or file at it yet, and
    a runtime or the store would have its shape there."""
    return (
        not _kept_for_runtimes(name, kind)
        and (kind not in SEALED_KINDS or _out_of_shape(kind, name) is None)
        and cat.nested(name, other_than=moving) is None
        and _kept_by_other(name, who) is None
        and not taken(cat, files, name)
    )


def free_places(
    cat: StorageCatalog,
    files: Path,
    name: str,
    who: Requester,
    *,
    kind: Kind = "folder",
    moving: str | None = None,
    first: bool = False,
) -> list[str]:
    """Up to three names like `name`, numbered (`work/q3-2`; with `first`, its first
    segment: `work-2/q3`), each one `placeable`."""
    top, _, rest = name.partition("/") if first else (name, "", "")

    def at(base: str) -> str:
        return f"{base}/{rest}" if rest else base

    def blocked(base: str) -> bool:
        return not placeable(cat, files, at(base), who, kind=kind, moving=moving)

    return [at(base) for base in free_names(top, blocked)]


def _such_as(free: list[str]) -> str:
    return f"Pick another name, such as {', '.join(free)}." if free else "Pick another name."


def folder_to_change(tenant: TenantContext, name: str, who: Requester, action: str) -> Path:
    """`checked_folder` for a route that makes, moves or removes scope `name`'s folder, behind
    the runtimes folder's seal: in `runtimes/` only the runtimes module changes a folder, so a
    route whose guard let another caller through still changes nothing there."""
    refuse_runtimes_folder(name, who, action)
    return checked_folder(tenant, name)


def refuse_runtimes_folder(
    name: str, who: Requester | None, action: str, row: ScopeRow | None = None
) -> None:
    """RUNTIME_MANAGED for `action` at `name` in the runtimes folder unless `who` is the
    runtimes module (None: nobody was named, so nobody passes). `row`, a runtime or the
    store, words it."""
    if not in_runtimes_folder(name) or (who is not None and who.caller == RUNTIMES):
        return
    if row is not None and row.is_sealed:
        raise runtime_managed(row, action)
    raise HandlerError(
        ErrorCategory.PERMISSION,
        "RUNTIME_MANAGED",
        f"{name} is in {RUNTIMES_FOLDER}/, which holds the runtimes and the package store: "
        f"{action} there is for the {RUNTIMES} module alone",
        f"See what is there: toft storage list --under {RUNTIMES_FOLDER}",
    )


# -- owners ----------------------------------------------------------------------------------


def sealed_hint(row: ScopeRow) -> str:
    """How a runtime or the store changes instead: only through the runtimes module."""
    return f"{_SEALED[row.kind].changes} Look at it with: toft storage show {row.name}"


def runtime_managed(row: ScopeRow, action: str) -> HandlerError:
    """RUNTIME_MANAGED: `action` (`writing inside it`, `marking it`) on a runtime or the store
    is storage's own runtime operations' alone, whoever asks."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "RUNTIME_MANAGED",
        f"{row.name} is {_SEALED[row.kind].what}: {action} is for storage's own runtime "
        "operations alone",
        sealed_hint(row),
    )


def refuse_sealed(row: ScopeRow, action: str) -> None:
    if row.is_sealed:
        raise runtime_managed(row, action)


def owner_hint(row: ScopeRow, who: Requester) -> str:
    """How to write into `row`'s scope instead: through the operations of its owner."""
    if row.is_sealed:
        return sealed_hint(row)
    if row.is_lake:
        return (
            "A lake's tables are written with toft dataset write and dropped with toft dataset "
            "drop; rename, move or trash the whole lake with toft storage."
        )
    if row.owner is None:
        return (
            f"Scope {row.name!r} is yours: a module writes into it with storage.write_file, "
            "and gets a path to write only in its own scope."
        )
    return f"Scope {row.name!r} is written by {who.ways_to_change(row.owner)}."


def not_owner(row: ScopeRow, who: Requester, action: str) -> HandlerError:
    """SCOPE_OWNED (LAKE_READ_ONLY in a lake): `action` inside `row`'s scope is its owner's."""
    whose = "you" if row.owner is None else f"the {row.owner} module"
    if row.is_lake:
        return HandlerError(
            ErrorCategory.PERMISSION,
            "LAKE_READ_ONLY",
            f"{row.name} is a lake: {action} inside it is the {row.owner} module's",
            owner_hint(row, who),
        )
    return HandlerError(
        ErrorCategory.PERMISSION,
        "SCOPE_OWNED",
        f"scope {row.name!r} belongs to {whose}: {action} inside it is its owner's alone",
        owner_hint(row, who),
    )


def refuse_non_owner(row: ScopeRow, who: Requester, action: str) -> None:
    """Refuse `action`, a write inside scope `row`, to anyone but its owner (a caller of None
    is the user, who owns the scopes no module does). Reads need no owner."""
    if who.caller != row.owner:
        raise not_owner(row, who, action)


def refuse_write(row: ScopeRow, who: Requester, action: str) -> None:
    """The refusal every write inside scope `row` through a storage operation runs first (a
    path to write, a file written, a folder made, a copy or a restore into it):
    RUNTIME_MANAGED in a runtime or the store, whoever asks, its owner included; otherwise
    SCOPE_OWNED for anyone but its owner."""
    refuse_sealed(row, f"{action} inside it")
    refuse_non_owner(row, who, action)


def temp_managed(name: str, action: str) -> HandlerError:
    """TEMP_MANAGED: a temp scope is storage's; its owner lists and shows it, nothing more."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "TEMP_MANAGED",
        f"{name} is a temp scope: {action} it is storage's alone",
        "Storage makes a temp scope for a call that needs one and removes it afterwards. "
        "Look at them with: toft storage list --kind temp, and toft storage show NAME",
    )


def refuse_temp(row: ScopeRow, action: str) -> None:
    if row.kind == "temp":
        raise temp_managed(row.name, action)


def refuse_module_scope(row: ScopeRow, who: Requester, action: str) -> None:
    """SCOPE_OWNED for renaming, moving or trashing a module's whole scope: its module keeps
    it at its name, a runtime and the store included. A whole lake is the user's to rename,
    move or trash."""
    if row.owner is not None and not row.is_lake:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "SCOPE_OWNED",
            f"scope {row.name!r} belongs to the {row.owner} module, which keeps it where it is",
            sealed_hint(row)
            if row.is_sealed
            else f"{action.capitalize()} what is inside it with {who.ways_to_change(row.owner)}.",
        )


def refuse_whole(row: ScopeRow, who: Requester, action: str) -> None:
    """SCOPE_OWNED for `action` (`trash`, or `restore`) of scope `row` whole: a runtime or
    the store by anyone but the runtimes module (`toft runtimes remove`), and a module's own
    scope by anyone (`refuse_module_scope`)."""
    if not row.is_sealed:
        refuse_module_scope(row, who, action)
    elif who.caller != RUNTIMES:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "SCOPE_OWNED",
            f"{row.name} is {_SEALED[row.kind].what}: only the {RUNTIMES} module may {action} it",
            sealed_hint(row),
        )


# -- folders ---------------------------------------------------------------------------------


def checked_folder(tenant: TenantContext, name: str) -> Path:
    """The folder of scope `name` in the tenant's `files/`, checked: it, and each folder on
    the way, must lie there by that name, so a link or junction at a group or at the scope's
    folder that leads elsewhere (out of TOFT_HOME, into another tenant, or to another scope)
    is PATH_OUTSIDE_SCOPE. Missing folders are fine: they are where the scope will be."""
    files = tenant.files_root
    folder = named_folder(files, name)
    where = locate(toft_home(), tenant.name, folder)
    insensitive = os.path.isdir(files) and case_insensitive(files)
    same = where.rest.casefold() == name.casefold() if insensitive else where.rest == name
    if where.area != "files" or not same:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "PATH_OUTSIDE_SCOPE",
            f"scope {name!r}'s folder leads out of the tenant's files folder through a link",
            "Remove the link (or junction) on the way to the scope's folder in the tenant's "
            "files folder, then retry.",
        )
    return folder


def refuse_a_file_in_the_way(files: Path, folder: Path) -> None:
    """FILE_IN_THE_WAY where `make_folders` would meet a file."""
    for path in (folder, *folder.parents):
        if path == files:
            return
        if os.path.lexists(path) and not path.is_dir():
            raise folder_error(FileExistsError(path), folder)


def make_folders(files: Path, folder: Path) -> list[Path]:
    """Make `folder` and the folders on the way from `files` (mode 0700); returns what it
    made, outermost first. One that can't be made leaves none of them behind."""
    rel = folder.relative_to(files)
    chain = [files.joinpath(*rel.parts[: i + 1]) for i in range(len(rel.parts))]
    made: list[Path] = []
    try:
        for path in chain:
            if path.is_dir():
                continue
            make_private_folder(path)
            made.append(path)
    except OSError as exc:
        undo_folders(made)
        raise folder_error(exc, folder) from exc
    except BaseException:
        undo_folders(made)
        raise
    return made


def folder_error(exc: OSError, folder: Path) -> HandlerError | OSError:
    """What a folder that can't be made means: a path too long, or a file in the way."""
    if path_too_long(exc, folder):
        return HandlerError(
            ErrorCategory.RESOURCE, "PATH_TOO_LONG", "the scope's folder path is too long",
            LONG_PATHS_HINT,
        )  # fmt: skip
    if isinstance(exc, FileExistsError | NotADirectoryError):
        return HandlerError(
            ErrorCategory.CONFLICT,
            "FILE_IN_THE_WAY",
            "a file sits where the scope's folder, or a group above it, would be",
            "Move or rename that file in the tenant's files folder, or pick another name.",
        )
    return exc


def undo_folders(made: list[Path]) -> None:
    """Remove folders this call made, innermost first; one that gained content stays."""
    for path in reversed(made):
        try:
            when_let_go(lambda path=path: os.rmdir(path))
        except OSError:
            break


def tree_size(path: Path, unread: Callable[[OSError], None] | None = None) -> int:
    """The bytes of `path`, or of every file under it: a link (or a Windows junction) counts
    as itself, never as what it leads to. A file that goes meanwhile counts as nothing. A
    folder that can't be read raises, or is given to `unread` and counts as nothing. Files past
    Windows' 260 letters count too, whatever its setting."""
    path = long_form(path)
    try:
        found = path.lstat()
    except FileNotFoundError:
        return 0
    if not stat.S_ISDIR(found.st_mode) or path.is_junction():
        return found.st_size
    total, todo = 0, [path]
    while todo:
        try:
            with contextlib.suppress(FileNotFoundError), os.scandir(todo.pop()) as entries:
                for entry in entries:
                    with contextlib.suppress(FileNotFoundError):
                        if entry.is_dir(follow_symlinks=False) and not entry.is_junction():
                            todo.append(Path(entry.path))
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
        except OSError as exc:
            if unread is None:
                raise
            unread(exc)
    return total


def folder_missing(scope: str) -> HandlerError:
    """SCOPE_FOLDER_MISSING: a scope whose row is there and whose folder is not."""
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "SCOPE_FOLDER_MISSING",
        f"the folder of scope {scope!r} is missing",
        f"Put it back where it was (toft storage show {scope} says where), or make an "
        f"empty one there; if the scope is gone for good, trash it: toft storage trash "
        f"{scope}",
    )


def unreadable(scope: str, why: OSError | None = None) -> HandlerError:
    """FOLDER_UNREADABLE: the system does not let toft list a folder. Its own words, which may
    name a path anywhere, are left out; for a folder that is closed (`why`) the hint is what opens
    it."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "FOLDER_UNREADABLE",
        f"the system does not let toft list a folder of scope {scope!r}",
        (None if why is None else how_to_open(why))
        or f"Give yourself the right to read it (toft storage show {scope} says where the scope "
        "is), then try again.",
    )


def how_to_open(why: OSError) -> str | None:
    """The hint of `folder_closed` for what the system refused with `why`, if that is it."""
    refused = isinstance(why, PermissionError) and isinstance(why.filename, str)
    closed = folder_closed(why.filename) if refused else None
    return None if closed is None else closed.hint


def file_not_found(folder: os.PathLike[str], name: str, scope: str) -> HandlerError:
    """FILE_NOT_FOUND for `name` in `folder`, a folder of scope `scope`, with the closest
    name there."""
    near: list[str] = []
    with contextlib.suppress(OSError):
        near = difflib.get_close_matches(name, os.listdir(folder), n=1)
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "FILE_NOT_FOUND",
        f"no such file or folder in scope {scope!r}",
        (f"Did you mean `{near[0]}`? " if near else "")
        + f"See what it holds in its folder: toft storage show {scope}",
    )


CLOSE_HINT = "Close the program using it (Excel, an editor, a notebook, a DuckDB or Delta handle)"


def busy_error(exc: BaseException, what: str) -> HandlerError | None:
    """RESOURCE_BUSY when Windows refuses to change `what` because another program holds a
    file in it open (a sharing violation, or access denied while moving a folder holding one
    or making a folder in one)."""
    codes = (WIN_ACCESS_DENIED, *WIN_HELD_OPEN)
    coded = isinstance(exc, PermissionError) and getattr(exc, "winerror", None) in codes
    if coded or held_open(exc):
        return HandlerError(
            ErrorCategory.RESOURCE,
            "RESOURCE_BUSY",
            f"{what} is open in another program",
            f"{CLOSE_HINT}, then retry: nothing was changed.",
        )
    return None


def move_error(exc: OSError, what: str) -> HandlerError | OSError:
    """What a refused move of `what` means: two disks, a file held open, or the error."""
    if exc.errno == errno.EXDEV:
        return HandlerError(
            ErrorCategory.RESOURCE,
            "MOVE_ACROSS_DEVICES",
            f"{what} is on another disk than where it would go",
            "The tenant's files/ and temp/ must be on one disk: move the folder (or mount) "
            "back onto it.",
        )
    return busy_error(exc, what) or exc


def scoped(
    tenant: TenantContext,
    row: ScopeRow,
    relative: str = "",
    *,
    writable: bool,
    runtime_writer: Requester | None = None,
) -> ScopedPath:
    """A `ScopedPath` to `relative` in `row`'s scope: the one place storage makes one. A path
    to write in the runtimes folder (a runtime, the store) is RUNTIME_MANAGED unless
    `runtime_writer`, which no param sets and only storage's own runtime operations pass, is
    the runtimes module. So a write route that forgets its refusal still writes nothing
    there."""
    if writable:
        refuse_runtimes_folder(row.name, runtime_writer, "writing inside it", row)
    folder = checked_folder(tenant, row.name)
    return ScopedPath(scope=row.name, folder=folder, relative=relative, writable=writable)


# -- lakes -----------------------------------------------------------------------------------


def default_alias(name: str) -> str:
    """The last segment, dots made underscores: `work/2026.q3` -> `2026_q3`."""
    return name.rsplit("/", 1)[-1].replace(".", "_")


def validate_alias(cat: StorageCatalog, alias: str, scope: str) -> str:
    """`alias` when no other lake uses it and it is a valid DuckDB schema name for a lake;
    INVALID_ALIAS (never repeating it) or ALIAS_TAKEN (with free ones) otherwise."""
    if not isinstance(alias, str) or not ALIAS.fullmatch(alias) or alias in RESERVED_ALIASES:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_ALIAS",
            "the lake alias is not allowed",
            f"Aliases match {ALIAS.pattern} (no dots) and are not DuckDB's own names "
            f"({', '.join(sorted(RESERVED_ALIASES))}); pass --alias NAME.",
        )
    other = cat.alias_user(alias)
    if other is not None and other != scope:
        free = free_names(alias, lambda a: cat.alias_user(a) is not None)
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "ALIAS_TAKEN",
            f"lake {other!r} already uses the alias {alias!r}",
            f"Pass --alias with a free one: {', '.join(free)}.",
        )
    return alias


def toml_str(value: str) -> str:
    """A TOML basic string. JSON escaping is TOML's, but for DEL, which TOML escapes too."""
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def lake_toml(row: ScopeRow) -> str:
    """What `lake.toml` says of a lake, so its folder makes sense without toft."""
    lines = ["# Written by toft: this folder is a lake. Change it with toft storage mark."]
    for key in ("alias", "classification", "purpose"):
        value = getattr(row, key)
        if value:
            lines.append(f"{key} = {toml_str(value)}")
    return "\n".join(lines) + "\n"


def write_lake_toml(tenant: TenantContext, row: ScopeRow) -> None:
    """Write `lake.toml` into the lake's folder whole (staged, then moved into place). It is toft's
    own file, so a read-only mark on it, which Windows heeds, keeps nothing in it."""
    from toft.storage.writing import is_kept_by_its_mark  # it imports this module

    toml = scoped(tenant, row, LAKE_TOML, writable=True)
    if not is_kept_by_its_mark(toml):
        toml.write_text(lake_toml(row))
        return
    staged = toml.parent / f".{new_id()}.tmp"  # as every staged file is called
    try:
        staged.write_text(lake_toml(row))
        toml.replace_from(staged.os_path_to_write(), read_only_too=True)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


@unbroken
def _write_as_committed(tenant: TenantContext, name: str) -> None:
    """Write `lake.toml` as the row says that is there to stay: read on a connection of its own,
    as the one at hand may still have a change open that is undone after this."""
    with read_catalog(tenant) as cat:
        write_lake_toml(tenant, find_scope(cat, name))


# -- operations ------------------------------------------------------------------------------


def planned(
    cat: StorageCatalog,
    tenant: TenantContext,
    name: str,
    kind: Kind,
    *,
    alias: str | None,
    classification: Classification | None,
    purpose: str | None,
    who: Requester,
    id_: str | None = None,
) -> tuple[ScopeRow, Path]:
    """The row of a new scope `name` of `kind` (under `id_`, or a new id), and its folder, once
    everything about them that `create` refuses is refused. It makes neither."""
    validate_scope_name(name)
    refuse_reserved_kind(kind, name, who)
    if alias is not None and kind != "lake":
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"`alias` is only for a lake, not a {kind}",
            "Add --kind lake, or drop --alias.",
        )
    validate_text(purpose, "purpose")
    files = tenant.files_root
    refuse_placement(cat, files, name, who, kind=kind)
    if cat.scope(name) is not None:
        free = free_places(cat, files, name, who, kind=kind)
        raise exists_error(
            name,
            f"See it: toft storage show {name}"
            + (f", or pick a free name: {', '.join(free)}." if free else "."),
        )
    folder = folder_to_change(tenant, name, who, "making a scope")
    refuse_a_file_in_the_way(files, folder)
    if kind == "lake":
        alias = validate_alias(cat, alias or default_alias(name), name)
        if holds_anything(folder):
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "LAKE_FOLDER_NOT_EMPTY",
                f"{name}'s folder already holds files; a lake holds only its tables",
                "Create the lake under another name and write its tables with toft dataset write.",
            )
    moment = now()
    row = ScopeRow(
        id=id_ or new_id(), name=name, kind=kind, status="open", alias=alias,
        classification=classification, purpose=purpose,
        owner=_OWNERS.get(kind), created_at=moment, updated_at=moment,
    )  # fmt: skip
    return row, folder


def create(
    cat: StorageCatalog,
    tenant: TenantContext,
    name: str,
    kind: Kind,
    *,
    alias: str | None,
    classification: Classification | None,
    purpose: str | None,
    who: Requester,
    setup: Setup | None = None,
    made: Made | None = None,
    id_: str | None = None,
) -> dict[str, Any]:
    """Make scope `name` of `kind`: its row, then its folder (and lake.toml), or neither.
    `setup` fills the new folder (a project's template) while the row is not committed yet;
    it gives what it adds to the report and how to undo it, which runs if the commit fails.
    `made` gets what it made, for a caller that may undo it (`undo_create`)."""
    new: list[Path] = []
    filled: Filled | None = None
    try:
        with cat.transaction():
            row, folder = planned(
                cat, tenant, name, kind, alias=alias, classification=classification,
                purpose=purpose, who=who, id_=id_,
            )  # fmt: skip
            cat.add(row)
            adopted = folder.is_dir()
            new = make_folders(tenant.files_root, folder)
            if kind == "lake":
                write_lake_toml(tenant, row)
            if setup is not None:
                filled = setup(row)
    except BaseException:  # the row was rolled back: what was made for it goes too
        if filled is not None:
            filled.undo()
        undo_folders(new)
        raise
    if made is not None:
        made.folders.extend(new)
        made.filled = filled
    added = filled.report if filled is not None else {}
    report = {**describe(tenant, row), **added}
    if adopted:
        note = "the folder already existed; what it holds now belongs to this scope"
        report["note"] = f"{note}; {added['note']}" if "note" in added else note
    return report


def undo_create(cat: StorageCatalog, tenant: TenantContext, row: ScopeRow, made: Made) -> None:
    """Undo `create` of scope `row`: its row first (what makes it a scope), then what its
    setup filled the folder with, its lake.toml and the folders it made. A folder that gained
    content meanwhile stays."""
    cat.removed(row.name)
    if made.filled is not None:
        made.filled.undo()
    if row.kind == "lake":
        with contextlib.suppress(FileNotFoundError):
            when_let_go(lambda: os.remove(named_folder(tenant.files_root, row.name) / LAKE_TOML))
    undo_folders(made.folders)


def holds_anything(folder: Path) -> bool:
    """Whether a file or folder is in `folder`, which may not be there."""
    if not folder.is_dir():
        return False
    with os.scandir(folder) as entries:
        return any(True for _ in entries)


def describe(tenant: TenantContext, row: ScopeRow) -> dict[str, Any]:
    """A scope's row, and its scoped path (`name:`) and folder."""
    folder = named_folder(tenant.files_root, row.name)
    return {**row.report(), "scoped_path": f"{row.name}:", "path": str(folder)}


def sized(tenant: TenantContext, row: ScopeRow) -> tuple[dict[str, int], tuple[Issue, ...]]:
    """The bytes of scope `row`, and how many of its folders could not be read (`unread`), with
    the warnings that say it. It reads the whole folder, so no catalog is open meanwhile."""
    folder = checked_folder(tenant, row.name)
    if not folder.exists():
        return {"bytes": 0, "unread": 0}, (Issue.from_error(folder_missing(row.name)),)
    unread: list[OSError] = []
    size = tree_size(folder, unread.append)
    if not unread:
        return {"bytes": size, "unread": 0}, ()
    said = Issue(
        "SIZE_INCOMPLETE",
        f"{len(unread)} folder(s) of scope {row.name!r} could not be read, so its size is what "
        "the rest takes",
        unreadable(row.name, unread[0]).hint,
    )
    return {"bytes": size, "unread": len(unread)}, (said,)


def list_scopes(
    cat: StorageCatalog | None, kind: str | None, status: str | None, under: str | None
) -> list[dict[str, Any]]:
    """The scopes of `kind` and `status` under the group `under` (a scope, or the start of
    some scopes' names), with what each list shows; a temp scope with the problem that kept it,
    if one did."""
    if under is not None:
        under = validate_scope_name(under.rstrip("/"))
    rows = [] if cat is None else cat.scopes(kind, status, under)
    keep = ("id", "name", "kind", "status", "classification", "alias", "owner", "purpose")
    listed = [
        {**{k: getattr(r, k) for k in keep}, "artifact_type": r.artifact_type,
         "updated_at": r.updated_at}
        for r in rows
    ]  # fmt: skip
    if kind == "temp" and cat is not None:
        kept = {row.name: row.discard_problem for row in cat.temps(kept=True)}
        return [{**row, "discard_problem": kept.get(row["name"])} for row in listed]
    return listed


def group_not_there(cat: StorageCatalog | None, under: str) -> tuple[Issue, ...]:
    """That no scope is in the group `under`, of any kind or status, with the closest group or
    scope; nothing when one is."""
    under = validate_scope_name(under.rstrip("/"))
    names = [] if cat is None else cat.names()
    parts = [name.split("/") for name in names]
    groups = {"/".join(of[:depth]) for of in parts for depth in range(1, len(of) + 1)}
    if under in groups:
        return ()
    hint = f"{did_you_mean(under, sorted(groups))} See every scope: toft storage list".lstrip()
    return (Issue("GROUP_NOT_FOUND", f"no scope is called {under!r} or is in that group", hint),)


def mark(
    cat: StorageCatalog,
    tenant: TenantContext,
    name: str,
    changes: Mapping[str, Any],
) -> tuple[dict[str, Any], tuple[Issue, ...]]:
    """Set a scope's status, classification or purpose, or a lake's alias (and rewrite its
    lake.toml). A module's scope is marked like any other: what it says of the scope is not
    what is inside it, which only its module changes. A lake whose folder is gone is marked
    too, with a warning: its folder isn't made again, as that would hide where it went."""
    validate_text(changes.get("purpose"), "purpose")
    warnings: tuple[Issue, ...] = ()
    wrote = False
    try:
        with cat.transaction():
            row = find_scope(cat, validate_scope_name(name))
            refuse_temp(row, "marking")
            refuse_sealed(row, "marking it")
            if "alias" in changes:
                if not row.is_lake:
                    raise HandlerError(
                        ErrorCategory.INVALID_INPUT,
                        "NOT_A_LAKE",
                        f"{name} is a {row.kind}; only a lake has an alias",
                        "Drop --alias.",
                    )
                validate_alias(cat, changes["alias"], name)
            cat.changed(name, changes)
            row = find_scope(cat, name)
            if row.is_lake and checked_folder(tenant, name).is_dir():
                wrote = True
                write_lake_toml(tenant, row)
            elif row.is_lake:
                warnings = (Issue.from_error(folder_missing(name)),)
    except BaseException:
        if wrote:  # a Ctrl-C came before the row was there to stay: the file says that one again
            with contextlib.suppress(HandlerError, OSError):  # else the doctor names it
                _write_as_committed(tenant, name)
        raise
    return describe(tenant, row), warnings


def relocate(
    cat: StorageCatalog,
    tenant: TenantContext,
    name: str,
    new: str,
    *,
    dry_run: bool,
    under: str | None,
    who: Requester,
) -> dict[str, Any]:
    """Rename or move scope `name` to `new`: its row and folder together, or neither. `under`
    is set for `move` (its hint), None for `rename`."""
    from toft.storage import moves  # it imports this module

    row, src, dst = _relocation(cat, tenant, name, new, under, who)
    report: dict[str, Any] = {"from": name, "to": new, "path": str(dst)}
    if row.is_lake:
        report["note"] = (
            f"the lake keeps its alias {row.alias!r}; change it with: toft storage mark {new} "
            "--alias NAME"
        )
    if dry_run:
        return {**report, "dry_run": True}
    made: list[Path] = []

    def go() -> None:
        try:
            when_let_go(lambda: os.rename(src, dst))
        except OSError as exc:
            raise move_error(exc, f"scope {name!r}") from exc

    try:
        with moves.moving(cat, tenant) as mover:
            row, src, dst = _relocation(cat, tenant, name, new, under, who)  # nobody moves it now
            files = tenant.files_root
            made = make_folders(files, dst.parent) if dst.parent != files else []
            mover.make(moves.Move(moves.What.RENAME, scope=row, to=new), go)
    except BaseException:
        undo_folders(made)
        raise
    return report


def _relocation(
    cat: StorageCatalog,
    tenant: TenantContext,
    name: str,
    new: str,
    under: str | None,
    who: Requester,
) -> tuple[ScopeRow, Path, Path]:
    """Scope `name`'s row, where its folder is, and where it goes as `new`. All that is refused
    about it is refused here: a folder that is gone too, as another in its place would hide where
    it went."""
    row = find_scope(cat, validate_scope_name(name))
    refuse_temp(row, "renaming or moving")
    validate_scope_name(new)
    refuse_module_scope(row, who, "rename or move")
    files = tenant.files_root
    if new == name or new.startswith(name + "/"):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"{name} can't move to where it is, or inside itself",
            "Pick another name, or a group outside the scope.",
        )
    refuse_placement(cat, files, new, who, kind=row.kind, moving=name)  # where it is: no count
    if taken(cat, files, new):  # a scope, or a folder or file at its place: not this scope's
        raise _relocate_exists(cat, files, name, new, who, row, under)
    src = folder_to_change(tenant, name, who, "moving a scope")
    dst = folder_to_change(tenant, new, who, "moving a scope")
    if not src.is_dir():
        raise folder_missing(name)
    return row, src, dst


def _relocate_exists(
    cat: StorageCatalog,
    files: Path,
    name: str,
    new: str,
    who: Requester,
    row: ScopeRow,
    under: str | None,
) -> HandlerError:
    """SCOPE_EXISTS for a rename or move of `name` to `new`, with free names and the commands
    that take one."""
    places = free_places(cat, files, new, who, kind=row.kind, moving=name)
    free = [f.rpartition("/")[2] for f in places]
    if not free:
        return exists_error(new, "Pick a name nothing uses yet.")
    hint = f"Free names: {', '.join(free)}. Run: toft storage rename {name} {free[0]}"
    if under is not None:
        renamed = f"{name.rpartition('/')[0]}/{free[0]}".lstrip("/")
        hint += f", then: toft storage move {renamed} --under {under}"
    return exists_error(new, hint + ".")


def module_scope(cat: StorageCatalog, tenant: TenantContext, who: Requester, name: str) -> ScopeRow:
    """The calling module's own scope `name` (`who.caller`), made on its first use: a folder
    scope it owns."""
    module, files = who.caller, tenant.files_root
    with cat.transaction():
        row = cat.scope(name)
        if row is not None and row.owner != module:
            user = Requester(caller=None, reserved=who.reserved, operations=who.operations)
            free = free_places(cat, files, name, user, kind=row.kind, moving=name)
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "SCOPE_EXISTS",
                f"a {row.kind} scope already uses the name {name!r}, which the {module} "
                "module keeps its own files under",
                f"Rename it: toft storage rename {name} {free[0]}"
                if free
                else f"Rename it: toft storage rename {name} NAME",
            )
        if row is None:
            refuse_placement(cat, files, name, who)
            moment = now()
            row = ScopeRow(
                id=new_id(), name=name, kind="folder", status="open", alias=None,
                classification=None, purpose=None, owner=module, created_at=moment,
                updated_at=moment,
            )  # fmt: skip
            cat.add(row)
        make_folders(files, folder_to_change(tenant, name, who, "making a scope"))
    return row
