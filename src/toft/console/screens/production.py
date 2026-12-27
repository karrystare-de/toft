"""A profile of an environment, wherever a page uses one (a run form, a preset, a saved query): the
call runs in a session of that environment, so the console's own stay where they are, and one of
production asks first, each time. Two things ask once for a while (`toft.console.yeses`): the
Scratch page, for all that it reads, and the names that an editor offers (`screens.names`).

A word that stands for a name (`@last`) stands for another one a moment later. So it is resolved
once, by the session's own rule (`Asked.meant`), before anything is asked: the question says which
name it is, and the call gets that name. The vault itself takes a profile's name alone, in any
case: no id, no first part of one, none of personal's.

A pipeline's profiles are in its document (`NAMED_IN`), which is read as it is now, for each
question and once more as the call starts. Nothing is held for the call: a document that is saved in
between with a profile of another environment is refused by the vault, as the call is in the one
that was asked about. The rows of a query are shown only while its profile is the one that was asked
about (`unchanged`)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.console.cursors import CursorSession, Still
from toft.console.screens.base import Asked, Report
from toft.console.screens.fields import invalid
from toft.console.yeses import HOLDS_S
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params, describe, parse
from toft.dispatch import OperationInfo

PRODUCTION = "prod"  # the environment whose profiles are asked about first
PROFILE = "profile"  # the `complete` of a field that takes one
ID_MAX = 100  # letters of the id of a yes
TELLS = ("vault.show",)  # says what the vault holds of a profile, and uses none


def _of_pipeline(asked: Asked, run: Any) -> Iterator[str]:
    """The profile of each source of the pipeline that a run is of: a saved one's, or those of the
    document it is given. What is no document is the run's own to refuse."""
    document = run.document
    if document is None and run.name:
        document = asked.read("pipeline.load", name=run.name, rev=run.rev)["document"]
    steps = document.get("steps") if isinstance(document, Mapping) else None
    for step in steps if isinstance(steps, list | tuple) else ():
        args = step.get("args") if isinstance(step, Mapping) else None
        name = args.get("profile") if isinstance(args, Mapping) else None
        if isinstance(name, str):
            yield name


# the operations whose profiles are in what they are given, and not in a field of their own
NAMED_IN: Mapping[str, Callable[[Asked, Params], Iterator[str]]] = {"pipeline.run": _of_pipeline}


@dataclass(frozen=True)
class Weighed:
    """A call before it is started: its `params` with the name each shortcut word stands for, the
    `environment` its profile is for (None: any session may use it), and what to ask (`asks`)."""

    params: dict[str, Any]
    environment: str | None
    production: list[str]
    names: list[str]
    profiles: list[Mapping[str, Any]]  # the rows of those it uses, as the vault has them now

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
    if (named_in := NAMED_IN.get(info.name)) is not None:
        used += named_in(asked, parse(info.params_cls, meant, from_cli=True))
    # found in any case; one that is gone the call itself refuses
    of = _by_name(asked.read("vault.list")["profiles"]) if used else {}
    rows = {name: of[str(name).casefold()] for name in used if str(name).casefold() in of}
    environments = {name: row["environment"] for name, row in rows.items()}
    production = [
        said_of(name, does) for name, where in environments.items() if where == PRODUCTION
    ]
    # the vault refuses a call with profiles of two
    environment = next(filter(None, environments.values()), None)
    return Weighed(meant, environment, production, list(dict.fromkeys(names)), list(rows.values()))


def said_of(name: str, does: str) -> str:
    """What is asked about a profile of production."""
    return f"This {does} production: `{name}` is a profile of {PRODUCTION}."


def yes_of(asked: Asked) -> str | None:
    """The id of the yes that a page names; None when it names none."""
    found = asked.given.get("yes")
    if found is not None and not (isinstance(found, str) and len(found) <= ID_MAX):
        raise invalid("`yes` is no id of a question", "Reload the page.")
    return found or None


def in_force(asked: Asked, row: Mapping[str, Any], *, names: bool = False) -> Report | None:
    """The yes that the page names, when it holds for the profile now; the page may say it with this
    very call (`said`). `names`: only names are read, which a yes to them alone is enough for."""
    if (yes := yes_of(asked)) is None:
        return None
    if asked.given.get("said") is True:
        asked.yeses.say(yes, asked.level, row)
    left = asked.yeses.left_s(yes, asked.level, row, names=names)
    return {"id": yes, "left_s": left, "holds_s": HOLDS_S} if left > 0 else None


def ask_about(
    asked: Asked, row: Mapping[str, Any], *, names_only: bool = False
) -> tuple[str, Report]:
    """The question whether the page may read with a profile of production for a while, and what a
    yes to it is named by."""
    id_ = asked.yeses.ask(asked.level, row, names_only=names_only)
    return said_of(row["name"], "reads"), {"id": id_, "left_s": None, "holds_s": HOLDS_S}


def _each(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list | tuple) else [] if value is None else [value]


def _by_name(rows: Iterable[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {row["name"].casefold(): row for row in rows}


def unchanged(profiles: Sequence[Mapping[str, Any]]) -> Still:
    """What a cursor asks of its own session before its call, and once more before its first row is
    shown: whether each of the `profiles` is what the question was about. The vault marks a profile
    with the time of its last change, so one that was changed and changed back is another, too."""

    def still(session: CursorSession) -> None:
        result = session.read("vault.list")
        result.raise_for_error()
        now = _by_name(result.report["profiles"])
        for row in profiles:
            if now.get(row["name"].casefold()) != row:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "PROFILE_CHANGED",
                    f"`{row['name']}` was changed or archived as this run began, so nothing of it "
                    "is shown",
                    "Look at the profile. Run it again if it is right: it is asked about as it is "
                    "now.",
                )

    return still
