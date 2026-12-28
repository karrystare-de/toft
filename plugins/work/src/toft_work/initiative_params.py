"""Params of the initiatives' operations (light: no driver).

An initiative's name and its goal are the owner's own words: run history keeps the length of each,
never the words (`unrecorded`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft_work.catalog import InitiativeStatus

# the artifact type, and the `complete` type `work.initiative_names` lists
INITIATIVE = "initiative"
LISTED = 200
AT_ONCE = 500  # things one call links

START_HELP = "The day it starts: 24 Dec, 2026-12-24, fri, tomorrow or next week."
END_HELP = "The day it is to end, no sooner than it starts."
GOAL_HELP = "What is to be so once it is done, in a sentence or two."
INITIATIVE_FIELD: dict[str, Any] = {
    "help": "An initiative: its id, its name in any case, or @last.",
    "positional": True,
    "complete": INITIATIVE,
    "unrecorded": True,
}
LEVEL_FIELD: dict[str, Any] = {
    "help": "Only this level's (default: from a tenant, personal's too)."
}


def text_read(what: str, code: str) -> Any:
    """The field of the text that a change is made from, as its writer read it."""
    return field(
        default=None,
        metadata={
            "help": f'The {what} you replace, as you read it ("" for none): when there is another '
            f"by now, nothing changes ({code}).",
            "unrecorded": True,
        },
    )


def refuse_changed(what: str, code: str, was: str | None, now: str) -> None:
    """Refuse to replace a text that is not the one its writer read (`text_read`)."""
    if was is not None and was != now:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            code,
            f"it has another {what} by now than the one you read: nothing was changed",
            "Read it again, then change what is there now.",
        )


def named_initiative(help: str) -> Any:
    """An optional field that names an initiative beside something else."""
    return field(default=None, metadata={"help": help, "complete": INITIATIVE, "unrecorded": True})


@dataclass(frozen=True, kw_only=True)
class InitiativeParams(Params):
    initiative: str = field(metadata=INITIATIVE_FIELD)


@dataclass(frozen=True, kw_only=True)
class ShowParams(InitiativeParams):
    initiative: str = field(
        metadata=INITIATIVE_FIELD
        | {"help": f"{INITIATIVE_FIELD['help']} From a tenant, personal:NAME is one of personal's."}
    )


@dataclass(frozen=True, kw_only=True)
class CreateParams(Params):
    name: str = field(
        metadata={
            "help": "What it is called: one line that no other initiative has.",
            "positional": True,
            "unrecorded": True,
        }
    )
    goal: str = field(metadata={"help": GOAL_HELP, "unrecorded": True})
    start: str | None = field(
        default=None, metadata={"help": f"{START_HELP} Default: today; none for no day."}
    )
    end: str | None = field(default=None, metadata={"help": f"{END_HELP} Default: no day."})


@dataclass(frozen=True, kw_only=True)
class UpdateParams(InitiativeParams):
    name: str | None = field(default=None, metadata={"help": "Its new name.", "unrecorded": True})
    goal: str | None = field(
        default=None,
        metadata={"help": "Its new goal: what is to be so once it is done.", "unrecorded": True},
    )
    start: str | None = field(default=None, metadata={"help": f"{START_HELP} none takes it away."})
    end: str | None = field(default=None, metadata={"help": f"{END_HELP} none takes it away."})
    was: str | None = text_read("goal", "GOAL_CHANGED")


@dataclass(frozen=True, kw_only=True)
class StatusParams(Params):
    status: InitiativeStatus = field(
        metadata={
            "help": "active, paused (nothing is expected of you), done or dropped. A done one "
            "stays in the list until it is archived.",
            "positional": True,
        }
    )
    initiative: str = field(metadata=INITIATIVE_FIELD)


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    status: InitiativeStatus | None = field(
        default=None, metadata={"help": "Only this status (default: every one)."}
    )
    name: str | None = field(
        default=None,
        metadata={
            "help": "Words of the name, in any order and case, with or without their marks.",
            "unrecorded": True,
        },
    )
    archived: bool = field(
        default=False,
        metadata={"help": "Those put away too (toft artifacts set-status ID archived)."},
    )
    level: Literal["tenant", "personal"] | None = field(default=None, metadata=LEVEL_FIELD)
    limit: int = field(default=LISTED, metadata={"help": f"At most this many (default {LISTED})."})


@dataclass(frozen=True, kw_only=True)
class CountsParams(Params):
    level: Literal["tenant", "personal"] | None = field(
        default=None,
        metadata={"help": "personal: from a tenant, personal's (default: the level's own)."},
    )


@dataclass(frozen=True, kw_only=True)
class NamesParams(Params):
    typed: str = field(
        default="",
        metadata={
            "help": "Only the names with these words, those that start so first.",
            "unrecorded": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class ThingsParams(InitiativeParams):
    things: list[str] = field(
        metadata={
            "help": f"What belongs to it, up to {AT_ONCE}: each an artifact's id or name (a task's "
            "id), a run as run:RUN_ID, or one of personal's as personal:NAME.",
            "positional": True,
            "complete": "artifact",
            "unrecorded": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class LinkParams(ThingsParams):
    instead: bool = field(
        default=False,
        metadata={"help": "Take them out of any other initiative of the level too."},
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Say what would change, and change nothing."}
    )


@dataclass(frozen=True, kw_only=True)
class UnlinkParams(ThingsParams):
    dry_run: bool = field(
        default=False, metadata={"help": "Say what would change, and change nothing."}
    )


@dataclass(frozen=True, kw_only=True)
class OfParams(Params):
    things: list[str] = field(metadata={"help": "Artifacts and runs, each by its whole id."})


@dataclass(frozen=True, kw_only=True)
class BelongingParams(InitiativeParams):
    type: str | None = field(
        default=None, metadata={"help": "Only those of this artifact type: document."}
    )
