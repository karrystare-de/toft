"""The ticket: everything main hands a runtime for one job, and the calls in it. Versioned: a
reader ignores fields it does not know and refuses another schema version (`TICKET_VERSION`).

A ticket holds the call's params and the answers main already got, secrets included, so
nothing here prints params, answers or reports. Its values are frozen copies, all the way
down (mappings read-only, lists as tuples), so a ticket never changes after it is made, and
is not hashable."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar

from toft.contracts._wire import WireContract, canonical, json_value
from toft.contracts.issue import Issue
from toft.contracts.schema import (
    field_of,
    frozen,
    invalid_contract,
    located_items,
    refuse_other_version,
)
from toft.core.scoped_paths import OutsidePlacement

TICKET_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Call(WireContract):
    """One operation with its params, called as `module`: a runtime child the job may run, or
    the call behind an answer or a deferred write. Its params can hold secrets, so its repr
    leaves them out."""

    WHERE: ClassVar[str] = "call"

    module: str
    operation: str
    params: Mapping[str, Any] = field(repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", frozen(self.params, self.WHERE))

    def key(self) -> str:
        """The same text for the same module, operation and params, whatever their order: what
        a call is looked up by, since its params make it unhashable."""
        return canonical([self.module, self.operation, self.params])

    def to_dict(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "operation": self.operation,
            "params": json_value(self.params),
        }

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> Call:
        return cls(
            field_of(data, "module", str, where),
            field_of(data, "operation", str, where),
            field_of(data, "params", dict[str, Any], where),
        )


@dataclass(frozen=True)
class AnsweredPath(WireContract):
    """The `ScopedPath` a main-side read gave while planning (`storage.path`), as data, so the
    job's read gets the same path (`toft.dispatch.values.answered_path`). `folder` is the
    scope's folder storage placed and `root` its real path then: the runtime's path compares
    every use to `root`, so a link that replaced the folder since is PATH_OUTSIDE_SCOPE at
    the use it would redirect, as in main. `relative`, `writable` and `read_only` are the
    path's own. Never built from the report's `path`, which is for people."""

    WHERE: ClassVar[str] = "answered path"

    scope: str
    folder: str
    root: str
    relative: str = ""
    writable: bool = False
    read_only: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "folder": self.folder,
            "root": self.root,
            "relative": self.relative,
            "writable": self.writable,
            "read_only": self.read_only,
        }

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> AnsweredPath:
        return cls(
            field_of(data, "scope", str, where),
            field_of(data, "folder", str, where),
            field_of(data, "root", str, where),
            field_of(data, "relative", str, where, ""),
            field_of(data, "writable", bool, where, False),
            field_of(data, "read_only", bool, where, False),
        )


@dataclass(frozen=True)
class Answer(WireContract):
    """The report main got for a main-side read while planning (`planner.ask`, a profile's
    secret), so the job gets it without asking main again. `secret`: the report is a secret
    (a profile's, from the vault), so the runtime marks each of its texts as one and no
    result it sends back holds them. Written by every writer; read as False when missing.
    `path`: the read's value was a `ScopedPath`, carried as data (None for any other read,
    and read as None when missing); the runtime machinery never looks inside the report."""

    WHERE: ClassVar[str] = "answer"

    call: Call
    report: Mapping[str, Any] = field(repr=False)
    secret: bool = False
    path: AnsweredPath | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "report", frozen(self.report, self.WHERE))

    def to_dict(self) -> dict[str, Any]:
        return {
            "call": self.call.to_dict(),
            "report": json_value(self.report),
            "secret": self.secret,
            "path": None if self.path is None else self.path.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> Answer:
        path = field_of(data, "path", dict | None, where, None)
        return cls(
            Call.from_dict(field_of(data, "call", dict, where), f"{where}.call"),
            field_of(data, "report", dict[str, Any], where),
            field_of(data, "secret", bool, where, False),
            None if path is None else AnsweredPath.from_dict(path, f"{where}.path"),
        )


@dataclass(frozen=True)
class DeferredGrant(WireContract):
    """A main-side write the job may ask main to run once it finishes (`planner.defer`).
    `path_under` lets one `storage.write_file` grant cover a folder; `ids` holds the ids main
    allocated for it, by param name, which main's write uses whatever the job passes. `files` are
    the paths in the scope of those files under the folder that main named itself while planning:
    the job gives such a path back as it is, where any other name of a file is scrubbed."""

    WHERE: ClassVar[str] = "deferred grant"

    call: Call
    path_under: str | None = None
    ids: Mapping[str, str] = field(default_factory=dict)
    files: tuple[str, ...] = field(default=(), repr=False)  # a name may hold a value's letters

    def __post_init__(self) -> None:
        object.__setattr__(self, "ids", frozen(self.ids, self.WHERE))
        object.__setattr__(self, "files", tuple(self.files))

    def to_dict(self) -> dict[str, Any]:
        return {
            "call": self.call.to_dict(),
            "path_under": self.path_under,
            "ids": dict(self.ids),
            "files": list(self.files),
        }

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> DeferredGrant:
        return cls(
            Call.from_dict(field_of(data, "call", dict, where), f"{where}.call"),
            field_of(data, "path_under", str | None, where, None),
            field_of(data, "ids", dict[str, str], where, {}),
            tuple(field_of(data, "files", list[str], where, [])),
        )


@dataclass(frozen=True)
class PlannedOutside(WireContract):
    """An outside path main bound and checked while planning (another tenant's folder and
    TOFT_HOME refused), as data, so the runtime binds the same path with no TOFT_HOME of its
    own: `given` as the call gave it, `folder` made absolute, `root` its real path, the
    identity of what it named (`device`, `inode`, None when nothing was there), which every
    use compares to, and TOFT_HOME's volume (`home_device`), where a hard link is refused."""

    WHERE: ClassVar[str] = "planned outside path"

    given: str
    folder: str
    root: str
    device: int | None = None
    inode: int | None = None
    home_device: int | None = None

    @classmethod
    def of(cls, given: str, placed: OutsidePlacement) -> PlannedOutside:
        """What main found binding path `given` (`OutsidePath.placement`), to send."""
        return cls(
            given, placed.folder, placed.root, placed.device, placed.inode, placed.home_device
        )

    def placement(self) -> OutsidePlacement:
        """It as the runtime binds the path from (`OutsidePath.placed`)."""
        return OutsidePlacement(self.folder, self.root, self.device, self.inode, self.home_device)

    def to_dict(self) -> dict[str, Any]:
        return {
            "given": self.given,
            "folder": self.folder,
            "root": self.root,
            "device": self.device,
            "inode": self.inode,
            "home_device": self.home_device,
        }

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> PlannedOutside:
        return cls(
            field_of(data, "given", str, where),
            field_of(data, "folder", str, where),
            field_of(data, "root", str, where),
            field_of(data, "device", int | None, where, None),
            field_of(data, "inode", int | None, where, None),
            field_of(data, "home_device", int | None, where, None),
        )


