"""The personal level: its name, how a call from a tenant names one of its things
(`personal:NAME`, `PREFIX`, `level_name`), and the rule a session keeps for it: a tenant
session reads personal, read-only, and never changes it (`personal_read_only`,
`refuse_change`). `read_levels` gives a list its catalogs: the call's own, then personal's.

A tenant reads personal's catalog read-only, so it never brings an older one up to date:
`personal_catalog` then says so (CATALOG_OUTDATED, with the command that does), and a read
of every level leaves personal out with that warning, while a read of one of personal's
things stops with it."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import validate_row_name

if TYPE_CHECKING:
    from toft.core.catalog import Catalog
    from toft.core.tenant import TenantContext

PERSONAL = "personal"  # the owner's own level, kept like a tenant under this reserved name
PREFIX = f"{PERSONAL}:"  # before a name or an id: one of personal's, read from a tenant
OUTDATED = "CATALOG_OUTDATED"


class Named(Protocol):
    """What a level is named by: a tenant's context, or the Dispatcher's tenant."""

    @property
    def name(self) -> str: ...


def personal_read_only(name: str, operation: str) -> HandlerError:
    """PERSONAL_READ_ONLY: a tenant session reads personal (`name`) and never changes it;
    `operation` could."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "PERSONAL_READ_ONLY",
        f"{name} is read-only from a tenant session; {operation} could change it",
        f'Change it in a personal session, toft.init(tenant="{PERSONAL}") in a new kernel or '
        "process, or promote what you wrote (code, a query, a document) from this tenant.",
    )


def from_tenant(level: Named) -> bool:
    """Whether a call at `level` runs in a tenant, from which `personal:` reaches personal.
    At personal itself the prefix names its own."""
    return level.name != PERSONAL


def personal_part(ref: str) -> str | None:
    """What follows `personal:` in `ref`, or None when it names none of personal's."""
    return ref[len(PREFIX) :] if ref.startswith(PREFIX) else None


def own_part(ref: str) -> str:
    """`ref` as its own level names it: without `personal:`."""
    part = personal_part(ref)
    return ref if part is None else part


@dataclass(frozen=True)
class LevelName:
    """The name of a module's thing (a lookup, a pipeline) as a call gives it: its name in its
    level's catalog, and whether it is one of personal's, read from a tenant (`personal`)."""

    name: str
    personal: bool = False

    @property
    def shown(self) -> str:
        """The name as the call's level names it: `personal:` before one of personal's."""
        return PREFIX + self.name if self.personal else self.name


def level_name(text: str, what: str, *, from_tenant: bool) -> LevelName:
    """What `text` names; INVALID_NAME, naming `what` ("the lookup's name") and with the row
    name rule in the hint, when the name (what follows `personal:`) breaks it. `from_tenant`:
    the call runs in a tenant, from which the prefix reaches personal."""
    part = personal_part(text)
    name = text if part is None else part
    validate_row_name(name, what)
    return LevelName(name, personal=part is not None and from_tenant)


def refuse_change(personal: bool, operation: str) -> None:
    """PERSONAL_READ_ONLY when `operation` would change one of personal's things, read from a
    tenant (`personal`)."""
    if personal:
        raise personal_read_only(PERSONAL, operation)


def personal_catalog[C: Catalog](cls: type[C], upgrade: str) -> C | None:
    """Personal's `cls` catalog, opened read-only as a call from a tenant reads it, or None
    when personal has none yet. CATALOG_OUTDATED, naming the command that brings it up to
    date (`upgrade`, run in a personal session, which opens it to write), when it is older
    than this toft. The caller closes it."""
    from toft.core.tenant import TenantContext, toft_home  # it imports this module

    catalog = cls.existing(TenantContext.at(toft_home(), PERSONAL, read_only=True))
    if catalog is None:
        return None
    try:
        catalog.open()
    except HandlerError as exc:
        if exc.code != OUTDATED:
            raise
        raise HandlerError(
            exc.category,
            OUTDATED,
            f"personal's {cls.NAME} catalog is older than this toft, which reads it "
            f"read-only from a tenant: {exc.message}",
            f"Bring it up to date: {upgrade} (a personal session opens it to write).",
        ) from None
    return catalog


def level_catalog[C: Catalog](
    cls: type[C], tenant: TenantContext, upgrade: str, *, personal: bool
) -> C | None:
    """The call's own `cls` catalog, or personal's when `personal` (`personal_catalog`); None
    when that level has none yet. The caller closes it."""
    return personal_catalog(cls, upgrade) if personal else cls.existing(tenant)


@dataclass(frozen=True)
class LevelRead[C: Catalog]:
    """A level a list or a search reads: whether it is personal's, read from a tenant, and its
    catalog, open (None when the level has none yet, or is left out: `left_out` says why)."""

    personal: bool
    catalog: C | None = None
    left_out: HandlerError | None = None


def read_levels[C: Catalog](
    cls: type[C], tenant: TenantContext, upgrade: str, what: str
) -> Iterator[LevelRead[C]]:
    """Each level a list or a search from `tenant` reads: its own, then, from a tenant,
    personal's. An outdated personal is left out: `left_out` says so of `what` ("lookups"),
    as CATALOG_OUTDATED with the command that brings it in, for the caller to give as a
    warning. Each catalog is open for its turn only."""
    for personal in (False, True) if from_tenant(tenant) else (False,):
        catalog, left_out = None, None
        try:
            catalog = level_catalog(cls, tenant, upgrade, personal=personal)
        except HandlerError as exc:
            if not personal or exc.code != OUTDATED:
                raise
            message = f"personal's {what} are left out: {exc.message}"
            left_out = HandlerError(exc.category, exc.code, message, exc.hint)
        if catalog is None:
            yield LevelRead(personal, None, left_out)
            continue
        with catalog:
            yield LevelRead(personal, catalog)
