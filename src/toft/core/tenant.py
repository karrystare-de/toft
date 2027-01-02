"""Tenants as the rest of toft sees them: `TOFT_HOME`, a tenant's context (the folders a module
finds its catalog and files in), the tenant list (`TenantCatalog`, at
`TOFT_HOME/tenants.sqlite`, which the tenants module writes) and which tenant a call runs in.
The tenant name rule is in `toft.core.names`; the refusal of a path in another tenant's
folder is `toft.core.paths.refuse_other_tenant`."""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from itertools import count
from pathlib import Path
from typing import Self

from toft.core import ages
from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.level_swap import is_restoring, settle
from toft.core.names import is_tenant_name, validate_segment, validate_tenant_name
from toft.core.paths import (
    CATALOGS,
    FILES,
    TEMP,
    TENANTS,
    Area,
    is_there,
    place_in,
    while_held,
    write_atomic,
)
from toft.core.personal import MISSING, PERSONAL
from toft.core.scoped_paths import ReadOnlyPath

HOME_VARIABLE = "TOFT_HOME"
TENANT_VARIABLE = "TOFT_TENANT"
ENVIRONMENT_VARIABLE = "TOFT_ENVIRONMENT"
LIST_FILE = "tenants.sqlite"


def toft_home() -> Path:
    """Where toft keeps everything: `TOFT_HOME`, or `.toft` in the user's folder."""
    return Path(os.environ.get(HOME_VARIABLE) or Path.home() / ".toft")


def locked_tenant() -> str | None:
    """The tenant `TOFT_TENANT` locks this process to, if it is set."""
    return os.environ.get(TENANT_VARIABLE) or None


def default_environment() -> str | None:
    """The environment a session takes when none is named: `TOFT_ENVIRONMENT`, if it is set
    (`notebook.start` sets it for JupyterLab's kernels). Unlike the tenant, it locks
    nothing: the session changes it at any time."""
    return os.environ.get(ENVIRONMENT_VARIABLE) or None


