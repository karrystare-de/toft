"""The storage catalog (`catalogs/storage.sqlite`): every scope, what is in the trash, and a
project's approved secrets, last task results and the packages last known to be outdated. Every
statement on its tables is a method here."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Self

from toft.core.catalog import Catalog, CatalogPaths
from toft.core.classification import Classification
from toft.core.paths import TRASH
from toft.core.tenant import TenantContext
from toft.storage.temp_folders import SCOPES

Kind = Literal["folder", "project", "lake", "runtime", "store", "temp"]
Status = Literal["open", "done", "archived"]
# a scope's kind -> the type of the artifact it is (registration.py); toft's own kinds
# (runtime, store, temp) are none
ARTIFACT_TYPES: dict[str, str] = {"folder": "scope", "project": "project", "lake": "lake"}
# made by the runtimes module only, and written by storage's own runtime operations only
SEALED_KINDS: tuple[Kind, ...] = ("runtime", "store")
SCOPE_COLUMNS = (
    "id, name, kind, status, alias, classification, purpose, owner, created_at, updated_at"
)


def now() -> str:
    """The time a row records, to the second, in UTC."""
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class ScopeRow:
    """A scope, as its row holds it. `owner` is the module that owns it (`dataset` for a
    lake), or None for the user's own."""

    id: str
    name: str
    kind: Kind
    status: Status
    alias: str | None
    classification: Classification | None
    purpose: str | None
    owner: str | None
    created_at: str
    updated_at: str

    @property
    def is_lake(self) -> bool:
        return self.kind == "lake"

    @property
    def is_sealed(self) -> bool:
        """A runtime or the package store: the runtimes module's, sealed to everyone else."""
        return self.kind in SEALED_KINDS

    @property
    def artifact_type(self) -> str | None:
        """The type of the artifact the scope is, or None for toft's own kinds."""
        return ARTIFACT_TYPES.get(self.kind)

    def report(self) -> dict[str, Any]:
        return asdict(self)


class TrashKind(StrEnum):
    """What went to the trash: a whole scope, or a folder, a file or a link in one."""

    SCOPE = "scope"
    FOLDER = "folder"
    FILE = "file"
    LINK = "link"


@dataclass(frozen=True)
class TrashRow:
    """Something in the trash: a whole scope (`relative_path` None, its row kept in
    `snapshot`) or a path in one."""

    id: str
    scope: str
    relative_path: str | None
    kind: TrashKind
    lake_table: int
    deleted_at: str
    bytes: int
    snapshot: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", TrashKind(self.kind))  # as its row holds it: text


@dataclass(frozen=True)
class TempRow:
    """A temp scope's row: what every scope's row holds that a temp scope uses, the module it
    was made for and the session that has it, when and why its discard failed (None while
    nothing failed), and the moves out of it (`temp_moves`; None unless a session took it
    over)."""

    id: str
    name: str
    purpose: str | None
    made_for: str | None
    session_id: str | None
    discard_failed: str | None
    discard_problem: str | None
    created_at: str
    moving: str | None = None


TEMP_COLUMNS = ", ".join(TempRow.__dataclass_fields__)


@dataclass(frozen=True)
class TaskResult:
    """How a project task toft ran last ended: its run, the operation that ran it
    (`storage.lint`, `storage.run`), its exit code, and when it finished."""

    task: str
    run_id: str
    operation: str
    exit_code: int
    finished_at: str

    @property
    def passed(self) -> bool:
        return self.exit_code == 0

    def report(self) -> dict[str, Any]:
        return {**asdict(self), "passed": self.passed}


@dataclass(frozen=True)
class OutdatedThen:
    """The packages of a project with a newer release (name, installed, newest), as its last
    `storage.outdated` found them, that run, and when it was."""

    run_id: str
    asked_at: str
    packages: list[dict[str, Any]]

    def report(self) -> dict[str, Any]:
        return asdict(self)


