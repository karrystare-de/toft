"""The Python facade: one `Facade` per command group, whose methods have real keyword-only
signatures and the fields' help as their docstring, and the results they return (`Item`,
`Rows`) or raise (`OperationError`). A session (`toft.session`) builds its facades here, and
the CLI groups its commands and prints its tables with the same functions; see README.md."""

from __future__ import annotations

import inspect
import keyword
import sys
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from toft.api.cursor import Cursor, CursorSteps
from toft.api.errors import OperationError, raise_or_warn
from toft.api.rows import (
    SNIPPET,
    Columns,
    Item,
    Previewed,
    Rows,
    around_hit,
    cell,
    columns,
    heading,
    is_records,
    is_table,
    show_tables,
    table_html,
    table_rows,
    table_text,
    text_table,
    visible,
)
from toft.contracts import ExecutionResult
from toft.core.errors import HandlerError, with_names
from toft.core.params import describe, help_lines, parameters
from toft.dispatch import OperationInfo, Returns, moved_hint
from toft.dispatch.fetch import WRITE_TO

SQL = "sql"  # the param that holds it, of each operation that takes a query

if TYPE_CHECKING:
    import pyarrow

    from toft.core.config import ModuleConfig

__all__ = [
    "Cursor",
    "CursorSteps",
    "Facade",
    "Item",
    "OperationError",
    "Previewed",
    "Rows",
    "SNIPPET",
    "around_hit",
    "cell",
    "columns",
    "command_groups",
    "facade_method",
    "facade_result",
    "heading",
    "is_records",
    "is_table",
    "method_name",
    "raise_or_warn",
    "show_tables",
    "table_html",
    "table_rows",
    "table_text",
    "text_table",
    "visible",
    "wrap",
]

type Run = Callable[..., Any]  # run(operation, **params): what a facade method calls


def wrap(
    result: ExecutionResult, tables: Mapping[str, Mapping[str, type]] | None = None
) -> Item | Rows:
    """A report that is one list of records becomes `Rows`; any other an `Item`, whose
    lists of records that `tables` declares are `Rows` too. A declared table's columns have
    the types it gives (`Handler.tables`). The keys an executor added to say how it ran the
    call (`result.executor_keys`) do not count: they stay in `rows.result.report`."""
    tables = tables or {}
    shape = result.own_report()
    if is_table(shape):
        ((key, only),) = shape.items()
        return Rows(only, result, tables.get(key))
    return Item(result.report, result, tables)


def facade_result(
    result: ExecutionResult, info: OperationInfo | None, steps: CursorSteps
) -> Item | Rows | Cursor | pyarrow.Table:
    """What a facade returns for `result`, by what its operation returns (`info.returns`):
    a fetch's table itself, a `Cursor` for a call that opens one (its steps go through
    `steps`), a `Previewed` for a report with a preview, else the report as `Item` or `Rows`
    (`wrap`)."""
    returns = info.returns if info is not None else Returns.REPORT
    if returns is Returns.CURSOR:
        return Cursor(steps, result)
    if returns is Returns.VALUE and result.value is not None:  # fetch_all(to=): the report
        return result.value
    if returns is Returns.PREVIEW:
        return Previewed(result.report, result, result.value)
    return wrap(result, info.tables if info is not None else None)


def method_name(operation: str) -> str:
    """A facade's method for `operation`: its name after the group, with a trailing underscore
    when that is a Python keyword (`vault.import` is `s.vault.import_`; the CLI keeps
    `import`)."""
    suffix = operation.partition(".")[2]
    return f"{suffix}_" if keyword.iskeyword(suffix) else suffix


def command_groups(
    ops: Iterable[OperationInfo], *, needs_tenant: bool | None = None
) -> dict[str, dict[str, OperationInfo]]:
    """The operations a person calls (neither hidden nor child-only) by command group (the
    name before the dot), each by its name after the dot: the CLI's commands. With
    `needs_tenant`, only the operations that need a tenant (True: a session's facades) or
    run without one (False: the tenant commands, the CLI's alone)."""
    groups: dict[str, dict[str, OperationInfo]] = {}
    for o in ops:
        if o.hidden or o.child_only:
            continue
        if needs_tenant is not None and o.needs_tenant != needs_tenant:
            continue
        group, _, name = o.name.partition(".")
        groups.setdefault(group, {})[name] = o
    return groups


def facade_method(info: OperationInfo, run: Run) -> Callable[..., Any]:
    """The method that runs `info`'s operation: `run(operation, **params)`. Its signature is
    the params' public fields, keyword-only, with their types and defaults, then `value` for
    an operation that needs one (`value_required`); its docstring is the operation's help and
    each field's."""
    fields = describe(info.params_cls)
    operation = info.name

    def method(*given: Any, **params: Any) -> Any:
        if given:
            raise TypeError(_by_name(method, given, params))
        return run(operation, **params)

    signature, lines = parameters(fields), help_lines(fields)
    if info.value_required:
        only = inspect.Parameter.KEYWORD_ONLY
        signature.append(inspect.Parameter("value", only, annotation=Any))
        lines.append("    value: The data it takes (a pyarrow.Table for a write).")
    method.__name__ = method.__qualname__ = method_name(operation)
    writes = info.returns is Returns.VALUE and any(f.name == WRITE_TO for f in fields)
    method.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        signature, return_annotation=_returns(info, writes)
    )
    head = _head(info)
    if writes:  # fetch_all(to=): what facade_result gives back for each
        head += (
            "\n\nReturns the rows (a pyarrow.Table); with `to`, the write's report (an Item) "
            "instead, as the rows went to the table."
        )
    method.__doc__ = head + ("\n\nParameters:\n" + "\n".join(lines) if lines else "")
    return method