@dataclass(frozen=True)
class TenantContext:
    """One tenant as a call sees it: its name, its folder under `TOFT_HOME/tenants/`, the
    session's environment and whether it is archived (the Dispatcher then refuses S1 and S2
    operations). `read_only` marks personal as a tenant session reads it: the Dispatcher
    refuses its S1 and S2 operations with PERSONAL_READ_ONLY. `temp_home` is the tenant whose
    temp holds the temp scopes of the calls made here, when that is not this one: the
    session's own tenant, for personal read from it (toft's own scratch for a call is no
    write to personal). It is the `toft.dispatch.Tenant` the Dispatcher runs for."""

    name: str
    root: Path
    environment: str | None
    archived: bool
    read_only: bool = False
    temp_home: TenantContext | None = None

    def __post_init__(self) -> None:
        validate_tenant_name(self.name)
        if self.environment is not None:
            validate_tenant_name(self.environment, "environment name")
        # read-only travels with the paths: a catalog opened at any of them is read-only
        root = ReadOnlyPath(self.root) if self.read_only else Path(self.root)
        object.__setattr__(self, "root", root)

    @classmethod
    def at(
        cls,
        home: Path,
        name: str,
        environment: str | None = None,
        archived: bool = False,
        read_only: bool = False,
        temp_home: TenantContext | None = None,
    ) -> Self:
        """Tenant `name`'s context, its folder at `home/tenants/<name>`."""
        return cls(name, home / TENANTS / name, environment, archived, read_only, temp_home)

    @property
    def session_tenant(self) -> TenantContext:
        """The session's own tenant: this one, or the one personal is read from. A call's temp
        scope, its job and its run are kept there."""
        return self.temp_home or self

    def catalog_path(self, module: str) -> Path:
        """Where `module` keeps its catalog: `catalogs/<module>.sqlite`. The module name
        follows the segment rule, so the path stays in the tenant's catalogs folder. A restore
        that a kill cut short is finished or undone first (`level_swap.settle`). LEVEL_MISSING
        when the folder is gone (`refuse_missing`): a read would find no catalog there, and take
        the level for an empty one, and a write would make one."""
        name = validate_segment(module, "module name")
        settle(self.root)
        self.refuse_missing()
        return self.root / CATALOGS / f"{name}.sqlite"

    @property
    def missing(self) -> bool:
        """Whether the level's folder is gone, or its `catalogs` folder, which `tenant.create`
        makes with it: what the level holds is somewhere else then. It only looks: a restore,
        which has both elsewhere for a moment, is neither waited for nor finished."""
        # asked again last: a restore may have ended between the two
        return not (self._has_catalogs() or is_restoring(self.root) or self._has_catalogs())

    def refuse_missing(self) -> None:
        """LEVEL_MISSING when the level is `missing`. The Dispatcher asks before each call. A
        restore that moves the folders just now is waited for, as `catalog_path` does."""
        if self._has_catalogs():
            return
        settle(self.root)
        if not self._has_catalogs():
            raise level_missing(self)

    def _has_catalogs(self) -> bool:
        try:
            return (self.root / CATALOGS).is_dir()
        except OSError:  # it is there: who opens it says what is wrong with it
            return True

    @property
    def files_root(self) -> Path:
        """Storage's root: the tenant's scopes live here, once no restore has them half
        moved (`level_swap.settle`)."""
        settle(self.root)
        return self.root / FILES

    def place_of(self, path: str, scope: str) -> str | None:
        """Where `path` lies in the folder of `scope`, e.g. `q3/orders.ipynb`; None when it is
        anywhere else (`place_in`): what a program said of a file it opened, by a path that is not
        looked up."""
        return place_in(path, self.root / FILES / scope)

    @property
    def temp(self) -> Path:
        """The tenant's scratch: temp scopes, session locks."""
        return self.root / TEMP

    @property
    def folders(self) -> dict[Area, Path]:
        """The tenant's folder and the three it holds, by the area each one is, in the order
        `tenant.create` makes them."""
        return {
            "own": self.root,
            CATALOGS: self.root / CATALOGS,
            FILES: self.files_root,
            TEMP: self.temp,
        }

    @classmethod
    def for_runtime(cls, name: str, environment: str | None, temp: Path) -> TenantContext:
        """The tenant as a job in a runtime sees it: its name, its environment and the call's
        temp folder. Its catalogs and files stay in main: reaching them is NOT_GRANTED."""
        return RuntimeTenantContext(name, temp, environment, False)


@dataclass(frozen=True)
class RuntimeTenantContext(TenantContext):
    """A runtime's tenant: `root` and `temp` are the call's temp folder, which is all a job
    holds of the tenant. `archived` is False: main refused an archived tenant's writes before
    it sent the call."""

    def catalog_path(self, module: str) -> Path:
        raise _not_in_a_runtime(
            f"a job cannot open the {module} catalog: catalogs stay in main",
            "Ask main for what the call reads, and let main make what it writes, through the "
            "module's operations; the dispatch README says how a plugin declares them.",
        )

    @property
    def files_root(self) -> Path:
        raise _not_in_a_runtime(
            "a job cannot reach the tenant's files: they stay in main",
            "Ask main for a path through storage's operations, and let main write the file "
            "after the call; the dispatch README says how a plugin declares them.",
        )

    @property
    def temp(self) -> Path:
        return self.root

    @property
    def missing(self) -> bool:
        return False  # the call's temp folder is no level

    def refuse_missing(self) -> None:
        """Main asked before it sent the call."""


def level_missing(level: TenantContext) -> HandlerError:
    """LEVEL_MISSING, with where the folder goes. It names no command but those of a restore: any
    other is refused until the folder is back."""
    whole = not (level.root / FILES).is_dir()  # else only its catalogs were taken away
    what = "folder" if whole else "`catalogs` folder"
    place = level.root if whole else level.root / CATALOGS
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        MISSING,
        f"the {what} of {level.name} is not in TOFT_HOME",
        f"Put it back where it was, or connect its disk: {place}. If it is lost, restore a backup: "
        f"toft --tenant {level.name} backup list shows them.",
    )


def _not_in_a_runtime(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.PERMISSION, "NOT_GRANTED", message, hint)


class TenantStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class TenantColour(StrEnum):
    """The colours that tell tenants apart, in the order toft gives them: a new tenant gets the
    first that no other one has. What each looks like is the console's `colours.css`."""

    BLUE = "blue"
    BROWN = "brown"
    TEAL = "teal"
    PINK = "pink"
    OLIVE = "olive"
    WINE = "wine"
    NAVY = "navy"
    SLATE = "slate"


PERSONAL_NUMBER = 1  # and 0 is the global view's: both for good


@dataclass(frozen=True)
class TenantRecord:
    """One row of the tenant list. Times are ISO 8601 in UTC, to the second; `archived_at` is finer,
    and tells an archive from every other one (`ages.own_stamp`), as an unarchive clears it.
    `number` is the tenant's for good: Alt and the number opens it in the console. `colour` is a
    `TenantColour`, or the name of one that only a later toft has; None for personal, which has one
    of its own that no tenant can have."""

    name: str
    display_name: str | None
    number: int
    colour: str | None
    status: TenantStatus
    created_at: str
    archived_at: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", TenantStatus(self.status))

    @property
    def archived(self) -> bool:
        return self.status is TenantStatus.ARCHIVED


@dataclass(frozen=True)
class SettingRecord:
    """One setting of a tenant. `value` is JSON, and so is `replaced`: what the last change took
    the place of, kept for a while so that it can be undone (else None). `edit` counts the
    changes, and `run_id` is the run that made the last one."""

    tenant: str
    name: str
    value: str
    edit: int
    changed_at: str
    run_id: str
    replaced: str | None

    @property
    def undoable(self) -> bool:
        """Whether what the last change replaced can still be put back. Once its time is over it
        is in no answer, also while it waits to be erased (`TenantCatalog.changing`)."""
        after, until = _undo_time()
        return self.replaced is not None and after < self.changed_at <= until


REPLACED_KEPT = timedelta(hours=1)  # how long a setting keeps what its last change replaced


def _undo_time() -> tuple[str, str]:
    """A change made after the first moment, and not after the second, can be undone. One made
    after now was made before the clock was set back: over as well, or it would be kept longer."""
    now = ages.now()
    return _iso(now - REPLACED_KEPT), _iso(now)


def _colour_at(place: str) -> str:
    """The SQL of the colour that the tenant in that place got as the list was given colours. It
    names them itself: a migration stays as it is, whatever comes to `TenantColour`."""
    return f"""CASE {place} % 8
            WHEN 1 THEN 'blue' WHEN 2 THEN 'brown' WHEN 3 THEN 'teal' WHEN 4 THEN 'pink'
            WHEN 5 THEN 'olive' WHEN 6 THEN 'wine' WHEN 7 THEN 'navy' ELSE 'slate' END"""


