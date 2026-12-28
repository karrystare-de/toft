"""The lookups operations. Every one runs in main, on the catalog of the call's level: the
tenant's, and, read from a tenant, personal's, opened read-only (`personal:NAME`). A read never
makes a catalog; the first `set` does. A plan reads a value for its job with
`planner.ask("lookups.get", name=...)`: the job's ticket carries the answer, and the runtime's
stand-in for `lookups.get` gives it from there. Ported from debox dc3289409f21,
`debox.registry.handlers` and `debox.registry.lookups`."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, cast

from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.personal import (
    MISSING,
    NOT_READ,
    OUTDATED,
    PREFIX,
    LevelName,
    from_tenant,
    level_catalog,
    level_name,
    personal_catalog,
    read_levels,
    refuse_change,
)
from toft.core.search import (
    INDEX_STALE,
    Typed,
    check_limit,
    fts_query,
    search_words,
    snippet_of,
)
from toft.core.sizes import human_size
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, Outcome, Request, refuse_changes
from toft_lookups.catalog import REPAIR, UPGRADE, LookupCatalog, LookupRow
from toft_lookups.params import (
    CopyParams,
    DoctorParams,
    ListParams,
    NameParams,
    RemoveParams,
    SearchParams,
    SetParams,
)
from toft_lookups.values import LIST, decode, encode

SEARCH_EXAMPLE = "toft lookups search VND"
_LINE = {"name": str, "tags": list, "description": str, "bytes": int, "size": str}


class LookupHandler(Handler):
    module = "lookups"
    safety_tier = "S0"

    @property
    def tenant(self) -> TenantContext:
        return cast(TenantContext, self.context.tenant)  # every lookups operation needs one

    @property
    def from_tenant(self) -> bool:
        """Whether the call runs in a tenant, from which `personal:` reaches personal."""
        return from_tenant(self.tenant)

    def lookup(self, text: str) -> LevelName:
        return level_name(text, "the lookup's name", from_tenant=self.from_tenant)

    def refuse_change(self, at: LevelName) -> None:
        """PERSONAL_READ_ONLY for a change to one of personal's lookups, read from a tenant."""
        refuse_change(at.personal, self.name)

    def existing(self, personal: bool) -> LookupCatalog | None:
        """The call's own catalog, or personal's, opened read-only, when `personal`; None
        when that level has no lookup yet. CATALOG_OUTDATED, with the command that brings it
        up to date, when personal's is older than this toft."""
        return level_catalog(LookupCatalog, self.tenant, UPGRADE, personal=personal)

    def readable(self, warnings: list[Issue]) -> Iterator[tuple[bool, LookupCatalog]]:
        """Each catalog a list or a search reads, opened, with whether it is personal's read
        from a tenant: the call's own, then, from a tenant, personal's. An outdated personal
        is left out, with a warning in `warnings` that says how to bring it in."""
        for level in read_levels(LookupCatalog, self.tenant, UPGRADE, "lookups"):
            if why := level.left_out:
                warnings.append(Issue(why.code, why.message, why.hint))
            if level.catalog is not None:
                yield level.personal, level.catalog

    def found(self, at: LevelName) -> LookupRow:
        """The lookup `at` names; LOOKUP_NOT_FOUND, with the closest names, when there is none:
        from a tenant, personal's own when it has that very name."""
        catalog = self.existing(at.personal)
        if catalog is None:
            raise not_found(at, [], self.personal_has(at))
        with catalog:
            row = catalog.entry(at.name)
            if row is None:
                raise not_found(at, catalog.names(), self.personal_has(at))
            return row

    def personal_has(self, at: LevelName) -> bool:
        """Whether `at`, the call's own and missing, is a name personal has, read from a
        tenant; never when personal can't be read now, for a hint is no reason to stop."""
        if at.personal or not self.from_tenant:
            return False
        try:
            catalog = personal_catalog(LookupCatalog, UPGRADE)
        except HandlerError as exc:
            if exc.code not in NOT_READ:
                raise
            return False
        if catalog is None:
            return False
        with catalog:
            return catalog.entry(at.name) is not None


