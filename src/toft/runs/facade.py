"""The runs module's Python face, `s.runs` (and `toft.runs`).

It is the generic facade (one method per operation, with its real signature), with a `rerun`
and a `preset_run` that take what they make again first and the call's own params by name, as
the call itself takes them:

    s.runs.rerun("01M...", password="...")
    s.runs.preset_run("daily-load", table="sales.orders")
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

_OWN = {"params", "confirm"}  # what a method below takes in another way


class RunsFacade:
    """`s.runs`: the runs operations; `rerun` and `preset_run` take a call's own params."""

    def __init__(self, facade: Any) -> None:
        self._facade = facade  # the generic facade of the runs operations (toft.api)
        # made for this wrapper alone: its listing (repr) shows them as they are here
        self.rerun = facade.rerun = _again(facade.rerun, "run_id")
        self.preset_run = facade.preset_run = _again(facade.preset_run, "name")

    def __getattr__(self, name: str) -> Any:
        facade = self.__dict__.get("_facade")
        if facade is None or name.startswith("__"):  # not made yet, or copy and pickle asking
            raise AttributeError(name)
        return getattr(facade, name)

    def __dir__(self) -> list[str]:
        return dir(self._facade)

    def __repr__(self) -> str:
        return repr(self._facade)


def _again(method: Callable[..., Any], first: str) -> Callable[..., Any]:
    """`method`, taking what it makes again first and, by name, the params of its call."""

    def again(*of: Any, confirm: bool = False, **params: Any) -> Any:
        bound = signature.bind(*of, confirm=confirm, **params)  # its own words for a wrong call
        return method(**{first: bound.arguments[first]}, params=params, confirm=confirm)

    shown = inspect.signature(method)
    empty = inspect.Parameter.empty
    signature = shown.replace(
        parameters=[
            shown.parameters[first].replace(kind=inspect.Parameter.POSITIONAL_ONLY, default=empty),
            shown.parameters["confirm"],
            inspect.Parameter("params", inspect.Parameter.VAR_KEYWORD, annotation="Any"),
        ]
    )
    again.__signature__ = signature  # type: ignore[attr-defined]
    again.__name__ = again.__qualname__ = method.__name__
    again.__doc__ = method.__doc__
    return again