class TenantCatalog(Catalog):
    """The tenant list with each tenant's settings, and every statement on them: one file for
    the whole home, `TOFT_HOME/tenants.sqlite`. It sets no `Catalog.NAME`, so `for_tenant`
    refuses it: no tenant holds a copy. Every change of it is made in `changing`, and what a
    setting held before is overwritten on disk (`SECURE_DELETE`): a promote word taken off the
    list is gone once no undo can put it back."""

    SECURE_DELETE = True
    MIGRATIONS = (
        """CREATE TABLE tenants (
            name TEXT PRIMARY KEY,
            display_name TEXT,
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
            created_at TEXT NOT NULL,
            archived_at TEXT
        )""",
        """CREATE TABLE settings (
            tenant TEXT NOT NULL REFERENCES tenants (name),
            name TEXT NOT NULL,
            value TEXT NOT NULL,
            edit INTEGER NOT NULL CHECK (edit > 0),
            changed_at TEXT NOT NULL,
            run_id TEXT NOT NULL,
            replaced TEXT,
            PRIMARY KEY (tenant, name)
        )""",
        # A tenant that is there gets the number of the place it stood in: personal 1, then the
        # others by name, the archived ones too. So does one that an older toft makes yet: it had
        # the list open as this ran, and writes a row with neither.
        f"""ALTER TABLE tenants ADD COLUMN number INTEGER CHECK (number > 0);
        ALTER TABLE tenants ADD COLUMN colour TEXT;
        UPDATE tenants SET number = 1 WHERE name = 'personal';
        UPDATE tenants SET number = placed.at + 1, colour = {_colour_at("placed.at")}
        FROM (
            SELECT name, row_number() OVER (ORDER BY name) AS at
            FROM tenants WHERE name != 'personal'
        ) AS placed
        WHERE placed.name = tenants.name;
        CREATE UNIQUE INDEX tenants_number ON tenants (number);
        CREATE TRIGGER tenants_marked AFTER INSERT ON tenants WHEN new.number IS NULL BEGIN
            UPDATE tenants SET number = 1 WHERE name = new.name AND name = 'personal';
            UPDATE tenants SET number = last.number + 1, colour = {_colour_at("last.number")}
            FROM (SELECT coalesce(max(number), 1) AS number FROM tenants) AS last
            WHERE name = new.name AND name != 'personal';
        END""",
    )
    COLUMNS = "name, display_name, number, colour, status, created_at, archived_at"

    @classmethod
    def at(cls, home: Path) -> Self:
        """`home`'s tenant list, made when it is first opened."""
        return cls(home / LIST_FILE)

    @classmethod
    def existing(cls, home: Path) -> Self | None:
        """`home`'s tenant list, or None when there is none yet: reading makes nothing."""
        path = home / LIST_FILE
        return cls(path) if is_there(path) else None

    @contextmanager
    def changing(self) -> Iterator[None]:
        """Change the list in the block, as one transaction. It also erases what the settings'
        changes replaced, once their undo is over (`REPLACED_KEPT`): with the next change of the
        list, as a read changes nothing and waits for no writer."""
        with self.transaction():
            yield
            self.execute(
                "UPDATE settings SET replaced = NULL "
                "WHERE replaced IS NOT NULL AND NOT (changed_at > ? AND changed_at <= ?)",
                _undo_time(),
            )
        self.empty_log()

    def records(self) -> list[TenantRecord]:
        """Every tenant by its number, so personal first."""
        return self.query(f"SELECT {self.COLUMNS} FROM tenants ORDER BY number", row=TenantRecord)

    def record(self, name: str) -> TenantRecord | None:
        return self.one(
            f"SELECT {self.COLUMNS} FROM tenants WHERE name = ?", (name,), row=TenantRecord
        )

    def add(self, name: str, display_name: str | None) -> None:
        """Write a new tenant's row: active, created now, with the number and the colour that are
        next. Both are picked by what is there, so it belongs in `changing`: of two that are made
        at once, one waits for the other."""
        number, colour = PERSONAL_NUMBER, None
        if name != PERSONAL:
            number, colour = next_marks(self.records())
        status, given = TenantStatus.ACTIVE.value, colour and colour.value
        self.execute(
            "INSERT INTO tenants (name, display_name, number, colour, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name, display_name, number, given, status, _now()),
        )

    def set_number(self, name: str, number: int) -> None:
        self.execute("UPDATE tenants SET number = ? WHERE name = ?", (number, name))

    def set_colour(self, name: str, colour: str) -> None:
        self.execute("UPDATE tenants SET colour = ? WHERE name = ?", (str(colour), name))

    def set_archived(self, name: str, archived: bool) -> None:
        """Archive tenant `name` now, or make it active again."""
        status = TenantStatus.ARCHIVED if archived else TenantStatus.ACTIVE
        self.execute(
            "UPDATE tenants SET status = ?, archived_at = ? WHERE name = ?",
            (status.value, ages.own_stamp(ages.now()) if archived else None, name),
        )

    # -- settings -----------------------------------------------------------------------------

    def setting(self, tenant: str, name: str) -> SettingRecord | None:
        return self.one(
            "SELECT * FROM settings WHERE tenant = ? AND name = ?",
            (tenant, name),
            row=SettingRecord,
        )

    def settings(self, tenant: str) -> list[SettingRecord]:
        """Every setting `tenant` has, by name."""
        return self.query(
            "SELECT * FROM settings WHERE tenant = ? ORDER BY name", (tenant,), row=SettingRecord
        )

    def setting_changed_by(self, tenant: str, run_id: str) -> SettingRecord | None:
        """The setting of `tenant` whose last change run `run_id` made."""
        return self.one(
            "SELECT * FROM settings WHERE tenant = ? AND run_id = ?",
            (tenant, run_id),
            row=SettingRecord,
        )

    def has_settings(self, tenant: str) -> bool:
        return self.one("SELECT 1 FROM settings WHERE tenant = ?", (tenant,)) is not None

    def setting_sizes(self, name: str) -> dict[str, int]:
        """How many values setting `name` holds in each tenant that has it, never which: a list
        of tenants says how many promote words each has."""
        rows = self.query(
            "SELECT tenant, json_array_length(value) AS size FROM settings WHERE name = ?", (name,)
        )
        return {row["tenant"]: row["size"] for row in rows}

    def keep_setting(
        self, tenant: str, name: str, value: str, *, replaced: str, edit: int, run_id: str
    ) -> None:
        """Write a setting's record, changed now by run `run_id`."""
        self.execute(
            "INSERT INTO settings (tenant, name, value, edit, changed_at, run_id, replaced) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (tenant, name) DO UPDATE SET "
            "value = excluded.value, edit = excluded.edit, changed_at = excluded.changed_at, "
            "run_id = excluded.run_id, replaced = excluded.replaced",
            (tenant, name, value, edit, _now(), run_id, replaced),
        )