class Set(LookupHandler):
    """Keep a JSON value under a name, made, or changed where it differs.

    Tags and the description are kept unless given. `changed` is false when nothing differed,
    and then nothing was written."""

    name = "lookups.set"
    asks_first = "A value the lookup has now is replaced, and toft keeps no copy of it."
    params_cls = SetParams
    safety_tier = "S1"
    history_keys = ("name", "changed")

    def on_handle(self, request: Request) -> Outcome:
        p: SetParams = request.params
        at = self.lookup(p.name)
        self.refuse_change(at)
        value_json = encode(self.data(p))
        with LookupCatalog.for_tenant(self.tenant) as catalog, catalog.transaction():
            old = catalog.entry(at.name)
            tags = p.tags
            if tags is None:
                tags = old.tags if old is not None else ()
            description = p.description
            if description is None and old is not None:
                description = old.description
            changed = old is None or not old.same(value_json, tags, description)
            derived_from = old.derived_from if old is not None else None  # a copy stays one
            if changed:
                row = catalog.put(at.name, value_json, tags, description, derived_from)
            else:
                row = old
        report = {**entry_report(row, at), "changed": changed}
        return Outcome(report=report, metrics={"changed": int(changed)})

    @staticmethod
    def data(p: SetParams) -> Any:
        """The value to keep: `data`, or with `json_value` the JSON text it is, read."""
        if not p.json_value:
            return p.data
        if not isinstance(p.data, str):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"json_value reads one text as JSON, and data is a {type(p.data).__name__}",
                "Leave json_value out: data is a value already.",
            )
        return decode(p.data)


class Get(LookupHandler):
    """Get a lookup: its value, tags and description."""

    name = "lookups.get"
    params_cls = NameParams
    history_keys = ("name",)

    def on_handle(self, request: Request) -> Outcome:
        at = self.lookup(request.params.name)
        if at.personal and request.caller is not None:
            raise not_copied(at)  # a run, a job's plan: Copy to use
        return Outcome(report=entry_report(self.found(at), at))


class Copy(LookupHandler):
    """Copy one of personal's lookups into this tenant, for its runs and jobs to use.

    The copy holds personal's value, tags and description, and records where it came from
    (`derived_from`); changing personal's later leaves it as it is. Copying it again
    refreshes it. A lookup of that name that is no copy of it is never overwritten: name the
    copy with --to."""

    name = "lookups.copy"
    params_cls = CopyParams
    safety_tier = "S1"
    history_keys = ("name", "changed")

    def on_handle(self, request: Request) -> Outcome:
        p: CopyParams = request.params
        source = self.lookup(p.name)
        if not source.personal:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "lookups.copy copies one of personal's lookups, named personal:NAME, into a tenant",
                "Copy it in the tenant that needs it: toft --tenant TENANT lookups copy "
                "personal:NAME (--to NAME names the copy).",
            )
        target = self.lookup(p.to or source.name)
        if target.personal:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_NAME",
                "the copy's name names one of personal's, and a copy is the tenant's own",
                f"Name it without the prefix: --to {target.name}",
            )
        row = self.found(source)
        origin = source.shown
        with LookupCatalog.for_tenant(self.tenant) as catalog, catalog.transaction():
            old = catalog.entry(target.name)
            if old is not None and old.derived_from != origin:
                raise exists(target, origin)
            changed = old is None or not old.same(row.value_json, row.tags, row.description)
            if changed:
                kept = catalog.put(target.name, row.value_json, row.tags, row.description, origin)
            else:
                kept = old
        report = {**entry_report(kept, target), "changed": changed}
        return Outcome(report=report, metrics={"changed": int(changed)})


class List(LookupHandler):
    """List the lookups by name: the tenant's, then, from a tenant, personal's (personal:NAME).

    Each with its tags, description and size; `get` gives its value."""

    name = "lookups.list"
    params_cls = ListParams
    tables = {"lookups": {**_LINE, "updated_at": str}}

    def on_handle(self, request: Request) -> Outcome:
        tag, warnings = request.params.tag, []
        rows = [
            line(r, personal) for personal, cat in self.readable(warnings) for r in cat.entries(tag)
        ]
        report, metrics = {"lookups": rows}, {"lookups": len(rows)}
        return Outcome(report=report, warnings=tuple(warnings), metrics=metrics)