class StorageCatalog(Catalog):
    """Every statement on the scopes, trash and project tables."""

    NAME = "storage"
    MIGRATIONS = (
        """CREATE TABLE scopes (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL
                CHECK (kind IN ('folder', 'project', 'lake', 'runtime', 'store', 'temp')),
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'archived')),
            alias TEXT UNIQUE,
            classification TEXT
                CHECK (classification IN ('public', 'internal', 'confidential', 'restricted')),
            purpose TEXT,
            owner TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE trash (
            id TEXT PRIMARY KEY,
            scope TEXT NOT NULL,
            relative_path TEXT,
            kind TEXT NOT NULL,
            lake_table INTEGER NOT NULL DEFAULT 0,
            deleted_at TEXT NOT NULL,
            bytes INTEGER NOT NULL DEFAULT 0,
            snapshot TEXT
        )""",
        # a temp scope's row names the module it was made for and the session that made it,
        # and keeps when and why its discard failed, for the next sweep and the doctor
        """ALTER TABLE scopes ADD COLUMN made_for TEXT;
        ALTER TABLE scopes ADD COLUMN session_id TEXT;
        ALTER TABLE scopes ADD COLUMN discard_failed TEXT;
        ALTER TABLE scopes ADD COLUMN discard_problem TEXT""",
        # a project's approved secrets (a variable prefix -> a vault profile), and the last
        # result of each of its tasks toft ran that status shows (lint, test); by scope id,
        # so a rename keeps them
        """CREATE TABLE project_secrets (
            scope_id TEXT NOT NULL,
            name TEXT NOT NULL,
            profile TEXT NOT NULL,
            approved_at TEXT NOT NULL,
            PRIMARY KEY (scope_id, name)
        );
        CREATE TABLE project_results (
            scope_id TEXT NOT NULL,
            task TEXT NOT NULL,
            run_id TEXT NOT NULL,
            operation TEXT NOT NULL,
            exit_code INTEGER NOT NULL,
            finished_at TEXT NOT NULL,
            PRIMARY KEY (scope_id, task)
        )""",
        # a project's debug port, chosen once: its launch.json's "Attach" names it, so two
        # projects never share one in a tenant
        """CREATE TABLE project_ports (
            scope_id TEXT PRIMARY KEY,
            port INTEGER NOT NULL UNIQUE
        )""",
        # the moves out of a temp scope that a session took over, for the one after it
        "ALTER TABLE scopes ADD COLUMN moving TEXT",
        # what toft writes in a project that another module has it make, kept before it does: each
        # file with the SHA-256 of what it will hold, and each folder with none. Any other file in
        # it is the owner's (`toft.storage.begun`, `storage.since_made`).
        # And what the owner picked of personal's for a project's context package
        """CREATE TABLE project_made (
            scope_id TEXT NOT NULL,
            path TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            PRIMARY KEY (scope_id, path)
        );
        CREATE TABLE project_personal (
            scope_id TEXT NOT NULL,
            artifact_id TEXT NOT NULL,
            PRIMARY KEY (scope_id, artifact_id)
        )""",
        # the packages of a project that the index had newer when it was last asked (JSON), as
        # asking takes the network and a page only looks
        """CREATE TABLE project_outdated (
            scope_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            asked_at TEXT NOT NULL,
            packages_json TEXT NOT NULL
        )""",
    )

    @classmethod
    def for_tenant(cls, tenant: CatalogPaths) -> Self:
        """The tenant's storage catalog, once what a process that is gone left half done in it is
        finished (`moves.settle`): a trash, a restore or a scope's new name."""
        if isinstance(tenant, TenantContext):
            from toft.storage import moves  # it imports this module

            moves.settle(tenant)
        return super().for_tenant(tenant)

    def carry_over(self, today: Self | None) -> None:
        """The trash and the temp scopes lie in `temp/`, which a restore leaves alone: their
        rows stay today's."""
        if today is None:
            return
        with self.transaction():
            self.execute("DELETE FROM trash")
            self.execute("DELETE FROM scopes WHERE kind = 'temp'")
            self.take_rows(today, "trash")
            self.take_rows(today, "scopes", "kind = 'temp'")

    def forget_gone(self, temp: Path) -> None:
        """Of the trash and the temp scopes, those go whose folder is not in `temp`."""
        with self.transaction():
            for entry in self.trash_items():
                if not (temp / TRASH / entry.id).exists():
                    self.untrashed(entry.id)
            for scope in self.temps():
                if not (temp / SCOPES / scope.name).exists():
                    self.removed(scope.name)

    def scope(self, name: str) -> ScopeRow | None:
        return self.one(f"SELECT {SCOPE_COLUMNS} FROM scopes WHERE name = ?", (name,), row=ScopeRow)

    def scope_with_id(self, scope_id: str) -> ScopeRow | None:
        return self.one(
            f"SELECT {SCOPE_COLUMNS} FROM scopes WHERE id = ?", (scope_id,), row=ScopeRow
        )

    def scopes(
        self, kind: str | None = None, status: str | None = None, under: str | None = None
    ) -> list[ScopeRow]:
        """The scopes of `kind` and `status`, under the group `under` (its own name too), by
        name. Temp scopes only when `kind` asks for them: they are storage's, not the owner's."""
        where, args = ["1 = 1" if kind else "kind != 'temp'"], []
        for column, value in (("kind", kind), ("status", status)):
            if value is not None:
                where.append(f"{column} = ?")
                args.append(value)
        if under:
            where.append("(name = ? OR substr(name, 1, ?) = ?)")
            args += [under, len(under) + 1, under + "/"]
        sql = f"SELECT {SCOPE_COLUMNS} FROM scopes WHERE {' AND '.join(where)} ORDER BY name"
        return self.query(sql, args, row=ScopeRow)

    def names(self) -> list[str]:
        """Every scope's name but a temp scope's, by name: what a hint suggests from."""
        found = self.query("SELECT name FROM scopes WHERE kind != 'temp' ORDER BY name")
        return [r["name"] for r in found]

    def nested(self, name: str, other_than: str | None = None) -> str | None:
        """A scope that `name` would sit inside (a proper prefix of it) or above (one under
        `name/`), `other_than` left out, or None: no scope sits inside another."""
        parts = name.split("/")
        prefixes = ["/".join(parts[:depth]) for depth in range(1, len(parts))]
        marks = ", ".join("?" * len(prefixes)) or "NULL"
        found = self.one(
            f"SELECT name FROM scopes WHERE (name IN ({marks}) OR substr(name, 1, ?) = ?) "
            "AND name IS NOT ? ORDER BY length(name) LIMIT 1",
            (*prefixes, len(name) + 1, name + "/", other_than),
        )
        return None if found is None else found["name"]

    def alias_user(self, alias: str) -> str | None:
        """The scope that uses lake alias `alias`, or None."""
        found = self.one("SELECT name FROM scopes WHERE alias = ?", (alias,))
        return None if found is None else found["name"]

    def add(self, row: ScopeRow) -> None:
        columns = SCOPE_COLUMNS
        marks = ", ".join("?" * len(columns.split(", ")))
        self.execute(
            f"INSERT INTO scopes ({columns}) VALUES ({marks})", tuple(asdict(row).values())
        )

    def changed(self, name: str, changes: Mapping[str, Any]) -> None:
        """Set `changes` (column: value) on scope `name`, and its updated_at."""
        sets = ", ".join(f"{column} = ?" for column in changes)
        self.execute(
            f"UPDATE scopes SET {sets}, updated_at = ? WHERE name = ?",
            (*changes.values(), now(), name),
        )

    def removed(self, name: str) -> None:
        self.execute("DELETE FROM scopes WHERE name = ?", (name,))

    # -- temp scopes ----------------------------------------------------------------------

    def add_temp(self, row: ScopeRow, made_for: str, session_id: str) -> None:
        """Scope `row`, of kind temp, made for module `made_for` in session `session_id`."""
        columns = f"{SCOPE_COLUMNS}, made_for, session_id"
        marks = ", ".join("?" * len(columns.split(", ")))
        values = (*asdict(row).values(), made_for, session_id)
        self.execute(f"INSERT INTO scopes ({columns}) VALUES ({marks})", values)

    def temp(self, name: str) -> TempRow | None:
        """Temp scope `name`'s row; None when there is none, or the scope is no temp scope."""
        return self.one(
            f"SELECT {TEMP_COLUMNS} FROM scopes WHERE name = ? AND kind = 'temp'",
            (name,),
            row=TempRow,
        )

    def temps(self, *, kept: bool = False) -> list[TempRow]:
        """Every temp scope's row, by name; with `kept` only those whose discard failed."""
        failed = " AND discard_failed IS NOT NULL" if kept else ""
        return self.query(
            f"SELECT {TEMP_COLUMNS} FROM scopes WHERE kind = 'temp'{failed} ORDER BY name",
            row=TempRow,
        )

    def hand_temp(self, name: str, owner: str | None, to: str) -> bool:
        """Make temp scope `name`, session `owner`'s, session `to`'s, its moves kept from now
        on; False when it is not `owner`'s any more."""
        found = self.execute(
            "UPDATE scopes SET session_id = ?, updated_at = ?, moving = COALESCE(moving, '{}') "
            "WHERE name = ? AND kind = 'temp' AND session_id IS ? RETURNING name",
            (to, now(), name, owner),
        )
        return bool(found)

    def moving(self, name: str, moves: str) -> None:
        """Keep `moves` (JSON), the moves out of temp scope `name` about to be made."""
        self.execute("UPDATE scopes SET moving = ? WHERE name = ?", (moves, name))

    def discard_failed(self, name: str, problem: str) -> None:
        """Mark temp scope `name`'s discard failed now, for `problem` (its code)."""
        moment = now()
        self.execute(
            "UPDATE scopes SET discard_failed = ?, discard_problem = ?, updated_at = ? "
            "WHERE name = ? AND kind = 'temp'",
            (moment, problem, moment, name),
        )

    def trashed(self, row: TrashRow) -> None:
        columns = ", ".join(TrashRow.__dataclass_fields__)
        marks = ", ".join("?" * len(TrashRow.__dataclass_fields__))
        self.execute(f"INSERT INTO trash ({columns}) VALUES ({marks})", tuple(asdict(row).values()))

    def trash_item(self, trash_id: str) -> TrashRow | None:
        columns = ", ".join(TrashRow.__dataclass_fields__)
        return self.one(f"SELECT {columns} FROM trash WHERE id = ?", (trash_id,), row=TrashRow)

    def trash_items(self) -> list[TrashRow]:
        """What is in the trash, oldest first."""
        columns = ", ".join(TrashRow.__dataclass_fields__)
        return self.query(f"SELECT {columns} FROM trash ORDER BY deleted_at, id", row=TrashRow)

    def untrashed(self, trash_id: str) -> None:
        """Drop trash item `trash_id`'s row: it was restored, or emptied."""
        self.execute("DELETE FROM trash WHERE id = ?", (trash_id,))

    # -- projects ---------------------------------------------------------------------------

    def approvals(self, scope_id: str) -> dict[str, str]:
        """Project `scope_id`'s approved secrets: variable prefix -> vault profile."""
        found = self.query(
            "SELECT name, profile FROM project_secrets WHERE scope_id = ? ORDER BY name",
            (scope_id,),
        )
        return {r["name"]: r["profile"] for r in found}

    def approved_for(self, profile: str) -> list[str]:
        """The projects, but archived ones, with a secret of `profile` (in lower case) approved."""
        found = self.query(
            "SELECT DISTINCT s.name FROM project_secrets p JOIN scopes s ON s.id = p.scope_id"
            " WHERE lower(p.profile) = ? AND s.status != 'archived' ORDER BY s.name",
            (profile,),
        )
        return [r["name"] for r in found]

    def approve(self, scope_id: str, approved: Mapping[str, str]) -> None:
        """Make `approved` project `scope_id`'s approved secrets, every earlier one dropped."""
        self.execute("DELETE FROM project_secrets WHERE scope_id = ?", (scope_id,))
        moment = now()
        for name, profile in sorted(approved.items()):
            self.execute(
                "INSERT INTO project_secrets (scope_id, name, profile, approved_at) "
                "VALUES (?, ?, ?, ?)",
                (scope_id, name, profile, moment),
            )

    def task_ran(self, scope_id: str, result: TaskResult) -> None:
        """Keep `result` as the last of its task in project `scope_id`."""
        self.execute(
            "INSERT OR REPLACE INTO project_results "
            "(scope_id, task, run_id, operation, exit_code, finished_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (scope_id, *asdict(result).values()),
        )

    def task_results(self, scope_id: str) -> dict[str, TaskResult]:
        """The last result of each task toft keeps for project `scope_id`, by task."""
        columns = ", ".join(TaskResult.__dataclass_fields__)
        found = self.query(
            f"SELECT {columns} FROM project_results WHERE scope_id = ? ORDER BY task",
            (scope_id,),
            row=TaskResult,
        )
        return {r.task: r for r in found}

    def every_task_result(self) -> dict[str, dict[str, TaskResult]]:
        """`task_results` of every project, by its scope's id."""
        columns = ", ".join(TaskResult.__dataclass_fields__)
        found: dict[str, dict[str, TaskResult]] = {}
        for row in self.query(f"SELECT scope_id, {columns} FROM project_results ORDER BY task"):
            kept = {name: row[name] for name in TaskResult.__dataclass_fields__}
            found.setdefault(row["scope_id"], {})[row["task"]] = TaskResult(**kept)
        return found

    def every_outdated(self) -> dict[str, OutdatedThen]:
        """`outdated` of every project that was asked for, by its scope's id."""
        sql = "SELECT scope_id, run_id, asked_at, packages_json FROM project_outdated"
        return {
            row["scope_id"]: OutdatedThen(
                row["run_id"], row["asked_at"], json.loads(row["packages_json"])
            )
            for row in self.query(sql)
        }

    def runs_named(self) -> list[str]:
        """The runs that gave the results the projects show, by their ids."""
        sql = "SELECT run_id FROM project_results UNION SELECT run_id FROM project_outdated"
        return [row["run_id"] for row in self.query(sql)]

    def every_debug_port(self) -> dict[str, int]:
        """`debug_port` of every project that has one, by its scope's id."""
        found = self.query("SELECT scope_id, port FROM project_ports")
        return {row["scope_id"]: int(row["port"]) for row in found}

    def keep_outdated(self, scope_id: str, found: OutdatedThen) -> None:
        self.execute(
            "INSERT OR REPLACE INTO project_outdated (scope_id, run_id, asked_at, packages_json) "
            "VALUES (?, ?, ?, ?)",
            (scope_id, found.run_id, found.asked_at, json.dumps(found.packages)),
        )

    def outdated(self, scope_id: str) -> OutdatedThen | None:
        """What the last `storage.outdated` of project `scope_id` found; None before one."""
        found = self.one(
            "SELECT run_id, asked_at, packages_json FROM project_outdated WHERE scope_id = ?",
            (scope_id,),
        )
        if found is None:
            return None
        return OutdatedThen(found["run_id"], found["asked_at"], json.loads(found["packages_json"]))

    def debug_port(self, scope_id: str) -> int | None:
        """Project `scope_id`'s debug port; None for a project made before toft kept one."""
        found = self.one("SELECT port FROM project_ports WHERE scope_id = ?", (scope_id,))
        return None if found is None else int(found["port"])

    def debug_ports(self) -> set[int]:
        """Every project's debug port."""
        return {int(r["port"]) for r in self.query("SELECT port FROM project_ports")}

    def keep_debug_port(self, scope_id: str, port: int) -> None:
        self.execute("INSERT INTO project_ports (scope_id, port) VALUES (?, ?)", (scope_id, port))

    def picked(self, scope_id: str) -> set[str]:
        """What the owner picked of personal's for project `scope_id`'s context package, by id."""
        sql = "SELECT artifact_id FROM project_personal WHERE scope_id = ?"
        return {r["artifact_id"] for r in self.query(sql, (scope_id,))}

    def pick(self, scope_id: str, ids: Collection[str]) -> None:
        """Make `ids` what is picked for it, and nothing else."""
        self.execute("DELETE FROM project_personal WHERE scope_id = ?", (scope_id,))
        for id_ in sorted(ids):
            self.execute(
                "INSERT INTO project_personal (scope_id, artifact_id) VALUES (?, ?)",
                (scope_id, id_),
            )

    def made_files(self, scope_id: str) -> dict[str, str]:
        """What toft wrote in project `scope_id` as it made it, or was about to: each file's path,
        and the SHA-256 of its bytes; each folder's, and nothing."""
        sql = "SELECT path, sha256 FROM project_made WHERE scope_id = ?"
        return {r["path"]: r["sha256"] for r in self.query(sql, (scope_id,))}

    def forget_made_files(self, scope_id: str) -> None:
        self.execute("DELETE FROM project_made WHERE scope_id = ?", (scope_id,))

    def keep_as_made(self, scope_id: str, path: str, before: bytes, now: bytes) -> None:
        """Toft itself made `now` of a file that held `before`: it stays one that toft made, if it
        was that until then."""
        self.execute(
            "UPDATE project_made SET sha256 = ? WHERE scope_id = ? AND path = ? AND sha256 = ?",
            (hashlib.sha256(now).hexdigest(), scope_id, path, hashlib.sha256(before).hexdigest()),
        )

    def keep_made_files(self, scope_id: str, made: Mapping[str, str]) -> None:
        for path, sha256 in made.items():
            self.execute(
                "INSERT INTO project_made (scope_id, path, sha256) VALUES (?, ?, ?)",
                (scope_id, path, sha256),
            )


@contextmanager
def read_catalog(tenant: CatalogPaths) -> Iterator[StorageCatalog | None]:
    """The tenant's storage catalog, open to read, or None when it has none yet: a read makes
    nothing (`StorageCatalog.existing`)."""
    catalog = StorageCatalog.existing(tenant)
    if catalog is None:
        yield None
        return
    with catalog:
        yield catalog