def next_marks(records: Sequence[TenantRecord]) -> tuple[int, TenantColour]:
    """What a new tenant gets beside those of `records`: the lowest number that is free, and the
    first colour that nobody has. Once each is somebody's, the one that the fewest active tenants
    have, as only those stand side by side."""
    taken = {PERSONAL_NUMBER, *(r.number for r in records)}
    active = Counter(r.colour for r in records if not r.archived)
    every = Counter(r.colour for r in records)
    colour = min(TenantColour, key=lambda one: (active[one], every[one]))
    return next(n for n in count(1) if n not in taken), colour


def _now() -> str:
    return _iso(ages.now())


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def read_tenants(home: Path) -> list[TenantRecord]:
    """Every tenant in `home`'s tenant list, personal first; none when there is no list yet.
    Reading never makes the list, nor `home`."""
    catalog = TenantCatalog.existing(home)
    if catalog is None:
        return []
    with catalog:
        return catalog.records()


def employers(records: Sequence[TenantRecord]) -> list[TenantRecord]:
    """The employer tenants: every tenant but personal."""
    return [r for r in records if r.name != PERSONAL]


def default_tenant(records: Sequence[TenantRecord]) -> str | None:
    """The tenant toft takes when none is named: `TOFT_TENANT`, else the only employer
    tenant that is not archived (personal is not counted); None when neither picks one."""
    named = locked_tenant()
    if named is not None:
        return named
    active = [r for r in employers(records) if not r.archived]
    return active[0].name if len(active) == 1 else None


WORKED_FILE = "worked.json"
WORKED_MAX = 20  # levels that are remembered
WORKED_S = 1.0  # that a file which is held open is waited for


def worked_in(home: Path, name: str) -> bool:
    """Remember that the owner works in level `name` now: they did something of it in the console,
    ran a command of it in a terminal, or captured something to it. `TOFT_HOME/worked.json` has the
    names, the last one first, for what starts without any level and has to begin in one (`toft
    capture --window`).
    It is a help and no record: when it can't be written, also after a moment, it is False and
    nothing is raised. What is done next in that level writes it."""
    before = last_worked(home)
    if before[:1] == (name,) or not is_tenant_name(name):
        return True
    names = [name, *(one for one in before if one != name)][:WORKED_MAX]
    data = json.dumps({"levels": names}).encode()
    try:
        _while_refused(lambda: write_atomic(home / WORKED_FILE, data))
    except OSError:
        return False
    return True


def _while_refused[T](do: Callable[[], T]) -> T:
    """`do()`, tried again for a moment: on Windows a file that another program has open is not
    replaced, and it says no more of that than of a file that nobody may write."""
    return while_held(do, passing=lambda _: os.name == "nt", for_s=WORKED_S)