class Search(LookupHandler):
    """Search the lookups' names, descriptions, tags and values for words, the best first.

    A word is found with or without its marks; what has the marks as you typed them comes first.
    Then the tenant's come, then, from a tenant, personal's. Each has a snippet that marks the
    matched words."""

    name = "lookups.search"
    params_cls = SearchParams
    tables = {"lookups": {**_LINE, "updated_at": str, "snippet": str}}

    def on_handle(self, request: Request) -> Outcome:
        p: SearchParams = request.params
        query, words = fts_query(p.text, SEARCH_EXAMPLE), search_words(p.text, SEARCH_EXAMPLE)
        check_limit(p.limit)
        typed = Typed(words)
        hits: list[tuple[bool, LookupRow, bool]] = []
        warnings: list[Issue] = []
        for personal, cat in self.readable(warnings):
            try:
                found = cat.matching(query, typed, p.limit)
            except HandlerError as exc:
                if not personal or exc.code != INDEX_STALE:
                    raise
                what = f"personal's lookups are left out: {exc.message}"
                warnings.append(Issue(exc.code, what, exc.hint))
                continue
            hits += [(hit.as_typed, hit.row, personal) for hit in found]
        hits.sort(key=lambda hit: not hit[0])
        rows = [
            {**line(row, personal), "snippet": around(row, words)}
            for _, row, personal in hits[: p.limit]
        ]
        report, metrics = {"lookups": rows}, {"lookups": len(rows)}
        return Outcome(report=report, warnings=tuple(warnings), metrics=metrics)


def around(row: LookupRow, words: list[str]) -> str:
    """The few words around those of `words` in the first of its texts that has one."""
    said = (row.description or "", " ".join(row.tags), row.value_json, row.name)
    return next(filter(None, (snippet_of(text, words) for text in said)), row.name)


class Remove(LookupHandler):
    """Remove a lookup; its report is what it held, a dry run's what there is of it."""

    name = "lookups.remove"
    asks_first = "The lookup is deleted, and toft keeps no copy of it."
    deletes_for_good = ()
    params_cls = RemoveParams
    safety_tier = "S1"
    history_keys = ("name", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        at = self.lookup(request.params.name)
        self.refuse_change(at)
        catalog = self.existing(personal=False)
        if catalog is None:
            raise not_found(at, [])
        with catalog, catalog.transaction():
            row = catalog.entry(at.name)
            if row is None:
                raise not_found(at, catalog.names())
            if request.params.dry_run:
                return Outcome(report={"dry_run": True, **what_it_has(row, at)})
            catalog.drop(at.name)
        return Outcome(report={"dry_run": False, **entry_report(row, at)})


def entry_report(row: LookupRow, at: LevelName) -> dict[str, Any]:
    """A lookup as `get` gives it, named as the call's level names it."""
    return {
        "name": at.shown,
        "value": row.value(),
        "tags": list(row.tags),
        "description": row.description,
        "updated_at": row.updated_at,
        "derived_from": row.derived_from,
    }


def what_it_has(row: LookupRow, at: LevelName) -> dict[str, Any]:
    """A lookup without its value: how many there are in it, and how large it is."""
    said = entry_report(row, at)
    value = said.pop("value")
    many = len(value) if isinstance(value, dict | list) else 1
    return {**said, "values": many, "bytes": row.bytes, "size": human_size(row.bytes)}


def line(row: LookupRow, personal: bool) -> dict[str, Any]:
    """A lookup as `list` and `search` give it: never its value, which may be 1 MiB."""
    return {
        "name": PREFIX + row.name if personal else row.name,
        "tags": list(row.tags),
        "description": row.description,
        "bytes": row.bytes,
        "size": human_size(row.bytes),
        "updated_at": row.updated_at,
    }


def not_copied(at: LevelName) -> HandlerError:
    """PERSONAL_NOT_COPIED: a run or a job's plan in a tenant asked for one of personal's
    lookups, and a tenant's runs use only its own (Copy to use)."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "PERSONAL_NOT_COPIED",
        f"a tenant's runs and jobs use only its own lookups, and `{at.shown}` is personal's",
        f"Copy it into this tenant, then ask for the copy: toft lookups copy {at.shown} "
        f"(here it is then `{at.name}`).",
    )


def exists(target: LevelName, origin: str) -> HandlerError:
    """LOOKUP_EXISTS: the copy's name is a lookup here that is no copy of `origin`."""
    return HandlerError(
        ErrorCategory.CONFLICT,
        "LOOKUP_EXISTS",
        f"there is a lookup `{target.name}` here already, and it is no copy of `{origin}`",
        f"Name the copy: toft lookups copy {origin} --to NAME; or remove this one first: "
        f"toft lookups remove {target.name}",
    )


def not_found(at: LevelName, names: list[str], theirs: bool = False) -> HandlerError:
    """LOOKUP_NOT_FOUND for `at`, with the closest of `names` (its level's), named as `at` is;
    with `theirs`, personal's of that very name."""
    shown = [PREFIX + n if at.personal else n for n in names]
    near = f"Did you mean `{PREFIX}{at.name}`?" if theirs else did_you_mean(at.shown, shown)
    where = "in personal" if at.personal else "here"
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "LOOKUP_NOT_FOUND",
        f"there is no lookup `{at.shown}` {where}",
        f"{near} List them: {LIST}".lstrip(),
    )


