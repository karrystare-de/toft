"""The lookups operations. Every one runs in main, on the catalog of the call's level: the
tenant's, and, read from a tenant, personal's, opened read-only (`personal:NAME`). A read never
makes a catalog; the first `set` does. A plan reads a value for its job with
`planner.ask("lookups.get", name=...)`: the job's ticket carries the answer, and the runtime's
stand-in for `lookups.get` gives it from there. Ported from debox dc3289409f21,
`debox.registry.handlers` and `debox.registry.lookups`."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, cast

from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.personal import (
    OUTDATED,
    PREFIX,
    from_tenant,
    personal_catalog,
    personal_read_only,
    refuse_change,
)
from toft.core.search import INDEX_STALE, check_limit, fts_query
from toft.core.sizes import human_size
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, Outcome, Request, tenant_archived
from toft_lookups.catalog import REPAIR, UPGRADE, LookupCatalog, LookupRow
from toft_lookups.params import DoctorParams, ListParams, NameParams, SearchParams, SetParams
from toft_lookups.values import LIST, LookupName, decode, encode, lookup_name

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

    def lookup(self, text: str) -> LookupName:
        return lookup_name(text, from_tenant=self.from_tenant)

    def refuse_change(self, at: LookupName) -> None:
        """PERSONAL_READ_ONLY for a change to one of personal's lookups, read from a tenant."""
        refuse_change(at.personal, self.name)

    def existing(self, personal: bool) -> LookupCatalog | None:
        """The call's own catalog, or personal's, opened read-only, when `personal`; None
        when that level has no lookup yet. CATALOG_OUTDATED, with the command that brings it
        up to date, when personal's is older than this toft."""
        if personal:
            return personal_catalog(LookupCatalog, UPGRADE)
        return LookupCatalog.existing(self.tenant)

    def readable(self, warnings: list[Issue]) -> Iterator[tuple[bool, LookupCatalog]]:
        """Each catalog a list or a search reads, opened, with whether it is personal's read
        from a tenant: the call's own, then, from a tenant, personal's. An outdated personal
        is left out, with a warning in `warnings` that says how to bring it in."""
        for personal in (False, True) if self.from_tenant else (False,):
            try:
                catalog = self.existing(personal)
            except HandlerError as exc:
                if not personal or exc.code != OUTDATED:
                    raise
                what = f"personal's lookups are left out: {exc.message}"
                warnings.append(Issue(exc.code, what, exc.hint))
                continue
            if catalog is not None:
                with catalog:
                    yield personal, catalog

    def found(self, at: LookupName) -> LookupRow:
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

    def personal_has(self, at: LookupName) -> bool:
        """Whether `at`, the call's own and missing, is a name personal has, read from a
        tenant; never when personal's catalog is outdated, which the hint can't read."""
        if at.personal or not self.from_tenant:
            return False
        try:
            catalog = personal_catalog(LookupCatalog, UPGRADE)
        except HandlerError as exc:
            if exc.code != OUTDATED:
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
    params_cls = SetParams
    safety_tier = "S1"
    history_keys = ("name", "changed")

    def on_handle(self, request: Request) -> Outcome:
        p: SetParams = request.params
        at = self.lookup(p.name)
        self.refuse_change(at)
        value = encode(self.data(p))
        tags = None if p.tags is None else json.dumps(sorted(set(p.tags)), ensure_ascii=False)
        with LookupCatalog.for_tenant(self.tenant) as catalog, catalog.transaction():
            old = catalog.entry(at.name)
            if tags is None:
                tags = old.tags if old is not None else "[]"
            description = p.description
            if description is None and old is not None:
                description = old.description
            changed = old is None or not old.same(value, tags, description)
            row = catalog.put(at.name, value, tags, description) if changed else old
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
        return Outcome(report=entry_report(self.found(at), at))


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

    The tenant's come first, then, from a tenant, personal's. Each has a snippet that marks
    the matched words."""

    name = "lookups.search"
    params_cls = SearchParams
    tables = {"lookups": {**_LINE, "updated_at": str, "snippet": str}}

    def on_handle(self, request: Request) -> Outcome:
        p: SearchParams = request.params
        query = fts_query(p.text, SEARCH_EXAMPLE)
        check_limit(p.limit)
        rows: list[dict[str, Any]] = []
        warnings: list[Issue] = []
        for personal, cat in self.readable(warnings):
            if len(rows) < p.limit:
                hits = cat.matching(query, p.limit - len(rows))
                rows += [{**line(h.row, personal), "snippet": h.snippet} for h in hits]
        report, metrics = {"lookups": rows}, {"lookups": len(rows)}
        return Outcome(report=report, warnings=tuple(warnings), metrics=metrics)


class Remove(LookupHandler):
    """Remove a lookup; its report is what it held."""

    name = "lookups.remove"
    params_cls = NameParams
    safety_tier = "S1"
    history_keys = ("name",)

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
            catalog.drop(at.name)
        return Outcome(report=entry_report(row, at))


def entry_report(row: LookupRow, at: LookupName) -> dict[str, Any]:
    """A lookup as `get` gives it, named as the call's level names it."""
    return {
        "name": at.shown,
        "value": row.data(),
        "tags": row.tag_list(),
        "description": row.description,
        "updated_at": row.updated_at,
    }


def line(row: LookupRow, personal: bool) -> dict[str, Any]:
    """A lookup as `list` and `search` give it: never its value, which may be 1 MiB."""
    return {
        "name": PREFIX + row.name if personal else row.name,
        "tags": row.tag_list(),
        "description": row.description,
        "bytes": row.bytes,
        "size": human_size(row.bytes),
        "updated_at": row.updated_at,
    }


def not_found(at: LookupName, names: list[str], theirs: bool = False) -> HandlerError:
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
    search leave personal out; only a personal session brings it up to date."""

    name = "lookups.doctor"
    params_cls = DoctorParams
    history_keys = ("found",)

    def on_handle(self, request: Request) -> Outcome:
        p: DoctorParams = request.params
        if p.repair:
            refuse_repair(self.tenant, self.name)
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
        """From a tenant: personal's catalog, when it is older than this toft."""
        if not self.from_tenant:
            return []
        try:
            catalog = personal_catalog(LookupCatalog, UPGRADE)
        except HandlerError as exc:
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


def refuse_repair(tenant: TenantContext, operation: str) -> None:
    """Refuse `--repair` where the Dispatcher refuses any change: on personal read from a
    tenant (PERSONAL_READ_ONLY) and in an archived tenant (TENANT_ARCHIVED)."""
    if tenant.read_only:
        raise personal_read_only(tenant.name, operation)
    if tenant.archived:
        raise tenant_archived(tenant.name, operation)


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
    assert own is not None  # an index finding is the level's own catalog's
    try:
        with own:
            own.rebuild_index()
    except HandlerError as exc:
        return f, exc
    return f, None


HANDLERS = (Set, Get, List, Search, Remove, Doctor)