def _by_name(method: Callable[..., Any], given: Sequence[Any], named: Mapping[str, Any]) -> str:
    """What to type instead of the values `given` without a name, beside the `named` ones: the
    command line takes some so, and Python's own words name none. They are the params that are
    needed, then the others, in their order; a text with a blank in it is the SQL of a method that
    takes one. A value is never repeated: it may be a secret."""
    takes = inspect.signature(method).parameters.values()
    if not takes:
        return f"{method.__name__}() takes no values"
    needed = [p.name for p in takes if p.default is inspect.Parameter.empty]
    left = [p for p in dict.fromkeys([*needed, *(p.name for p in takes)]) if p not in named]
    meant = []
    for value in given[: len(left)]:
        is_sql = SQL in left and isinstance(value, str) and len(value.split()) > 1
        meant.append(left.pop(left.index(SQL) if is_sql else 0))
    shown = ", ".join(f"{name}=..." for name in (*meant, *(n for n in named if n not in meant)))
    return (
        f"{method.__name__}() takes its values by name: {method.__name__}({shown}). "
        f"help({method.__name__}) says what each is"
    )


def _returns(info: OperationInfo, writes: bool) -> Any:
    """What a facade method's signature says it returns: one fetch verb that can write its
    rows (`writes`, fetch_all's `to`) says both, as a generated method has no overloads."""
    if info.returns is Returns.CURSOR:
        return Cursor
    if info.returns is Returns.VALUE:  # named, not imported: pyarrow loads with the first fetch
        return "pyarrow.Table | Item" if writes else "pyarrow.Table"
    if info.returns is Returns.PREVIEW:
        return Previewed
    return Item | Rows


def _head(info: OperationInfo) -> str:
    return info.help or info.name


class LateMethod:
    """The method of an operation with late params (a kit's, which its script holds): calling
    it, Tab and the group's repr read none of them; its signature and docstring (`?`) do. Ones
    that can't be read say why there, and the call says it too."""

    def __init__(self, info: OperationInfo, run: Run) -> None:
        self._info, self._run = info, run
        self.__name__ = self.__qualname__ = method_name(info.name)

    def __call__(self, **params: Any) -> Any:
        return self._run(self._info.name, **params)

    def __repr__(self) -> str:
        return f"<{self._info.name}: {_head(self._info)}>"

    @property
    def __signature__(self) -> inspect.Signature:
        try:
            return inspect.signature(facade_method(self._info, self._run))
        except HandlerError:
            return inspect.Signature([inspect.Parameter("params", inspect.Parameter.VAR_KEYWORD)])

    @property
    def __doc__(self) -> str:  # type: ignore[override]
        try:
            return facade_method(self._info, self._run).__doc__ or ""
        except HandlerError as exc:
            return f"{_head(self._info)}\n\n{exc.message}. {exc.hint}"


class Facade:
    """The operations of one command group, as methods: `s.sessions.list()`. A method runs its
    operation through the session: it returns `Item` or `Rows`, raises `OperationError` (code,
    message, hint) when the call failed, and warns about each of its warnings.

    `module_config` is the module's config in this session, for what a module's own face
    (`ModuleSpec.facade`) does itself, with no operation. `cli_only` names the group's operations
    that no session runs: asking for one says where it runs."""

    def __init__(
        self,
        group: str,
        ops: Iterable[OperationInfo],
        run: Run,
        module_config: ModuleConfig | None = None,
        cli_only: Collection[str] = (),
    ) -> None:
        self.module_config = module_config
        self._cli_only = frozenset(cli_only)
        methods = {
            method_name(o.name): LateMethod(o, run) if o.late else facade_method(o, run)
            for o in ops
        }
        self.__dict__.update(methods)
        self._group = group
        self._names = sorted(methods)

    def __dir__(self) -> list[str]:
        return list(self._names)

    def as_rows(self, records: Sequence[Mapping[str, Any]], columns: Columns | None = None) -> Rows:
        """Records a module's own face made with no operation, as an operation's are given."""
        return Rows(records, columns=columns)

    def __getattr__(self, name: str) -> Any:
        return self.other(name)

    def other(self, name: str, more: Iterable[str] = ()) -> Any:
        """What `name`, which is no operation here, is: a module of toft's, or an AttributeError
        that says what it may have meant. `more` are the names a module's own face adds."""
        group = self.__dict__.get("_group")
        # `import toft.sessions.catalog as m` reaches the module through `toft.sessions`,
        # which is this facade while a session is open
        module = sys.modules.get(f"toft.{group}.{name}")
        if module is not None:
            return module
        moved = moved_hint(f"{group}.{name}")
        if moved is not None:
            raise AttributeError(moved)
        names = self.__dict__.get("_names", [])
        if f"{name}_" in names:
            raise AttributeError(f"`{name}` is a Python keyword: call {group}.{name}_()")
        if name in self.__dict__.get("_cli_only", ()):
            raise AttributeError(
                f"{group}.{name} is no method of a session: run it in a terminal "
                f"(toft {group} {name.replace('_', '-')} --help)"
            )
        what = f"{group} has no operation {name!r}."
        more = set(more)
        every = "Names" if more else "Operations"
        raise AttributeError(with_names(what, name, more.union(names), every))

    def __repr__(self) -> str:
        lines = [f"{self._group}:"]
        for name in self._names:
            method = getattr(self, name)
            if isinstance(method, LateMethod):
                lines.append(f"  {name}(...)  {_head(method._info)}")
                continue
            head = (method.__doc__ or "").splitlines()[0]
            shown = inspect.signature(method).replace(return_annotation=inspect.Signature.empty)
            lines.append(f"  {name}{shown}  {head}")
        return "\n".join(lines)
