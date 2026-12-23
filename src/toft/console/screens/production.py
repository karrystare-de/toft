"""A profile of an environment, wherever a page uses one (a run form, a preset, a saved query): the
call runs in a session of that environment, so the console's own stay where they are, and one of
production asks first, each time."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft.console.screens.base import Asked
from toft.core.params import describe
from toft.dispatch import OperationInfo

PRODUCTION = "prod"  # the environment whose profiles are asked about first
PROFILE = "profile"  # the `complete` of a field that takes one
TELLS = ("vault.show",)  # says what the vault holds of a profile, and uses none


def environment_of(asked: Asked, profile: str) -> str | None:
    """The environment `profile` is for, whose session it is used in; None for one that any
    session may use, and for one that is gone, which the call itself refuses."""
    listed = asked.read("vault.list")["profiles"]
    of = {row["name"].casefold(): row["environment"] for row in listed}
    return of.get(profile.casefold())  # the vault finds it in any case


def said_first(profile: str, does: str) -> str:
    return f"This {does} production: `{profile}` is a profile of {PRODUCTION}."


def used_by(
    asked: Asked, info: OperationInfo, params: Mapping[str, Any]
) -> tuple[str | None, list[str]]:
    """The environment that a call of `info` runs in by the profile it is given, and what to ask
    before it. The vault refuses a call with profiles of two."""
    if info.name in TELLS:
        return None, []
    given = [params.get(f.name) for f in describe(info.params_cls) if f.complete == PROFILE]
    of = {name: environment_of(asked, name) for name in given if isinstance(name, str)}
    asks = [said_first(name, "uses") for name, where in of.items() if where == PRODUCTION]
    return next(filter(None, of.values()), None), asks
