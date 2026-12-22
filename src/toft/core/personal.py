"""The personal level: its name, how a call from a tenant names one of its things
(`personal:NAME`, `PREFIX`), and the rule a session keeps for it: a tenant session reads
personal, read-only, and never changes it (`personal_read_only`, `refuse_change`).

A tenant reads personal's catalog read-only, so it never brings an older one up to date:
`personal_catalog` then says so (CATALOG_OUTDATED, with the command that does), and a read
of every level leaves personal out with that warning, while a read of one of personal's
things stops with it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from toft.core.errors import ErrorCategory, HandlerError

if TYPE_CHECKING:
    from toft.core.catalog import Catalog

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
