"""The pipeline plugin's Python face, `toft.pipeline` (and `s.pipeline`) (light: no driver).

It is the generic facade (one method per operation) with three things more:

    toft.pipeline.filter(table, "amount > 0")     # every op as a direct function
    p = toft.pipeline.Pipeline("daily")           # a pipeline to build
    p = toft.pipeline.load("daily", rev=3)        # a saved one, to run or to go on from

An op is looked up in `OPS` when it is asked for, so one that is registered later is here too."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable, Mapping
from functools import partial
from typing import Any

from toft.core.params import describe
from toft_pipeline.builder import Pipeline
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.direct import direct_function
from toft_pipeline.document import PipelineDocument, Step
from toft_pipeline.ops import OPS, Op

_OWN = ("Pipeline", "load")  # what is here beside the operations and the ops
_ON_A_TABLE = "on an Arrow table you hold, or without one a step for a pipeline:"
_ALONE = "steps for a pipeline alone:"


class PipelineFacade:
    """`toft.pipeline`: the pipeline operations, every op as a direct function, and `Pipeline`."""

    def __init__(self, facade: Any) -> None:
        self._facade = facade  # the generic facade of the pipeline operations (toft.api)

    def Pipeline(
        self,
        name: str,
        steps: Iterable[Step] = (),
        *,
        vars: Mapping[str, Any] | None = None,
        description: str | None = None,
        runtime: str | None = None,
    ) -> Pipeline:
        """A pipeline to build, called `name`: with `steps`, the list form, or step by step."""
        return Pipeline(
            name,
            steps,
            vars=vars,
            description=description,
            runtime=runtime,
            operations=self._facade,
        )

    def load(self, name: str, rev: int | None = None) -> Pipeline:
        """A saved pipeline, at its latest revision or at `rev`: to run it, or to change it.

        A changed one is saved as a new revision (`p.save()`)."""
        kept = self._facade.load(name=name, rev=rev)
        return Pipeline.of_revision(
            PipelineDocument.from_dict(kept["document"]), kept["rev"], self._facade
        )

    def __getattr__(self, name: str) -> Any:
        facade = self.__dict__.get("_facade")
        if facade is None or name.startswith("_"):  # not made yet, or copy and pickle asking
            raise AttributeError(name)
        operation = getattr(facade, name) if name in dir(facade) else None
        if name in OPS:
            return self._function(OPS[name], operation)
        return facade.other(name, {*_OWN, *OPS}) if operation is None else operation

    def _function(self, op: Op, operation: Callable[..., Any] | None) -> Callable[..., Any]:
        """The direct function of `op`, which is the `operation` of its name too, if one is."""
        facade = self._facade
        make = partial(direct_function, op, facade.module_config or PipelineConfig(), facade)
        return make() if operation is None else _both(op, make, operation)

    def __dir__(self) -> list[str]:
        return sorted({*_OWN, *dir(self._facade), *OPS})

    def __repr__(self) -> str:
        """What there is to begin with, then the operations, then the ops by what they work on."""
        group, *operations = repr(self._facade).splitlines()
        alone = {name for name, op in OPS.items() if op.call is not None}
        lines = [group, *(_line(name, getattr(self, name)) for name in _OWN)]
        lines += [line for line in operations if not line.startswith("  load(")]  # it is above
        for title, names in ((_ON_A_TABLE, OPS.keys() - alone), (_ALONE, alone)):
            lines += [title, *(_line(name, getattr(self, name)) for name in sorted(names))]
        return "\n".join(lines)


def _line(name: str, function: Callable[..., Any]) -> str:
    """`function` as the generic facade lists an operation: its signature and what it does."""
    shown = inspect.signature(function, eval_str=True)
    shown = shown.replace(return_annotation=inspect.Signature.empty)
    return f"  {name}{shown}  {(inspect.getdoc(function) or '').splitlines()[0]}"


def _both(
    op: Op, make: Callable[..., Callable[..., Any]], operation: Callable[..., Any]
) -> Callable[..., Any]:
    """An op and an operation of one name (`rename`): called with a param that is the
    operation's alone, or with nothing when it needs nothing, it is the operation; else the op,
    whose refusals name the operation too."""
    params = inspect.signature(operation).parameters
    needed = [f"{p.name}=..." for p in params.values() if p.default is inspect.Parameter.empty]
    form = f"The operation of this name is {op.name}({', '.join(needed)})."
    direct = make(more=form)
    own = params.keys() - {field.name for field in describe(op.args)}

    def either(*given: Any, **named: Any) -> Any:
        is_operation = not given and not (own.isdisjoint(named) if named else needed)
        return (operation if is_operation else direct)(*given, **named)

    either.__name__ = either.__qualname__ = direct.__name__
    either.__signature__ = inspect.signature(direct)  # type: ignore[attr-defined]
    either.__doc__ = (
        f"{direct.__doc__}\n\nCalled as {operation.__name__}{inspect.signature(operation)} it is "
        f"the operation of this name:\n\n{operation.__doc__}"
    )
    return either
