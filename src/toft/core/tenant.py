"""Tenants as the rest of toft sees them: `TOFT_HOME`, the tenant name rule, a tenant's
context (the folders a module finds its catalog and files in), the tenant list
(`TenantCatalog`, at `TOFT_HOME/tenants.sqlite`, which the tenants module writes), which
tenant a call runs in, and the refusal of a path in another tenant's folder."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Self

from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.names import RESERVED_TEXT, is_reserved
from toft.core.paths import Listing, Place, locate

HOME_VARIABLE = "TOFT_HOME"
TENANT_VARIABLE = "TOFT_TENANT"
PERSONAL = "personal"  # the owner's own level, kept like a tenant under this reserved name
LIST_FILE = "tenants.sqlite"
NAME_RULE = "^[a-z0-9][a-z0-9_-]{0,99}$"
NAME = re.compile(NAME_RULE)
NAME_HINT = (
    f"Names match {NAME_RULE} (lower-case letters, digits, `_` and `-`, starting with a letter "
    f"or digit, at most 100 characters) and are not a Windows reserved name: {RESERVED_TEXT}."
)


def toft_home() -> Path:
    """Where toft keeps everything: `TOFT_HOME`, or `.toft` in the user's folder."""
    return Path(os.environ.get(HOME_VARIABLE) or Path.home() / ".toft")


def check_name(name: str, what: str = "tenant name") -> str:
    """`name` when it follows the tenant name rule; else INVALID_NAME, whose hint states the
    rule. Environment names follow it too. Neither message nor hint holds the name: what was
    typed may be anything."""
    if not isinstance(name, str):
        why = "is not text"
    elif is_reserved(name):
        why = "is a Windows reserved name"
    elif not NAME.fullmatch(name):
        why = "breaks the name rule"
    else:
        return name
    raise HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_NAME", f"{what} {why}", NAME_HINT)


@dataclass(frozen=True)
class TenantContext:
    """One tenant as a call sees it: its name, its folder under `TOFT_HOME/tenants/`, the
    session's environment and whether it is archived (the Dispatcher then refuses S1 and S2
    operations). It is the `toft.dispatch.Tenant` the Dispatcher runs for."""

    name: str
    root: Path
    environment: str | None
    archived: bool

    def __post_init__(self) -> None:
        check_name(self.name)
        if self.environment is not None:
            check_name(self.environment, "environment name")

    @classmethod
    def at(
        cls, home: Path, name: str, environment: str | None = None, archived: bool = False
    ) -> Self:
        """Tenant `name`'s context, its folder at `home/tenants/<name>`."""
        return cls(name, home / "tenants" / name, environment, archived)

    def catalog_path(self, module: str) -> Path:
        """Where `module` keeps its catalog: `catalogs/<module>.sqlite`."""
        return self.root / "catalogs" / f"{module}.sqlite"

    @property
    def files_root(self) -> Path:
        """Storage's root: the tenant's scopes live here."""
        return self.root / "files"

    @property
    def temp(self) -> Path:
        """The tenant's scratch: temp scopes, session locks."""
        return self.root / "temp"

    @property
    def folders(self) -> tuple[Path, ...]:
        """The tenant's folder and the three it holds, as `tenant.create` makes them."""
        return (self.root, self.root / "catalogs", self.files_root, self.temp)


class TenantStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


@dataclass(frozen=True)
class TenantRecord:
    """One row of the tenant list. Times are ISO 8601 in UTC, to the second."""

    name: str
    display_name: str | None
    status: TenantStatus
    created_at: str
    archived_at: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", TenantStatus(self.status))

    @property
    def archived(self) -> bool:
        return self.status is TenantStatus.ARCHIVED


class TenantCatalog(Catalog):
    """The tenant list: one file for the whole home, `TOFT_HOME/tenants.sqlite`. It has no
    NAME, so `for_tenant` refuses it: no tenant holds a copy."""

    MIGRATIONS = (
        """CREATE TABLE tenants (
            name TEXT PRIMARY KEY,
            display_name TEXT,
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
            created_at TEXT NOT NULL,
            archived_at TEXT
        )""",
    )
    COLUMNS = "name, display_name, status, created_at, archived_at"

    @classmethod
    def at(cls, home: Path) -> Self:
        return cls(home / LIST_FILE)

    def records(self) -> list[TenantRecord]:
        """Every tenant, personal first, then by name."""
        return self.query(
            f"SELECT {self.COLUMNS} FROM tenants ORDER BY name != ?, name",
            (PERSONAL,),
            row=TenantRecord,
        )

    def record(self, name: str) -> TenantRecord | None:
        return self.one(
            f"SELECT {self.COLUMNS} FROM tenants WHERE name = ?", (name,), row=TenantRecord
        )


