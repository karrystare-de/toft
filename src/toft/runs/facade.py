"""The runs module's Python face, `s.runs` (and `toft.runs`).

It is the generic facade (one method per operation, with its real signature), but the three that
hold another call take that call's own params by name, as the call itself takes them, after what
says which call it is:

    s.runs.rerun("01M...", password="...")
    s.runs.preset_save("daily-load", "storage.search", scope="raw", name="orders")
    s.runs.preset_run("daily-load", name="sales")

A param of the call that has the name of one of theirs (`confirm`, `description`) goes in
`params={...}`."""

from __future__ import annotations

import inspect
import itertools
from collections.abc import Callable
from typing import Any

CALL = "call"  # how a signature shows the call's own params


class RunsFacade:
    """`s.runs`: the runs operations; `rerun`, `preset_save` and `preset_run` take a call's own
    params."""

    def __init__(self, facade: Any) -> None:
        self._facade = facade  # the generic facade of the runs operations (toft.api)
        # made for this wrapper alone: its listing (repr) shows them as they are here
        self.rerun = facade.rerun = _with_call(facade.rerun, "run_id")
        self.preset_save = facade.preset_save = _with_call(facade.preset_save, "name", "operation")
        self.preset_run = facade.preset_run = _with_call(facade.preset_run, "name")

    def __getattr__(self, name: str) -> Any:
        facade = self.__dict__.get("_facade")
        if facade is None or name.startswith("__"):  # not made yet, or copy and pickle asking
            raise AttributeError(name)
        return getattr(facade, name)

    def __dir__(self) -> list[str]:
        return dir(self._facade)

    def __repr__(self) -> str:
        return repr(self._facade)


def _with_call(method: Callable[..., Any], *first: str) -> Callable[..., Any]:
    """`method`, taking its fields `first` in their places or by name, its others by name, and
    every other name as a param of the call (its field `params`). A name in `first` that was
    given in its place is the call's: `rerun("01M...", run_id="01J...")`."""
    shown = inspect.signature(method)
    kind = inspect.Parameter
    of = [shown.parameters[n].replace(kind=kind.POSITIONAL_OR_KEYWORD) for n in first]
    own = [p for n, p in shown.parameters.items() if n not in first]
    call = kind(CALL, kind.VAR_KEYWORD, annotation="Any")
    in_place = [p.replace(kind=kind.POSITIONAL_ONLY) for p in of]
    signature = shown.replace(parameters=[*in_place, *own, call])

    def with_call(*words: Any, **given: Any) -> Any:
        rest = itertools.takewhile(given.__contains__, first[len(words) :])
        # its own words for a wrong call
        bound = signature.bind(*words, *[given.pop(n) for n in rest], **given).arguments
        by_name = bound.pop(CALL, {})
        params = dict(bound.pop("params", None) or {})
        if twice := params.keys() & by_name.keys():
            raise TypeError(f"{method.__name__}() got {min(twice)!r} by name and in `params`")
        return method(**bound, params={**params, **by_name})

    with_call.__signature__ = shown.replace(  # type: ignore[attr-defined]
        parameters=[*of, *own, call]
    )
    with_call.__name__ = with_call.__qualname__ = method.__name__
    with_call.__doc__ = method.__doc__
    return with_call
