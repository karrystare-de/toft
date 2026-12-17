"""The Python facade: one `Facade` per command group, whose methods have real keyword-only
signatures and the fields' help as their docstring, and the results they return (`Item`,
`Rows`) or raise (`OperationError`). A session (`toft.session`) builds its facades here; see
README.md."""

from __future__ import annotations

import inspect
import keyword
import sys
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from toft.api.errors import OperationError, checked
from toft.api.rows import Item, Rows, cell, is_table, text_table, visible
from toft.contracts import ExecutionResult
from toft.core.errors import did_you_mean
from toft.core.params import describe
from toft.dispatch import OperationInfo

__all__ = [
    "Facade",
    "Item",
    "OperationError",
    "Rows",
    "cell",
    "checked",
    "command_groups",
    "facade_method",
    "facades",
    "method_name",
    "offered",
    "text_table",
    "visible",
    "with_names",
    "wrap",
]

type Run = Callable[..., Any]  # run(operation, **params): what a facade method calls


def wrap(result: ExecutionResult) -> Item | Rows:
    """A report that is one list of records becomes `Rows`; any other an `Item`."""
    if is_table(result.report):
        (only,) = result.report.values()
        return Rows(only, result)
    return Item(result.report, result)


def method_name(operation: str) -> str:
    """A facade's method for `operation`: its name after the group, with a trailing underscore
    when that is a Python keyword (`vault.import` is `s.vault.import_`; the CLI keeps
    `import`)."""
    suffix = operation.partition(".")[2]
    return f"{suffix}_" if keyword.iskeyword(suffix) else suffix


def offered(ops: Iterable[OperationInfo]) -> list[OperationInfo]:
    """The operations a person calls: neither hidden nor child-only."""
    return [o for o in ops if not o.hidden and not o.child_only]


def command_groups(ops: Iterable[OperationInfo]) -> dict[str, list[OperationInfo]]:
    """Each command group a session has (an operation's name before its dot) and its
    operations: the offered ones that run in a tenant. The tenant commands run only without
    one (TENANT_COMMAND_IN_TENANT), so they are the CLI's alone."""
    groups: dict[str, list[OperationInfo]] = {}
    for o in offered(ops):
        if o.needs_tenant:
            groups.setdefault(o.name.partition(".")[0], []).append(o)
    return groups


def facade_method(info: OperationInfo, run: Run) -> Callable[..., Item | Rows]:
    """The method that runs `info`'s operation: `run(operation, **params)`. Its signature is
    the params' public fields, keyword-only, with their types and defaults; its docstring is
    the operation's help and each field's."""
    fields = describe(info.params_cls)
    operation = info.name

    def method(**params: Any) -> Item | Rows:
        return run(operation, **params)

    method.__name__ = method.__qualname__ = method_name(operation)
    method.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        [
            inspect.Parameter(
                f.name,
                inspect.Parameter.KEYWORD_ONLY,
                default=inspect.Parameter.empty if f.required else f.default,
                annotation=f.type,
            )
            for f in fields
        ],
        return_annotation=Item | Rows,
    )
    lines = [
        f"    {f.name}: {f.help or '-'}" + ("" if f.required else f" (default: {f.default!r})")
        for f in fields
    ]
    head = info.help or operation
    method.__doc__ = head + ("\n\nParameters:\n" + "\n".join(lines) if lines else "")
    return method


class Facade:
    """The operations of one command group, as methods: `s.sessions.list()`. A method runs its
    operation through the session: it returns `Item` or `Rows`, raises `OperationError` (code,
    message, hint) when the call failed, and warns about each of its warnings."""

    def __init__(self, group: str, ops: Sequence[OperationInfo], run: Run) -> None:
        methods = {method_name(o.name): facade_method(o, run) for o in ops}
        self.__dict__.update(methods)
        self._group = group
        self._names = sorted(methods)

    def __dir__(self) -> list[str]:
        return list(self._names)

    def __getattr__(self, name: str) -> Any:
        group = self.__dict__.get("_group")
        # `import toft.sessions.catalog as m` reaches the module through `toft.sessions`,
        # which is this facade while a session is open
        module = sys.modules.get(f"toft.{group}.{name}")
        if module is not None:
            return module
        names = self.__dict__.get("_names", [])
        if f"{name}_" in names:
            raise AttributeError(f"`{name}` is a Python keyword: call {group}.{name}_()")
        raise AttributeError(with_names(f"{group} has no operation {name!r}.", name, names))

    def __repr__(self) -> str:
        lines = [f"{self._group}:"]
        for name in self._names:
            method = getattr(self, name)
            head = (method.__doc__ or "").splitlines()[0]
            shown = inspect.signature(method).replace(return_annotation=inspect.Signature.empty)
            lines.append(f"  {name}{shown}  {head}")
        return "\n".join(lines)


def facades(ops: Iterable[OperationInfo], run: Run) -> dict[str, Facade]:
    """Every command group's facade (`command_groups`), each method calling `run`."""
    return {g: Facade(g, members, run) for g, members in command_groups(ops).items()}


def with_names(what: str, name: str, names: Iterable[str], kind: str = "Operations") -> str:
    """`what`, the closest of `names` to `name`, and every one of them."""
    names = sorted(names)
    near = did_you_mean(name, names)
    return " ".join(part for part in (what, near, f"{kind}: {', '.join(names)}.") if part)