class Doctor(LookupHandler):
    """List what is out of step in the level's lookups, each with its fix; --repair fixes it.

    SEARCH_INDEX_STALE: the search index is missing, a trigger that keeps it in step is gone,
    it is damaged, or it holds other text than the lookups; repair makes it again from them.
    CATALOG_OUTDATED: from a tenant, personal's catalog is older than this toft, so list and
    search leave personal out; only a personal session brings it up to date. LEVEL_MISSING:
    personal's folder is gone, and only the owner can put it back."""

    name = "lookups.doctor"
    params_cls = DoctorParams
    changes_with = ("--repair",)
    history_keys = ("found",)

    def on_handle(self, request: Request) -> Outcome:
        p: DoctorParams = request.params
        if p.repair:
            refuse_changes(self.tenant, self.name)
        own = LookupCatalog.existing(self.tenant)
        findings = [*self.index_findings(own), *self.personal_findings()]
        report: dict[str, Any] = {"found": len(findings), "findings": [vars(f) for f in findings]}
        if not p.repair:
            return Outcome(report=report, warnings=tuple(f.issue() for f in findings))
        done = [repaired(own, f) for f in findings]
        errors = tuple(
            Issue(f.code, f"{f.what}: {e.message}", e.hint) for f, e in done if e is not None
        )
        report["repaired"] = [
            {"code": f.code, "outcome": "failed" if e else "fixed", "hint": e.hint if e else None}
            for f, e in done
        ]
        status = Status.PARTIAL if errors else Status.SUCCESS
        return Outcome(status, report, errors=errors)

    @staticmethod
    def index_findings(own: LookupCatalog | None) -> list[Finding]:
        if own is None:
            return []  # no lookup yet: nothing to index
        with own:
            problem = own.index_problem()
        if problem is None:
            return []
        what = f"{problem}: search may miss lookups, or fail; the lookups are whole"
        return [Finding(INDEX_STALE, what, REPAIR)]

    def personal_findings(self) -> list[Finding]:
        """From a tenant: personal's catalog, when it is older than this toft, or gone with
        personal's folder."""
        if not self.from_tenant:
            return []
        try:
            catalog = personal_catalog(LookupCatalog, UPGRADE)
        except HandlerError as exc:
            if exc.code == MISSING:
                what = f"a tenant leaves personal's lookups out: {exc.message}"
                return [Finding(MISSING, what, exc.hint or "")]
            if exc.code != OUTDATED:
                raise
            what = "personal's catalog is older than this toft: a tenant leaves its lookups out"
            return [Finding(OUTDATED, what, UPGRADE)]
        if catalog is not None:
            catalog.close()
        return []


@dataclass(frozen=True)
class Finding:
    """One thing out of step: its code, what is wrong, and the command that fixes it."""

    code: str
    what: str
    fix: str

    def issue(self) -> Issue:
        return Issue(self.code, self.what, self.fix)


def repaired(own: LookupCatalog | None, f: Finding) -> tuple[Finding, HandlerError | None]:
    """Fix `f`; the error it failed with, or None. A failure is its outcome, never the run's."""
    if f.code == OUTDATED:
        error = HandlerError(
            ErrorCategory.UNSUPPORTED,
            OUTDATED,
            "a tenant reads personal's catalog read-only, so it can't bring it up to date",
            f"Run {UPGRADE}: a personal session opens it to write.",
        )
        return f, error
    if f.code == MISSING:
        return f, HandlerError(ErrorCategory.NOT_FOUND, MISSING, "toft can't put it back", f.fix)
    assert own is not None  # an index finding is the level's own catalog's
    try:
        with own:
            own.rebuild_index()
    except HandlerError as exc:
        return f, exc
    return f, None


HANDLERS = (Set, Get, List, Search, Remove, Copy, Doctor)
