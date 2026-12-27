"""The personal level: its name, how a call from a tenant names one of its things
(`personal:NAME`, `PREFIX`, `level_name`), and the rule a session keeps for it: a tenant
session reads personal, read-only, and never changes it (`personal_read_only`,
`refuse_change`). `read_levels` gives a list its catalogs: the call's own, then personal's.

A tenant reads personal's catalog read-only, so it never brings an older one up to date:
`personal_catalog` then says so (CATALOG_OUTDATED, with the command that does), and a read
of every level leaves personal out with that warning, while a read of one of personal's
things stops with it. So it goes when personal's folder is gone (LEVEL_MISSING): `NOT_READ`.

Nothing of personal's leaves it for a tenant unless the owner says so of that very thing
(`linked_personal`, `picked`)."""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.names import validate_row_name
from toft.core.shell import quoted

if TYPE_CHECKING:
    from toft.core.catalog import Catalog
    from toft.core.tenant import TenantContext

PERSONAL = "personal"  # the owner's own level, kept like a tenant under this reserved name
PREFIX = f"{PERSONAL}:"  # before a name or an id: one of personal's, read from a tenant
OUTDATED = "CATALOG_OUTDATED"
MISSING = "LEVEL_MISSING"  # its folder is gone (`toft.core.tenant.level_missing`)
NOT_READ = frozenset({OUTDATED, MISSING})  # why a tenant's list leaves personal out, and goes on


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
    than this toft; LEVEL_MISSING when personal's folder is gone. The caller closes it."""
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
    personal's. A personal that can't be read now (`NOT_READ`) is left out: `left_out` says so
    of `what` ("lookups"), with what brings it in, for the caller to give as a warning. Each
    catalog is open for its turn only."""
    for personal in (False, True) if from_tenant(tenant) else (False,):
        catalog, left_out = None, None
        try:
            catalog = level_catalog(cls, tenant, upgrade, personal=personal)
        except HandlerError as exc:
            if not personal or exc.code not in NOT_READ:
                raise
            message = f"personal's {what} are left out: {exc.message}"
            left_out = HandlerError(exc.category, exc.code, message, exc.hint)
        if catalog is None:
            yield LevelRead(personal, None, left_out)
            continue
        with catalog:
            yield LevelRead(personal, catalog)


# -- what the owner picks of personal's, to copy into a tenant ---------------------------------

PERSONAL_LEFT_OUT = "CONTEXT_PERSONAL_LEFT_OUT"
SHOWN = 5  # titles that it names
COPIED = ("document", "task")  # what a project's context package can have a copy of


def is_original(link: Mapping[str, Any]) -> bool:
    """Whether a line of `artifacts.linked` leads from a copy that Use here made to its original in
    personal: the tenant has that text already, as its own, so nothing offers it once more."""
    # Its `revision` tells: every copy's link says which one it was made of, and no other link has
    # one, as only a module can give it and only `tenant.use_here` does. Not the type: a design that
    # `docs.new` starts from a document of personal's is `derived_from` it too, and that text is not
    # in the tenant. Nor `written_by`, which says the module and not what the link means.
    return bool(link["revision"]) and personal_part(link["id"]) is not None


def linked_personal(links: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Of the lines of `artifacts.linked`, as a tenant sees them: personal's documents and tasks
    they lead to, each once. Its id, its type, its title, and the `name` a call takes for it, which
    is its title unless two have that. What only `mentions` something is not linked to it, what is
    put away is not offered, and neither is what the tenant has a copy of (`is_original`)."""
    found = {
        one["id"]: (one["end_type"], own_part(one["name"]))
        for one in links
        if personal_part(one["id"]) is not None
        and one["end_type"] in COPIED
        and one["type"] != "mentions"
        and one["status"] == "active"
        and not is_original(one)
    }
    many = Counter(_key(title) for _, title in found.values())
    return [
        {"id": id_, "type": type_, "title": title, "name": title if many[_key(title)] == 1 else id_}
        for id_, (type_, title) in found.items()
    ]


def picked(names: Iterable[str], among: Sequence[Mapping[str, str]], what: str) -> list[str]:
    """The ids of those `among` (`linked_personal`) that `names` name, each by its title, with or
    without `personal:`, or its id. PERSONAL_NOT_LINKED for one that is none, or that two have;
    `what`: what they are linked to."""
    ids = []
    for name in names:
        said = _key(own_part(name))
        its = [
            one["id"]
            for one in among
            if name in (one["id"], own_part(one["id"])) or said == _key(one["title"])
        ]
        if len(its) != 1:
            why = "more than one" if its else "no document or task"
            can = [one["name"] for one in among]
            near = did_you_mean(own_part(name), can)
            every = f"These can be brought: {', '.join(can)}." if can else "None is linked to it."
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "PERSONAL_NOT_LINKED",
                f"{why} of personal's that is linked to {what} has one of the names given",
                " ".join(filter(None, [near, every, "One of two with the same title is named by "
                                       "its id." if its else ""])),
            )  # fmt: skip
        ids += its
    return list(dict.fromkeys(ids))


def not_copied(left: Sequence[Mapping[str, str]], project: str, bring: str) -> HandlerError:
    """What a warning says of the ones that were not picked (`left`), with the command that brings
    one: `bring` and its name."""
    names = ", ".join(f"“{one['title']}”" for one in left[:SHOWN])
    more = f" and {len(left) - SHOWN} more" if len(left) > SHOWN else ""
    its = "1 document or task" if len(left) == 1 else f"{len(left)} documents and tasks"
    return HandlerError(
        ErrorCategory.PERMISSION,
        PERSONAL_LEFT_OUT,
        f"{its} of personal's linked to {project} {'is' if len(left) == 1 else 'are'} not copied "
        f"into the project's folder: {names}{more}",
        f"Copy one there if you want it: {bring} --bring {quoted(left[0]['name'])}",
    )


def _key(title: str) -> str:
    return unicodedata.normalize("NFC", title).strip().casefold()
