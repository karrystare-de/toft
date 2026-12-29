"""What every plugin that connects with a profile does with the vault's answer
(`vault.resolve`), so each says it in the same words: its level, its settings' refusals, a
port, and a secret it needs and has not. A plugin whose operations read one profile makes it a
`Profile` with `planned_profile` in `plan()` and `job_profile` in the job, and a function that
reads its own settings from the answer (`read`).

A profile is tested while a call is planned, in main, so one that can't connect fails before a
runtime is chosen or built. A refusal names the setting, never its value: a login typed in the
wrong place may be in it.
"""

from __future__ import annotations

import difflib
import re
from abc import abstractmethod
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from toft.contracts import Issue
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError, with_names
from toft.core.params import Params
from toft.core.shell import word
from toft.dispatch.handler import Handler, Outcome, Request

if TYPE_CHECKING:
    from toft.dispatch.handler import HandlerContext
    from toft.dispatch.planner import Planner

RESOLVE = "vault.resolve"  # a profile's platform and settings, never its secret
SECRET = "vault.secret"
PORT_FIX = "--settings port=N"
NAMES_PROFILE = "names_profile"  # `<module>.names_profile`, a `NamesProfile`
NAMES_NOT_TOLD = "NAMES_NOT_TOLD"  # something may name a profile, and nobody can tell
NAMED_SHOWN = 100  # of the things of one module that name a profile
UNREAD_SHOWN = 3  # of those that can't be read, in the warning's words
_PORT = re.compile(r"[0-9]{1,9}")


@dataclass(frozen=True)
class Profile[S, C]:
    """A profile as main resolved it, never its secret: its settings as its module reads them,
    its connector values over their defaults, and its level."""

    name: str
    settings: S
    config: C
    level: Classification


# a module's own reading of `vault.resolve`'s answer for a profile's name: it refuses another
# platform, and settings or connector values that can't make a connection
type ReadProfile[S, C] = Callable[[str, Mapping[str, Any]], Profile[S, C]]


def planned_profile[S, C](
    name: str, planner: Planner, read: ReadProfile[S, C], *, dry_run: bool = False
) -> Profile[S, C]:
    """A call's profile while planning, refused now for what its job would fail on. A
    `dry_run` asks nothing of what the profile reaches, so it is resolved only: no secret is
    fetched and no driver's feature added."""
    return read(name, planner.ask(RESOLVE, name=name) if dry_run else planner.profile(name))


def job_profile[S, C](name: str, context: HandlerContext, read: ReadProfile[S, C]) -> Profile[S, C]:
    """The job's profile, as main resolved it (answered from the ticket)."""
    return read(name, context.dispatch(RESOLVE, name=name).report)


def job_secret(name: str, context: HandlerContext) -> str | None:
    """The profile's secret (answered from the ticket), None for one that has none."""
    return context.dispatch(SECRET, name=name).report["secret"]


def level_of(resolved: Mapping[str, Any]) -> Classification:
    """The profile's classification: the level of everything read through it."""
    return Classification(resolved["classification"])


def level_from(profile: str) -> str:
    """What set the level of rows and files read through `profile`, for a refusal's hint."""
    return f"profile {profile}, where they are read from"


def settings_invalid(profile: str, what: str, fix: str) -> HandlerError:
    """SETTINGS_INVALID: profile `profile`'s settings can't make a connection; `what` names
    the setting (never its value), `fix` the settings to give."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "SETTINGS_INVALID",
        f"with profile {profile!r}, {what}",
        f"Give it: toft vault edit {word(profile)} {fix}",
    )


def no_secret(profile: str, what: str) -> HandlerError:
    """NO_SECRET: `profile` needs a secret and has none; `what` says so in the module's words
    (`has no password to log in with`)."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NO_SECRET",
        f"profile {profile!r} {what}",
        f"Give it one: toft vault edit {word(profile)} --secret -",
    )


