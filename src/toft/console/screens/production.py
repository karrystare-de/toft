"""A profile of an environment, wherever a page uses one (a run form, a preset, a saved query): the
call runs in a session of that environment, so the console's own stay where they are, and one of
production asks first, each time.

A word that stands for a name (`@last`) stands for another one a moment later. So it is resolved
once, by the session's own rule (`Asked.meant`), before anything is asked: the question says which
name it is, and the call gets that name. The vault itself takes a profile's name alone, in any
case: no id, no first part of one, none of personal's."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.console.screens.base import Asked
from toft.core.params import describe
from toft.dispatch import OperationInfo

PRODUCTION = "prod"  # the environment whose profiles are asked about first
PROFILE = "profile"  # the `complete` of a field that takes one
TELLS = ("vault.show",)  # says what the vault holds of a profile, and uses none


@dataclass(frozen=True)
class Weighed:
    """A call before it is started: its `params` with the name each shortcut word stands for, the
    `environment` its profile is for (None: any session may use it), and what to ask (`asks`)."""

    params: dict[str, Any]
    environment: str | None
    production: list[str]
    names: list[str]

    def asks(self, own: Sequence[str]) -> list[str]:
        """`own`, what the operation asks itself, and whether it is production; and when there is
        any question, what each shortcut word in the call stands for."""
        asked = [*own, *self.production]
        return [*asked, *self.names] if asked else []


def weighed(
    asked: Asked, info: OperationInfo, params: Mapping[str, Any], does: str = "uses"
) -> Weighed:
    """What a call of `info` with `params` is about, as it is now."""
    meant = asked.meant(info, params)
    names = [
        f"`{word}` is `{name}`."
        for field, value in params.items()
        for word, name in zip(_each(value), _each(meant[field]), strict=True)
        if isinstance(word, str) and word != name
    ]
    taken = [f.name for f in describe(info.params_cls) if f.complete == PROFILE]
    used = [] if info.name in TELLS else [p for f in taken for p in _each(meant.get(f))]
    of = _environments(asked) if used else {}
    environments = {name: of.get(str(name).casefold()) for name in used}  # found in any case
    production = [
        f"This {does} production: `{name}` is a profile of {PRODUCTION}."
        for name, where in environments.items()
        if where == PRODUCTION
    ]
    # the vault refuses a call with profiles of two
    environment = next(filter(None, environments.values()), None)
    return Weighed(meant, environment, production, list(dict.fromkeys(names)))


def _each(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list | tuple) else [] if value is None else [value]


def _environments(asked: Asked) -> dict[str, str | None]:
    """The environment of each profile, by its name; one that is gone the call itself refuses."""
    listed = asked.read("vault.list")["profiles"]
    return {row["name"].casefold(): row["environment"] for row in listed}
