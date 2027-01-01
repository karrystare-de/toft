"""Shell completion: `toft completion SHELL` prints a script that calls the hidden
`toft _complete WORDS...` (the words after `toft`, the last one being completed). Names come
from the operation each `complete` type's module lists them with (`ModuleSpec.names`),
dispatched with no run recorded. A name list that cannot run (no tenant, say) offers no
names."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.api import command_groups
from toft.cli.commands import BESIDE, SHORT, TOP_COMMANDS, short_for, top_command
from toft.cli.flags import (
    GLOBALS,
    PASS_ON,
    TOP_FLAGS,
    by_flags,
    flag,
    is_bool,
    operation_flags,
)
from toft.cli.runners import Runner
from toft.contracts import ExecutionResult
from toft.core.errors import HandlerError
from toft.core.params import AskedBy, FieldInfo, describe, list_type
from toft.core.personal import PREFIX
from toft.dispatch import OPERATION_NAMES, SHORTCUT_WORDS, ModuleSpec, NameSource, OperationInfo
from toft.session import Session, TenantCommands, filling, shortcuts_of


@dataclass
class LazyRunner:
    """A runner for name lists: `given` (the caller's, which the caller closes), else one
    `open` makes on first use, which `close()` closes; with neither, none."""

    open: Callable[[], Runner] | None = None
    given: Runner | None = None
    _opened: Runner | None = field(default=None, init=False, repr=False)

    def get(self) -> Runner | None:
        if self.given is not None:
            return self.given
        if self._opened is None and self.open is not None:
            self._opened = self.open()
        return self._opened

    def close(self) -> None:
        opened, self._opened = self._opened, None
        if opened is not None:
            opened.close()


class NameFinder:
    """The names of each `complete` type, from the operation its module lists them with
    (`ModuleSpec.names`): a list that needs a tenant runs on `in_tenant`, one that needs none
    on `tenantless` (the tenant commands' runner, by default). A name list that fails gives
    no names: a prompt or Tab offers none. `shortcuts` are the shortcut words `specs` fill."""

    def __init__(
        self,
        specs: Iterable[ModuleSpec],
        ops: Iterable[OperationInfo],
        *,
        in_tenant: LazyRunner,
        tenantless: LazyRunner | None = None,
    ) -> None:
        specs = tuple(specs)
        self._sources: dict[str, NameSource] = {k: n for s in specs for k, n in s.names.items()}
        self._needs_tenant = {o.name: o.needs_tenant for o in ops}
        self._in_tenant = in_tenant
        self._tenantless = tenantless or LazyRunner(lambda: TenantCommands(specs=specs))
        self.shortcuts = shortcuts_of(specs)
        self.beside_at_tab: dict[str, str] = {}  # of the names that Tab was offered last

    def names(
        self, kind: str | None, known: Mapping[str, object] | None = None, typed: str = ""
    ) -> list[str]:
        """The names of type `kind`; `known` holds the values already given for the command
        being completed, which a name list may need (`NameSource.given`), and `typed` the
        start of the name, for a list that takes it. An operation's name (explain's
        OPERATION) is one of the operations the CLI knows."""
        if kind == OPERATION_NAMES:
            return sorted(self._needs_tenant)
        return self._listed(kind, known or {}, typed) or []

    def none_of(self, kind: str | None, known: Mapping[str, object]) -> str | None:
        """What there is none of here, as a question says it, once the list of `kind` was read and
        is empty; None when there are some, or it can't be said."""
        said = self._sources[kind].said if kind in self._sources else None
        if kind is None or said is None or self._listed(kind, known) != []:
            return None
        return said or kind.replace("_", " ")

    def at_tab(
        self, kind: str | None, known: Mapping[str, object] | None = None, typed: str = ""
    ) -> dict[str, str]:
        """The names of type `kind` as Tab offers them, each with what stands beside it, which most
        shells have no place for: so where the call takes a title too, that is offered and no id,
        unless the title is another's as well (`NameSource.titled`)."""
        source = self._sources.get(kind) if kind else None
        if source is None or source.beside is None:
            return dict.fromkeys(self.names(kind, known, typed), "")
        beside = self._beside(source, self._rows(source, known or {}, typed) or [])
        if source.titled is not None and beside:
            have = Counter(title.casefold() for title in beside.values())
            have.update(name.casefold() for one in source.titled for name in self.names(one))
            alone = {id_: title for id_, title in beside.items() if have[title.casefold()] == 1}
            beside = {alone.get(id_, id_): "" if id_ in alone else of for id_, of in beside.items()}
        return dict(sorted(beside.items()))

    def _listed(
        self, kind: str | None, known: Mapping[str, object], typed: str = ""
    ) -> list[str] | None:
        """The names that the list of `kind` has; None when it can't be read."""
        source = self._sources.get(kind) if kind else None
        rows = self._rows(source, known, typed) if source is not None else None
        if source is None or rows is None:
            return None
        # each once: a plugin has a row per feature
        found = {f"{r[source.field]}{source.suffix}" for r in rows}
        # revision 10 comes after 9, so that each is at its own place in a question
        return sorted(found, key=int if all(map(str.isdecimal, found)) else None)

    def _rows(
        self, source: NameSource, known: Mapping[str, object], typed: str
    ) -> list[Mapping[str, Any]] | None:
        """The records of `source` that have a name to offer; None when they can't be read."""
        if source is None or any(not isinstance(known.get(name), str) for name in source.given):
            return None
        params = {**source.params, **{name: known[name] for name in source.given}}
        params |= {name: known[name] for name in source.maybe if isinstance(known.get(name), str)}
        if source.typed is not None:
            params[source.typed] = typed
        records = self._records(source.operation, params, source.key)
        if records is None:
            return None
        return [
            r
            for r in records
            if r.get(source.field) is not None
            and all(r.get(k) == v for k, v in source.where.items())
            and not (source.own and str(r[source.field]).startswith(PREFIX))
        ]

    def _records(
        self, operation: str, params: Mapping[str, Any], key: str
    ) -> list[Mapping[str, Any]] | None:
        """The records that a list gives, None when it fails."""
        needs_tenant = self._needs_tenant.get(operation, True)
        try:
            runner = (self._in_tenant if needs_tenant else self._tenantless).get()
            result = runner.dispatch(operation, **params) if runner is not None else None
        except HandlerError:  # no tenant to list them in, say
            return None
        if result is None or not result.ok:
            return None
        return [one for one in result.report.get(key) or [] if isinstance(one, Mapping)]

    def asked(self, by: AskedBy, given: Mapping[str, Any]) -> ExecutionResult | None:
        """What a terminal asks for, as the read `by` says for a call with `given`, or its refusal;
        None when there is no tenant to ask it in."""
        try:
            runner = self._in_tenant.get()
            return runner.dispatch(by.operation, **given) if runner is not None else None
        except HandlerError:
            return None

    def beside(self, kind: str | None) -> dict[str, str]:
        """What a question says beside a name of type `kind`: what its list has for that
        (`NameSource.beside`), and of a profile its environment, as the call may read production
        with it."""
        source = self._sources.get(kind) if kind else None
        if source is not None and source.beside is not None:
            return self._beside(source, self._records(source.operation, source.params, source.key))
        if kind != "profile":
            return {}
        rows = self._records("vault.list", {}, "profiles") or []
        return {row["name"]: row["environment"] for row in rows if row.get("environment")}

    def _beside(self, source: NameSource, rows: list[Mapping[str, Any]] | None) -> dict[str, str]:
        """What stands beside the name of each of `rows`: what `source` has for that, and what the
        artifact is called that it was done to."""
        ids = [one for r in rows or () if source.of and (one := r.get(source.of))]
        named = self._records("artifacts.named", {"ids": ids}, "artifacts") if ids else None
        names = {one["id"]: one["name"] for one in named or () if one["name"]}

        def said(row: Mapping[str, Any]) -> str:
            name = names.get(row.get(source.of or ""))
            return f"{row[source.beside or '']}" + (f": {name}" if name else "")

        return {str(r[source.field]): said(r) for r in rows or ()}

    def operation_of(self, f: FieldInfo, named: str) -> str | None:
        """The operation of the call that `named` (a run, a preset) kept, for the params of a
        `kept_by` field; None when it can't be made again."""
        try:
            runner = self._in_tenant.get()
            if runner is None:
                return None
            found = runner.dispatch(f.kept_by or "", **{f.params_of or "": named})
        except HandlerError:  # no tenant to look in, say
            return None
        return found.report["operation"] if found.ok else None

    def close(self) -> None:
        """Close the runners it opened itself."""
        self._in_tenant.close()
        self._tenantless.close()


def values(
    f: FieldInfo,
    finder: NameFinder | None,
    known: Mapping[str, object] | None = None,
    typed: str = "",
) -> list[str]:
    """What a field takes, to list: a Literal's choices, else the known names of its type
    (`known`: the values given so far, which some name lists need; `typed`: the start of the
    value, for a list that takes it)."""
    if f.choices:
        return [str(c) for c in f.choices]
    return finder.names(f.listed, known, typed) if finder is not None else []


def _completions(
    f: FieldInfo, finder: NameFinder, known: Mapping[str, str], typed: str
) -> list[str]:
    """Values to offer on Tab: choices, known names and the shortcut words filled for them."""
    filled = [w for w in SHORTCUT_WORDS if filling(finder.shortcuts, w, f.complete)]
    if f.choices:
        return [*values(f, finder), *filled]
    offered = finder.at_tab(f.listed, known, typed)
    finder.beside_at_tab.update(offered)
    return [*offered, *filled]


def candidates(words: list[str], ops: list[OperationInfo], finder: NameFinder) -> list[str]:
    """What Tab offers for the last of `words`. A name list that cannot run offers no names;
    anything else is a bug, which `toft _complete` reports in one quiet line."""
    cur = words[-1] if words else ""
    if cur.startswith("--") and "=" in cur:
        name, _, part = cur.partition("=")
        return [f"{name}={c}" for c in candidates([*words[:-1], name, part], ops, finder)]
    offered, of = _candidates(words, ops, finder), finder.beside_at_tab
    # an id is offered by the start of what it is of, too
    return [c for c in offered if c.startswith(cur) or of.get(c, "").startswith(cur)]


def typed_tenant(words: list[str]) -> str | None:
    """The `--tenant` typed among `words` (its last), for the session names are read in."""
    found = None
    for before, word in zip(words, words[1:], strict=False):
        if before == "--tenant":
            found = word
    return found


def _candidates(words: list[str], ops: list[OperationInfo], finder: NameFinder) -> list[str]:
    *done, cur = words or [""]
    prev = done[-1] if done else None
    takes_value = {g.spelled: g for g in GLOBALS if g.takes_value}
    switches = {g.spelled for g in GLOBALS if not g.takes_value}
    if prev in takes_value:
        return finder.names(takes_value[prev].complete)
    rest, skip = [], False
    for w in done:
        if skip:
            skip = False
        elif w in takes_value:
            skip = True
        elif w not in switches:
            rest.append(w)
    tree = command_groups(ops)
    if not rest:
        return [*sorted(tree), *(c.name for c in TOP_COMMANDS), *SHORT, *TOP_FLAGS]
    if (command := top_command(rest[0])) is not None:
        return command.offered(rest[1:])
    if (short := short_for(rest[0], ops)) is not None:
        beside = BESIDE.get(rest[0])
        if beside is not None and (names := beside.offered(prev)):
            return names
        offered = _for_operation(short, rest[1:], cur, prev, ops, finder, own=True)
        return [*offered, *beside.FLAGS] if beside is not None and cur.startswith("-") else offered
    if rest[0] not in tree:
        return []
    if len(rest) == 1:  # `fetch-many` is an alias of `fetch_many`: offered once a dash is typed
        names = tree[rest[0]]
        return sorted(n.replace("_", "-") for n in names) if "-" in cur else sorted(names)
    info = tree[rest[0]].get(rest[1].replace("-", "_"))
    if info is None:
        return []
    return _for_operation(info, rest[2:], cur, prev, ops, finder, own=True)


def _for_operation(
    info: OperationInfo,
    after: list[str],
    cur: str,
    prev: str | None,
    ops: list[OperationInfo],
    finder: NameFinder,
    *,
    again: bool = False,
    own: bool = False,
) -> list[str]:
    """What Tab offers for `cur` in operation `info`'s command, `after` being the words
    typed after its name (the global flags left out). After a `params_of` field's operation
    (explain's OPERATION), the words are that operation's: its flags and its values. `again`:
    they are those of a kept call, where each positional word has a flag too. `own`: it is that
    operation's own command."""
    fields = describe(info.params_cls)
    nests = {f.params_of: f for f in fields if f.params_of}
    flags = by_flags(fields) if again else fields
    valued = {flag(f): f for f in flags if not f.positional and not is_bool(f)}
    positional = [f for f in fields if f.positional]
    used, flag_of = 0, None
    listed: list[str] = []  # the words a list positional took: not offered again
    known: dict[str, str] = {}  # the values typed so far, by field
    for i, w in enumerate(after):
        if w == PASS_ON:
            return []  # every word from here on is the tool's, as typed
        if flag_of is not None:
            known[flag_of.name], flag_of = w, None
        elif w.startswith("-"):
            flag_of = valued.get(w)
        elif used < len(positional):
            if list_type(positional[used].type) is None:  # a list takes every word after it
                field_ = positional[used]
                known[field_.name] = w
                used += 1
                holds = nests.get(field_.name)
                if holds is None:
                    continue
                named = finder.operation_of(holds, w) if holds.kept_by else w
                target = next((o for o in ops if o.name == named), None)
                if target is not None:  # the rest is its own, and the switches it lacks
                    kept = holds.kept_by is not None
                    of_target = _for_operation(
                        target, after[i + 1 :], cur, prev, ops, finder, again=kept
                    )
                    if not kept or not cur.startswith("-") or PASS_ON in after[i + 1 :]:
                        return of_target
                    mine = [flag(f) for f in fields if is_bool(f)]
                    return [*of_target, *(m for m in mine if m not in of_target)]
            else:
                listed.append(w)
    if prev in valued:
        return _completions(valued[prev], finder, known, cur)
    if cur.startswith("-"):  # before `--`, an option is toft's
        return operation_flags(info, flags, own=own)
    if used == len(positional) or positional[used].rest:
        return []  # a word passed on is the tool's
    return [c for c in _completions(positional[used], finder, known, cur) if c not in listed]


def complete(
    words: list[str], ops: list[OperationInfo], specs: Sequence[ModuleSpec]
) -> dict[str, str]:
    """`toft _complete WORDS...`: the candidates, each with what an id is of, or "". They are read
    in a session that records no run and no record of itself, opened only when a name list needs a
    tenant. `ops` are the operations of the modules `specs`."""
    tenant = typed_tenant(words)
    session = LazyRunner(lambda: Session(tenant, record=False, runs=False, specs=specs))
    finder = NameFinder(specs, ops, in_tenant=session)
    try:
        return {c: finder.beside_at_tab.get(c, "") for c in candidates(words, ops, finder)}
    finally:
        finder.close()
