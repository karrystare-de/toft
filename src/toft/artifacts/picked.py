"""Whether a filter in the address of a page can be picked, as it says what is there: a status of
the list, a tag that the level has, a module that it has runs of
(`toft.artifacts.addresses.FILTERS`).

An address is typed as easily as it is made by a click, and what somebody typed is kept nowhere. So
a page that is opened or pinned is kept without each filter that there is nothing of. What can't be
told now, as of personal while it can't be read, is not kept either: the page is kept again the next
time."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import cached_property

from toft.artifacts.addresses import FILTERS, Address, Names, Values
from toft.artifacts.base import lister
from toft.artifacts.catalog import Filter
from toft.artifacts.fields import name_key
from toft.artifacts.filters import known_types
from toft.artifacts.levels import Levels
from toft.core.ages import parse_moment
from toft.core.errors import HandlerError
from toft.dispatch import HandlerContext

_KINDS = "document_kind"  # as Tab offers them: of a kind there need be no document yet


class Picked:
    """What there is of each that a filter names, in the levels that the call reads; each list is
    asked for once, however many pages have it."""

    def __init__(self, context: HandlerContext, levels: Levels) -> None:
        self._context = context
        self._levels = levels
        self._listed: dict[str, frozenset[str]] = {}

    def only(self, address: Address) -> Address:
        """The address without what can't be picked. Of a filter with several values the others
        stay."""
        filters: dict[str, str] = {}
        for name, value in address.filters.items():
            takes = FILTERS[address.at][name]
            there = [one for one in value.split(",") if self._is_one(one, takes)]
            if there:
                filters[name] = ",".join(there)
        return replace(address, filters=filters)

    def _is_one(self, value: str, takes: Values) -> bool:
        return any(
            self._is_there(one, value) if isinstance(one, Names) else value == one for one in takes
        )

    def _is_there(self, of: Names, value: str) -> bool:
        look = self._looks.get(of)
        return value in self._names(of.value) if look is None else look(value)

    @cached_property
    def _looks(self) -> dict[Names, Callable[[str], bool]]:
        """How each is looked for that no list has all of."""
        return {
            Names.TAG: lambda tag: self._has(Filter(status=None, tags=(tag,))),
            Names.TYPE: known_types(self._context.dispatcher).__contains__,
            Names.KIND: self._is_kind,
            Names.PROJECT: self._is_project,
            Names.INITIATIVE: lambda ref: self._is_artifact(ref, "initiative"),
            Names.ARTIFACT: self._is_artifact,
            Names.DOCTOR: self._has_doctor,
            Names.MOMENT: _is_moment,
        }

    def _has(self, narrow: Filter) -> bool:
        return any(at.catalog.count(narrow) for at in self._levels.readable())

    def _is_kind(self, kind: str) -> bool:
        return self._has(Filter(status=None, kind=kind.casefold())) or kind in self._names(_KINDS)

    def _is_project(self, name: str) -> bool:
        at = self._levels.where(name)
        return at.catalog is not None and bool(at.catalog.named(name_key(at.key), "project"))

    def _is_artifact(self, ref: str, type_: str | None = None) -> bool:
        found = self._levels.find(ref)  # by its id alone
        return found is not None and type_ in (None, found.row.type)

    def _has_doctor(self, module: str) -> bool:
        of = (one.name for spec in self._context.dispatcher.modules() for one in spec.handlers)
        return f"{module}.doctor" in of

    def _names(self, complete: str) -> frozenset[str]:
        """The names that Tab offers for a field of that type; none while its module can't say."""
        if complete not in self._listed:
            holder = lister(self._context.dispatcher, complete)
            rows = []
            if holder is not None:
                source = holder.names[complete]
                said = self._context.dispatch(source.operation, check=False, **source.params)
                rows = said.report[source.key] if said.ok else []
                rows = [r[source.field] for r in rows if source.where.items() <= r.items()]
            self._listed[complete] = frozenset(map(str, rows))
        return self._listed[complete]


def _is_moment(text: str) -> bool:
    try:
        parse_moment(text, "before")
    except HandlerError:
        return False
    return True
