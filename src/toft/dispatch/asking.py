"""What is asked of an operation by its name before a call of it is made for a person who typed
another name (a run's id, a preset's; a form of the console): the operation itself
(`operation_named`), and what the call deletes, stops or replaces that nothing puts back, in
the sentences the person is asked with (`asked_first`: `Handler.asks_first`, a field's
`asks_first`). Of a command that a person types: what it deletes for good (`deleted_for_good`), and
whether it ever does (`may_delete`)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from toft.core.params import FieldInfo, Params, describe

if TYPE_CHECKING:
    from toft.dispatch.handler import HandlerContext, OperationInfo


def operation_named(context: HandlerContext, operation: str) -> OperationInfo:
    """What `operation` declares; UNKNOWN_OPERATION, with the closest name, for none."""
    return context.dispatcher.operation(operation)


def asked_first(operation: OperationInfo, params: Params) -> list[str]:
    """What a call of `operation` with `params` loses, a sentence each; nothing for a dry
    run."""
    if getattr(params, "dry_run", False):
        return []
    of_fields = [
        text
        for f in describe(operation.params_cls)
        for value, text in f.asks_first
        if getattr(params, f.name) == value
    ]
    return [*([operation.asks_first] if operation.asks_first else []), *of_fields]


def may_delete(operation: OperationInfo) -> bool:
    """Whether a call of `operation` can delete for good what a person named or kept."""
    if operation.deletes_for_good is not None:
        return True
    return not operation.late and any(f.deletes_for_good for f in describe(operation.params_cls))


def deleting_params(operation: OperationInfo) -> tuple[str, ...]:
    """The params that make a call of `operation` delete for good, when one of them is given: of
    one without a dry run, whose report would say it."""
    has_dry_run = any(f.name == "dry_run" for f in describe(operation.params_cls))
    return () if has_dry_run else operation.deletes_for_good or ()


def deleted_for_good(operation: OperationInfo, given: Mapping[str, Any]) -> list[str]:
    """What the call of `operation` with the params `given`, as they were typed, deletes for good,
    a sentence each; nothing for a dry run, or for a value of a field that deletes nothing."""
    if not may_delete(operation) or given.get("dry_run") is True:
        return []

    def deletes(f: FieldInfo, value: Any) -> bool:
        return value in f.deletes_for_good and given.get(f.name, f.default) == value

    fields = describe(operation.params_cls)
    needs = deleting_params(operation)
    always = operation.deletes_for_good is not None and not needs
    own = operation.asks_first if always or any(given.get(name) for name in needs) else None
    of_fields = [text for f in fields for value, text in f.asks_first if deletes(f, value)]
    return [*([own] if own else []), *of_fields]