def read_tenants(home: Path) -> list[TenantRecord]:
    """Every tenant in `home`'s tenant list, personal first; none when there is no list yet.
    Reading never makes the list, nor `home`."""
    if not (home / LIST_FILE).exists():
        return []
    with TenantCatalog.at(home) as catalog:
        return catalog.records()


def employers(records: Sequence[TenantRecord]) -> list[str]:
    """The employer tenants' names: every tenant but personal."""
    return [r.name for r in records if r.name != PERSONAL]


def default_tenant(employer_names: Sequence[str]) -> str | None:
    """The tenant toft takes when none is named: `TOFT_TENANT`, else the only employer
    tenant (personal is not counted); None when neither picks one."""
    named = os.environ.get(TENANT_VARIABLE) or None
    if named is not None:
        return named
    return employer_names[0] if len(employer_names) == 1 else None


def tenant_not_found(name: str, names: Sequence[str]) -> HandlerError:
    """TENANT_NOT_FOUND, with the closest name and every tenant, or how to make the first.
    A name that breaks the rule is not repeated: what was typed may be anything."""
    shown = f"tenant {name!r}" if NAME.fullmatch(name) else "a tenant of that name"
    if names:
        listing = f"Tenants: {', '.join(sorted(names))}."
        hint = f"{did_you_mean(name.lower(), names)} {listing}".lstrip()
    else:
        hint = "Run: toft tenant create NAME"
    return HandlerError(
        ErrorCategory.NOT_FOUND, "TENANT_NOT_FOUND", f"{shown} does not exist", hint
    )


def tenant_required(employer_names: Sequence[str]) -> HandlerError:
    """TENANT_REQUIRED: no tenant was named and none is the only one. The hint lists the
    employer tenants, or says how to make the first."""
    if not employer_names:
        hint = "Run: toft tenant create NAME"
    else:
        hint = (
            f"Name the tenant: {', '.join(sorted(employer_names))}, or {PERSONAL} "
            f"(toft --tenant NAME, toft.init(tenant=NAME) or {TENANT_VARIABLE}=NAME)."
        )
    return HandlerError(ErrorCategory.INVALID_INPUT, "TENANT_REQUIRED", "no tenant chosen", hint)


def resolve_tenant(home: Path, requested: str | None = None) -> TenantContext:
    """The context of the tenant a call runs in: `requested`, then `TOFT_TENANT`, then the
    only employer tenant (personal is not counted). Refused: no such tenant
    (TENANT_NOT_FOUND), none chosen (TENANT_REQUIRED), and while `TOFT_TENANT` is set, any
    other tenant (TENANT_LOCKED). Resolving makes nothing."""
    locked = os.environ.get(TENANT_VARIABLE) or None
    if requested and locked and requested != locked:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "TENANT_LOCKED",
            f"this process works in tenant {locked!r} only",
            f"{TENANT_VARIABLE} is set: leave the tenant out, or start a new process without "
            f"{TENANT_VARIABLE} to work in another tenant.",
        )
    records = read_tenants(home)
    name = requested or default_tenant(employers(records))
    if name is None:
        raise tenant_required(employers(records))
    record = next((r for r in records if r.name == name), None)
    if record is None:
        error = tenant_not_found(name, [r.name for r in records])
        if name == locked:
            error.hint += f" {TENANT_VARIABLE} names it: change it or unset it."
        raise error
    return TenantContext.at(home, name, archived=record.archived)


def refuse_other_tenant(
    home: Path, own: str, path: Path, label: str, cache: Listing | None = None
) -> Place:
    """Where `path` (links followed) lies for tenant `own`; OTHER_TENANT_PATH, naming `label`
    (the path as the caller gave it), when that is another tenant's folder. Personal's folder
    is not refused to a tenant: every tenant may read personal, and its place comes back as
    area `tenant`, tenant `personal`, for the caller to keep to reading. Decided by file
    identity, so `TENANTS/Beta` on a case-insensitive volume is beta's folder."""
    place = locate(home, own, path, cache)
    if place.area == "tenant" and not (place.tenant == PERSONAL and own != PERSONAL):
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "OTHER_TENANT_PATH",
            f"{label} is in another tenant's folder",
            f"Open a session in that tenant to use it; this one works in {own!r}.",
        )
    return place