def known_settings(
    profile: str, settings: Mapping[str, Any], platform: str, keys: Sequence[str]
) -> None:
    """SETTINGS_INVALID for a setting no profile on `platform` takes, with its close name:
    one misspelt would be ignored, and the one meant found missing."""
    for key in settings:
        if key not in keys:
            near = difflib.get_close_matches(key, keys, n=1)  # with_names' own rule
            fix = f"--settings {key}=null" + (f" --settings {near[0]}=VALUE" if near else "")
            what = f"`{key}` is no setting of a profile on {platform}."
            raise settings_invalid(profile, with_names(what, key, keys, "Settings"), fix)


def text_setting(profile: str, settings: Mapping[str, Any], key: str, fix: str) -> str:
    """A setting that must be there, and be text, trimmed."""
    value = settings.get(key)
    if value is None:
        raise settings_invalid(profile, f"its settings have no `{key}`", fix)
    if not isinstance(value, str) or not value.strip():
        raise settings_invalid(profile, f"its `{key}` setting is not text", fix)
    return value.strip()


def port_setting(profile: str, settings: Mapping[str, Any], default: int) -> int:
    """The `port` setting, a number or its text; `default` without one."""
    value = settings.get("port", default)
    if isinstance(value, str) and _PORT.fullmatch(value.strip()):
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        raise settings_invalid(profile, "its `port` setting is not a number", PORT_FIX)
    port_in_range(profile, value)
    return value


def port_in_range(profile: str, port: int) -> None:
    """SETTINGS_INVALID for a port no server has, also one read from an address."""
    if not 0 < port < 65536:
        raise settings_invalid(profile, "its `port` is not 1 to 65535", PORT_FIX)


# -- what names a profile --------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class NamesProfileParams(Params):
    profile: str = field(metadata={"help": "The profile's name, in any case."})


@dataclass(frozen=True)
class Naming:
    """Something the owner keeps that names a profile: its artifact's type, and its name."""

    type: str
    name: str


class Unread(Naming):
    """One that may name the profile, but this toft can't read it: it is damaged, say, or was
    saved by a newer toft."""


class NamesProfile(Handler):
    """Tell what the module keeps that names a vault profile, and fails without it.

    A module that keeps calls for later (a saved pipeline, a preset, a project's secrets) has a
    `<module>.names_profile` of this base; the vault asks each (`vault.named_by`), so it knows of
    none of them. It tells of the call's own level, the first `NAMED_SHOWN` by name and how many
    there are. What it can't read is never left out in silence: a `NAMES_NOT_TOLD` warning counts
    it, and names the first."""

    params_cls = NamesProfileParams
    safety_tier = "S0"
    hidden = True
    reads_only = True
    history_keys = ("total",)
    show: ClassVar[str] = ""  # the command that shows one of its things, and what is wrong with it

    def on_handle(self, request: Request[NamesProfileParams]) -> Outcome:
        found = sorted(self.naming(request.params.profile.lower()), key=lambda one: one.name)
        unread = [one for one in found if isinstance(one, Unread)]
        named = [asdict(one) for one in found if not isinstance(one, Unread)]
        return Outcome(
            report={"named": named[:NAMED_SHOWN], "total": len(named)},
            warnings=(self._not_told(unread),) if unread else (),
        )

    @abstractmethod
    def naming(self, profile: str) -> Iterable[Naming]:
        """Each thing, once, that names the profile `profile`, given in lower case, as the vault
        compares names; as `Unread` one that can't be read and so may name it."""

    def _not_told(self, unread: Sequence[Unread]) -> Issue:
        names = ", ".join(f"{one.type} {one.name}" for one in unread[:UNREAD_SHOWN])
        if len(unread) > UNREAD_SHOWN:
            names += f" and {len(unread) - UNREAD_SHOWN} more"
        look = f": {self.show}" if self.show else ""
        return Issue(
            NAMES_NOT_TOLD,
            f"{self.module} has {len(unread)} that can't be read, and that may name the profile: "
            f"{names}",
            f"Look at each before you archive the profile{look}",
        )
