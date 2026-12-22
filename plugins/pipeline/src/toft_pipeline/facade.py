"""The pipeline plugin's Python face, `toft.pipeline` (and `s.pipeline`) (light: no driver).

It is the generic facade (one method per operation) with three things more:

    toft.pipeline.filter(table, "amount > 0")     # every op as a direct function
    p = toft.pipeline.Pipeline("daily")           # a pipeline to build
    p = toft.pipeline.load("daily", rev=3)        # a saved one, to run or to go on from

An op is looked up in `OPS` when it is asked for, so one that is registered later is here too."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from toft.core.errors import did_you_mean
from toft_pipeline.builder import Pipeline
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.direct import direct_function
from toft_pipeline.document import PipelineDocument, Step
from toft_pipeline.ops import OPS

_OWN = ("Pipeline", "load")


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
        """The saved pipeline `name` at its latest revision, or at `rev`: to run it, or to change
        it and save a new revision."""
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
            direct = direct_function(OPS[name], facade.module_config or PipelineConfig())
            return direct if operation is None else _both(direct, operation)
        if operation is not None:
            return operation
        try:
            return getattr(facade, name)
        except AttributeError as exc:
            said = (str(exc), did_you_mean(name, OPS), f"Ops: {', '.join(sorted(OPS))}.")
            raise AttributeError(" ".join(filter(None, said))) from None

    def __dir__(self) -> list[str]:
        return sorted({*_OWN, *dir(self._facade), *OPS})

    def __repr__(self) -> str:
        lines = [f"{self._facade!r}", "ops, each on an Arrow table or as a step of a pipeline:"]
        for name in sorted(OPS):
            function = getattr(self, name)
            head = (function.__doc__ or "").splitlines()[0]
            shown = inspect.signature(function).replace(return_annotation=inspect.Signature.empty)
            lines.append(f"  {name}{shown}  {head}")
        return "\n".join(lines)


def _both(direct: Callable[..., Any], operation: Callable[..., Any]) -> Callable[..., Any]:
    """An op and an operation of one name (`rename`): called with the operation's params, by
    their names, it is the operation; else the op."""
    params = inspect.signature(operation).parameters

    def either(*given: Any, **named: Any) -> Any:
        is_operation = not given and named and named.keys() <= params.keys()
        return (operation if is_operation else direct)(*given, **named)

    either.__name__ = either.__qualname__ = direct.__name__
    either.__signature__ = inspect.signature(direct)  # type: ignore[attr-defined]
    either.__doc__ = (
        f"{direct.__doc__}\n\nCalled as {operation.__name__}{inspect.signature(operation)} it is "
        f"the operation of this name:\n\n{operation.__doc__}"
    )
    return either
