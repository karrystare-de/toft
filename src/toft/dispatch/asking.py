"""What is asked of an operation by its name before a call of it is made for a person who typed
another name (a run's id, a preset's; a form of the console): the operation itself
(`operation_named`), and what the call deletes, stops or replaces that nothing puts back, in
the sentences the person is asked with (`asked_first`: `Handler.asks_first`, a field's
`asks_first`)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from toft.core.params import Params, describe

if TYPE_CHECKING:
    from toft.dispatch.handler import HandlerContext, OperationInfo


def operation_named(context: HandlerContext, operation: str) -> OperationInfo:
    """What `operation` declares; UNKNOWN_OPERATION, with the closest name, for none."""
    context.dispatcher.handler_for(operation)  # refuses an unknown one
    return next(o for o in context.dispatcher.operations() if o.name == operation)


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