@dataclass(frozen=True)
class RefusedCall(WireContract):
    """A runtime child whose plan was refused in main, and why, for a call that was planned all
    the same (a pipeline's dry run, which tells of every step): the job that makes it is answered
    with `error`, and the child never runs."""

    WHERE: ClassVar[str] = "refused call"

    call: Call
    error: Issue

    def to_dict(self) -> dict[str, Any]:
        return {"call": self.call.to_dict(), "error": self.error.to_dict()}

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> RefusedCall:
        return cls(
            Call.from_dict(field_of(data, "call", dict[str, Any], where), f"{where}.call"),
            Issue.from_dict(field_of(data, "error", object, where), f"{where}.error"),
        )


@dataclass(frozen=True, kw_only=True, repr=False)
class Ticket(WireContract):
    """Everything a runtime needs to run one job, given at the start: who and where (tenant,
    environment, runtime), the call (run id, operation, params, caller), the features and
    module configs it needs, and what it is allowed (answers, children, deferred writes). It
    names the job's temp scope and input value file, and never a path to a tenant's catalogs.
    `outside` holds each outside path main bound for the call and its planned children, which
    the runtime binds from it (it has no TOFT_HOME to check one against). `refused` holds the
    planned children that main's own plan of them refused.

    `planned_at` is when main planned the call, with main's own UTC offset (never converted to
    UTC), so the runtime fills `{date}` and `{time}` with main's local time."""

    WHERE: ClassVar[str] = "ticket"

    ticket_id: str
    toft_version: str
    # each `toft-<name>` distribution the ticket's calls name, with the version main runs
    plugin_versions: Mapping[str, str] = field(default_factory=dict)
    tenant: str
    environment: str | None = None
    runtime: str | None = None
    run_id: str
    operation: str
    params: Mapping[str, Any]
    # the module that called the operation in main; None for a top-level call
    caller: str | None = None
    features: tuple[str, ...] = ()
    configs: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    answers: tuple[Answer, ...] = ()
    children: tuple[Call, ...] = ()
    deferred: tuple[DeferredGrant, ...] = ()
    outside: tuple[PlannedOutside, ...] = ()  # read as none when missing
    refused: tuple[RefusedCall, ...] = ()  # read as none when missing
    temp: str
    value_in: str | None = None
    planned_at: datetime
    schema_version: int = TICKET_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.planned_at.utcoffset() is None:
            raise ValueError("planned_at is main's local time with its UTC offset")
        for name in ("plugin_versions", "params", "configs"):
            object.__setattr__(self, name, frozen(getattr(self, name), self.WHERE))
        for name in ("features", "answers", "children", "deferred", "refused"):
            object.__setattr__(self, name, tuple(getattr(self, name)))

    def __repr__(self) -> str:  # its params and answers can hold secrets
        return f"Ticket(ticket_id={self.ticket_id!r}, operation={self.operation!r})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "ticket_id": self.ticket_id,
            "toft_version": self.toft_version,
            "plugin_versions": dict(self.plugin_versions),
            "tenant": self.tenant,
            "environment": self.environment,
            "runtime": self.runtime,
            "run_id": self.run_id,
            "operation": self.operation,
            "params": json_value(self.params),
            "caller": self.caller,
            "features": list(self.features),
            "configs": json_value(self.configs),
            "answers": [a.to_dict() for a in self.answers],
            "children": [c.to_dict() for c in self.children],
            "deferred": [d.to_dict() for d in self.deferred],
            "outside": [o.to_dict() for o in self.outside],
            "refused": [r.to_dict() for r in self.refused],
            "temp": self.temp,
            "value_in": self.value_in,
            "planned_at": self.planned_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> Ticket:
        """Read a ticket, ignoring fields it does not know. Another schema version is
        `TICKET_VERSION`; a malformed one is `INVALID_CONTRACT`."""
        w = where
        refuse_other_version(data, TICKET_SCHEMA_VERSION, w, code="TICKET_VERSION")
        return cls(
            ticket_id=field_of(data, "ticket_id", str, w),
            toft_version=field_of(data, "toft_version", str, w),
            plugin_versions=field_of(data, "plugin_versions", dict[str, str], w, {}),
            tenant=field_of(data, "tenant", str, w),
            environment=field_of(data, "environment", str | None, w, None),
            runtime=field_of(data, "runtime", str | None, w, None),
            run_id=field_of(data, "run_id", str, w),
            operation=field_of(data, "operation", str, w),
            params=field_of(data, "params", dict[str, Any], w),
            caller=field_of(data, "caller", str | None, w, None),
            features=tuple(field_of(data, "features", list[str], w, [])),
            configs=field_of(data, "configs", dict[str, dict[str, Any]], w, {}),
            answers=tuple(Answer.from_dict(x, at) for at, x in located_items(data, "answers", w)),
            children=tuple(Call.from_dict(x, at) for at, x in located_items(data, "children", w)),
            deferred=tuple(
                DeferredGrant.from_dict(x, at) for at, x in located_items(data, "deferred", w)
            ),
            outside=tuple(
                PlannedOutside.from_dict(x, at) for at, x in located_items(data, "outside", w)
            ),
            refused=tuple(
                RefusedCall.from_dict(x, at) for at, x in located_items(data, "refused", w)
            ),
            temp=field_of(data, "temp", str, w),
            value_in=field_of(data, "value_in", str | None, w, None),
            planned_at=_planned_at(data, w),
        )


def _planned_at(data: Any, where: str) -> datetime:
    when: datetime | None
    try:
        when = datetime.fromisoformat(field_of(data, "planned_at", str, where))
    except ValueError:
        when = None  # refused below, outside the handler: the ValueError quotes the text
    if when is None or when.utcoffset() is None:
        raise invalid_contract(where, "`planned_at` is not an ISO 8601 time with a UTC offset")
    return when