def last_worked(home: Path) -> tuple[str, ...]:
    """The levels that were worked in, the last one first (`worked_in`). One may be archived by now,
    or gone. Empty when nothing says so."""
    try:
        said = json.loads(_while_refused((home / WORKED_FILE).read_bytes))
    except (OSError, ValueError, RecursionError):
        return ()
    names = said.get("levels") if isinstance(said, dict) else None
    if not isinstance(names, list):
        return ()
    return tuple(one for one in names if isinstance(one, str) and is_tenant_name(one))


def _named(name: str, otherwise: str) -> str:
    """`tenant 'acme'` for a name that follows the rule; else `otherwise`. What was typed may
    be anything, so a name that breaks the rule is not repeated."""
    return f"tenant {name!r}" if is_tenant_name(name) else otherwise


def locked_out(locked: str, fix: str) -> HandlerError:
    """TENANT_LOCKED: `TOFT_TENANT` holds this process to `locked` (repeated only when it
    follows the name rule), and `fix` says how to reach another tenant."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "TENANT_LOCKED",
        f"this process works only in {_named(locked, 'the tenant TOFT_TENANT names')}",
        fix,
    )


def tenant_not_found(name: str, names: Sequence[str]) -> HandlerError:
    """TENANT_NOT_FOUND, with the closest name and every tenant, or how to make the first."""
    if names:
        listing = f"Tenants: {', '.join(sorted(names))}."
        hint = f"{did_you_mean(name.lower(), names)} {listing}".lstrip()
    else:
        hint = "Run: toft tenant create NAME"
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "TENANT_NOT_FOUND",
        f"{_named(name, 'a tenant of that name')} does not exist",
        hint,
    )


_NAME_IT = f"toft --tenant NAME, toft.init(tenant=NAME) or {TENANT_VARIABLE}=NAME"


def tenant_required(employer_records: Sequence[TenantRecord] | None = None) -> HandlerError:
    """TENANT_REQUIRED: no tenant was named and no employer tenant is the only active one.
    The hint lists the employer tenants (the archived marked), says how to unarchive one when
    every one is archived, or how to make the first. Without the records (a caller that does
    not read the tenant list) it says how to choose one."""
    if employer_records is None:
        hint = f"Name the tenant: {_NAME_IT}. toft tenant list shows them."
    elif not employer_records:
        hint = "Run: toft tenant create NAME"
    elif all(r.archived for r in employer_records):
        names = ", ".join(sorted(r.name for r in employer_records))
        hint = (
            f"Every employer tenant is archived ({names}): run toft tenant unarchive NAME, "
            f"or name one to read it ({_NAME_IT})."
        )
    else:
        marked = (f"{r.name} (archived)" if r.archived else r.name for r in employer_records)
        hint = f"Name the tenant: {', '.join(sorted(marked))}, or {PERSONAL} ({_NAME_IT})."
    return HandlerError(ErrorCategory.INVALID_INPUT, "TENANT_REQUIRED", "no tenant chosen", hint)


def resolve_tenant(home: Path, requested: str | None = None) -> TenantContext:
    """The context of the tenant a call runs in: `requested`, then `TOFT_TENANT`, then the
    only employer tenant (personal is not counted). Refused: no such tenant
    (TENANT_NOT_FOUND), none chosen (TENANT_REQUIRED), and while `TOFT_TENANT` is set, any
    other tenant (TENANT_LOCKED). Resolving makes nothing."""
    locked = locked_tenant()
    if requested and locked and requested != locked:
        raise locked_out(
            locked,
            f"{TENANT_VARIABLE} is set: leave the tenant out, or start a new process without "
            f"{TENANT_VARIABLE} to work in another tenant.",
        )
    records = read_tenants(home)
    name = requested or default_tenant(records)
    if name is None:
        raise tenant_required(employers(records))
    record = next((r for r in records if r.name == name), None)
    if record is None:
        error = tenant_not_found(name, [r.name for r in records])
        if name == locked:
            error.hint += f" {TENANT_VARIABLE} names it: change it or unset it."
        raise error
    return TenantContext.at(home, name, archived=record.archived)
