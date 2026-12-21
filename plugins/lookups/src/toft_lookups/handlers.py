"""The lookups operations. Every one runs in main, on the catalog of the call's level: the
tenant's, and, read from a tenant, personal's, opened read-only (`personal:NAME`). A read never
makes a catalog; the first `set` does. A plan reads a value for its job with
`planner.ask("lookups.get", name=...)`: the job's ticket carries the answer, and the runtime's
stand-in for `lookups.get` gives it from there. Ported from debox dc3289409f21,
`debox.registry.handlers` and `debox.registry.lookups`."""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Iterator
from typing import Any, cast

from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.personal import PERSONAL, personal_read_only
from toft.core.sizes import human_size
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Handler, Outcome, Request
from toft_lookups.catalog import LookupCatalog, LookupRow
from toft_lookups.params import ListParams, NameParams, SearchParams, SetParams
from toft_lookups.values import LIST, PREFIX, LookupName, decode, encode, lookup_name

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
        return self.tenant.name != PERSONAL

    def lookup(self, text: str) -> LookupName:
        return lookup_name(text, from_tenant=self.from_tenant)

    def refuse_change(self, at: LookupName) -> None:
        """PERSONAL_READ_ONLY for a change to one of personal's lookups, read from a tenant."""
        if at.personal:
            raise personal_read_only(PERSONAL, self.name)

    def existing(self, personal: bool) -> LookupCatalog | None:
        """The call's own catalog, or personal's read-only when `personal`; None when that
        level has no lookup yet."""
        if not personal:
            return LookupCatalog.existing(self.tenant)
        return LookupCatalog.existing(TenantContext.at(toft_home(), PERSONAL, read_only=True))

    def readable(self) -> Iterator[tuple[bool, LookupCatalog]]:
        """Each catalog a list or a search reads, opened, with whether it is personal's read
        from a tenant: the call's own, then, from a tenant, personal's."""
        for personal in (False, True) if self.from_tenant else (False,):
            catalog = self.existing(personal)
            if catalog is not None:
                with catalog:
                    yield personal, catalog

    def found(self, at: LookupName) -> LookupRow:
        """The lookup `at` names; LOOKUP_NOT_FOUND, with the closest names, when there is none."""
        catalog = self.existing(at.personal)
        if catalog is None:
            raise not_found(at, [])
        with catalog:
            row = catalog.entry(at.name)
            if row is None:
                raise not_found(at, catalog.names())
            return row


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
        tag = request.params.tag
        rows = [line(r, personal) for personal, cat in self.readable() for r in cat.entries(tag)]
        return Outcome(report={"lookups": rows}, metrics={"lookups": len(rows)})


class Search(LookupHandler):
    """Search the lookups' names, descriptions, tags and values for words, the best first.

    The tenant's come first, then, from a tenant, personal's. Each has a snippet that marks
    the matched words."""

    name = "lookups.search"
    params_cls = SearchParams
    tables = {"lookups": {**_LINE, "updated_at": str, "snippet": str}}

    def on_handle(self, request: Request) -> Outcome:
        p: SearchParams = request.params
        query = fts_query(p.text)
        if p.limit < 1:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "limit must be 1 or more",
                "Pass --limit 1 or more (default 20).",
            )
        rows: list[dict[str, Any]] = []
        for personal, cat in self.readable():
            if len(rows) < p.limit:
                hits = cat.matching(query, p.limit - len(rows))
                rows += [{**line(h.row, personal), "snippet": h.snippet} for h in hits]
        return Outcome(report={"lookups": rows}, metrics={"lookups": len(rows)})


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


def not_found(at: LookupName, names: list[str]) -> HandlerError:
    """LOOKUP_NOT_FOUND for `at`, with the closest of `names` (its level's), named as `at` is."""
    shown = [PREFIX + n if at.personal else n for n in names]
    near = did_you_mean(at.shown, shown)
    where = "in personal" if at.personal else "here"
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "LOOKUP_NOT_FOUND",
        f"there is no lookup `{at.shown}` {where}",
        f"{near} List them: {LIST}".lstrip(),
    )


def fts_query(text: str) -> str:
    """`text` as an FTS5 query that holds no syntax: each word a quoted phrase with its `"`
    doubled, so `ORA-01031`, `NEAR`, `a*` and a lone `"` are plain words, and every word must
    match. A character that shows nothing separates words. INVALID_PARAMS when no word is left.
    Ported from debox dc3289409f21, `debox.state.sqlite.fts_query`."""
    shown = "".join(c if c.isprintable() else " " for c in unicodedata.normalize("NFC", text))
    words = shown.split()
    if not words:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "there is no text to search for",
            f"Pass the words: {SEARCH_EXAMPLE}",
        )
    return " AND ".join('"' + word.replace('"', '""') + '"' for word in words)


HANDLERS = (Set, Get, List, Search, Remove)
