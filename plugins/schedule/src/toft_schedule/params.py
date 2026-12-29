"""Params of the schedule operations (light: no driver).

A title and a description are the owner's own words: run history keeps the length of each, never
the words (`unrecorded`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft_schedule.catalog import Kind

ENTRY = "schedule_entry"  # the artifact type
NONE = "none"  # what takes a rule or the links away
HERE = "here"  # this computer's clock

DAY_HELP = "The day: 24 Dec, 2026-12-24, fri, tomorrow or next week."
AT_HELP = "When it starts, by this computer's clock: 14:30."
LENGTH_HELP = "How long it lasts: 45 min, 1 h 30 or 1:30; an all-day one 1 day or 2 days."
KIND_HELP = (
    "meeting (with others), time_block (time kept for something) or deadline (a day or a moment, "
    "with no length)."
)
REPEAT_HELP = (
    "How it repeats: daily, weekly, monthly, yearly, or a rule such as FREQ=WEEKLY;BYDAY=MO,TH or "
    "FREQ=MONTHLY;BYMONTHDAY=-1;UNTIL=20270331 (in quotes)."
)
FREE_HELP = "Whether it takes no time, as a birthday: the free hours pass over it then."
CLOCK_HELP = (
    "The clock it goes by, by which its time is read: America/New_York, or here. It keeps its time "
    "there when the clocks change here."
)
DESCRIPTION_HELP = "What there is to say about it, in Markdown: an address to join it at, say."
ABOUT_HELP = "What it is about: a document, a task or anything else, by its name or its id."
ENTRY_FIELD: dict[str, Any] = {
    "help": "An entry: its id, @last, or its title in any case when one entry has it.",
    "positional": True,
    "complete": ENTRY,
    "unrecorded": True,
}


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def _given(help: str, **more: Any) -> Any:
    return field(default=None, metadata={"help": help, **more})


def _words(help: str, **more: Any) -> Any:
    return _given(help, unrecorded=True, **more)


def _on(help: str) -> Any:
    return _given(help)


@dataclass(frozen=True, kw_only=True)
class EntryParams(Params):
    entry: str = field(metadata=ENTRY_FIELD)


@dataclass(frozen=True, kw_only=True)
class ShowParams(EntryParams):
    entry: str = field(
        metadata=ENTRY_FIELD
        | {"help": f"{ENTRY_FIELD['help']} From a tenant, personal:TITLE is one of personal's."}
    )
    on: str | None = _on(
        "Of one that repeats, what that day has: 24 Dec, or the day and the time it has in its "
        "series, 2026-12-24T14:30."
    )


@dataclass(frozen=True, kw_only=True)
class CreateParams(Params):
    title: str = field(
        metadata={"help": "What it is: one line.", "positional": True, "unrecorded": True}
    )
    day: str = field(metadata={"help": DAY_HELP})
    at: str | None = _given(f"{AT_HELP} Without it, a deadline is the whole day's.")
    length: str | None = _given(LENGTH_HELP)
    all_day: bool = field(default=False, metadata={"help": "It lasts whole days, with no time."})
    kind: Kind = field(default="meeting", metadata={"help": KIND_HELP})
    free: bool = field(
        default=False,
        metadata={"help": "It takes no time, as a birthday: the free hours pass over it."},
    )
    repeat: str | None = _given(REPEAT_HELP)
    clock: str | None = _given(f"{CLOCK_HELP} Default: here.")
    about: list[str] | None = _words(
        f"{ABOUT_HELP} Comma-separated, or repeated.", complete="artifact"
    )
    description: str | None = _words(DESCRIPTION_HELP, piped=True)


WHICH_HELP = (
    "Of one that repeats, that day alone: 24 Dec, or the day and the time it has in its series, "
    "2026-12-24T14:30 (`on` in the list)."
)
EVERY_HELP = "Every one of one that repeats, those before today too."


@dataclass(frozen=True, kw_only=True)
class UpdateParams(EntryParams):
    on: str | None = _on(WHICH_HELP)
    every: bool = field(
        default=False,
        metadata={
            "help": f"{EVERY_HELP} With --on, its new --day is that one's; without, that of the "
            "one before it, and the answer says which."
        },
    )
    title: str | None = _words("Its new title.")
    kind: Kind | None = _given(KIND_HELP)
    day: str | None = _given(DAY_HELP)
    at: str | None = _given(AT_HELP)
    length: str | None = _given(LENGTH_HELP)
    all_day: bool | None = _given("Whether it lasts whole days, with no time.")
    free: bool | None = _given(FREE_HELP)
    repeat: str | None = _given(f"{REPEAT_HELP} none makes it repeat no more.")
    clock: str | None = _given(CLOCK_HELP)
    about: list[str] | None = _words(
        f"{ABOUT_HELP} These in the place of those it has; none: none.", complete="artifact"
    )
    description: str | None = _words(f"{DESCRIPTION_HELP} '' clears it.", piped=True)
    seen: str | None = _given(
        "The `edit` it had when you read it (toft --json schedule show): when it was changed "
        "since, nothing changes (ENTRY_CHANGED)."
    )


@dataclass(frozen=True, kw_only=True)
class ReadParams(Params):
    """What is typed of when an entry is: as `schedule.create` takes it, or with `entry` as
    `schedule.update` does."""

    entry: str | None = _words("The entry that is changed. Default: a new one.")
    on: str | None = _on(WHICH_HELP)
    every: bool = field(default=False, metadata={"help": EVERY_HELP})
    kind: Kind | None = _given(KIND_HELP)
    day: str | None = _given(DAY_HELP)
    at: str | None = _given(AT_HELP)
    length: str | None = _given(LENGTH_HELP)
    all_day: bool | None = _given("Whether it lasts whole days, with no time.")
    free: bool | None = _given(FREE_HELP)
    repeat: str | None = _given(REPEAT_HELP)
    clock: str | None = _given(CLOCK_HELP)


@dataclass(frozen=True, kw_only=True)
class RemoveParams(EntryParams):
    on: str | None = _on(WHICH_HELP)
    every: bool = field(default=False, metadata={"help": EVERY_HELP})
    seen: str | None = _given("The `edit` it had when you read it: refused when it has another.")


@dataclass(frozen=True, kw_only=True)
class NotesParams(EntryParams):
    on: str | None = _on(WHICH_HELP)


@dataclass(frozen=True, kw_only=True)
class ImportParams(Params):
    file: OutsidePath = field(
        metadata={
            "help": "The calendar file: an .ics that a calendar exported, or an invitation. It "
            "stays where it is.",
            "positional": True,
            "unrecorded": True,
            "outside": Outside(),
        }
    )
    dry_run: bool = field(
        default=False, metadata={"help": "List what would be added, and add nothing."}
    )
    since: str | None = _given(
        "Only what is on this day or later: today, a weekday or 2026-12-24. The past of a long "
        "calendar stays out."
    )
    leave_out: list[str] | None = _given(
        "Events not to add, each by its `key` in the list of --dry-run. Comma-separated, or "
        "repeated."
    )
    seen: str | None = _given(
        "The `seen` of the --dry-run you looked at: when the file was changed since, nothing is "
        "added (FILE_CHANGED)."
    )


@dataclass(frozen=True, kw_only=True)
class ImportSentParams(Params):
    name: str = field(
        metadata={"help": "The name of the file that the bytes are.", "unrecorded": True}
    )
    bytes: int | None = field(
        default=None, metadata={"help": "How many there are, when the value is read as it comes."}
    )
    dry_run: bool = field(
        default=False, metadata={"help": "List what would be added, and add nothing."}
    )
    since: str | None = _given("Only what is on this day or later.")
    leave_out: list[str] | None = _given("Events not to add, each by its `key`.")
    seen: str | None = _given("The `seen` of the dry run that was looked at.")


@dataclass(frozen=True, kw_only=True)
class PutBackParams(EntryParams):
    on: str = field(
        metadata={
            "help": "The day that was changed or removed: 24 Dec, or 2026-12-24T14:30, as `on` "
            "says in toft schedule show.",
            "positional": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class NamesParams(Params):
    typed: str = field(
        default="",
        metadata={
            "help": "Only the titles with these words, those that start so first.",
            "unrecorded": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class UndoParams(Params):
    run_id: str = field(
        metadata={
            "help": "The run that made the change: its whole id (toft runs list, or `undo` in the "
            "change's report).",
            "positional": True,
            "complete": "run",
            "offers": "schedule_change",
        }
    )


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    repair: bool = field(
        default=False,
        metadata={"help": "Fix what is found; without it, only list it and how to fix it."},
    )


DAYS_HELP = (
    "today, tomorrow, week (Monday to Sunday), next week, month, next month, a day, or days "
    "from..to (2026-12-01..2026-12-24). Default: week."
)


@dataclass(frozen=True, kw_only=True)
class FreeParams(Params):
    when: str = field(default="week", metadata={"help": DAYS_HELP, "positional": True})
    length: str = field(
        default="1 h", metadata={"help": "Only what is this long or longer: 30 min, 2 h."}
    )


@dataclass(frozen=True, kw_only=True)
class UnplannedParams(Params):
    when: str | None = _given(
        "Those due until the end of: today, next week, a day. Default: this week."
    )


@dataclass(frozen=True, kw_only=True)
class SetAsideParams(Params):
    tasks: list[str] = field(metadata={"help": "The tasks, each by its whole id."})


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    when: str = field(default="week", metadata={"help": DAYS_HELP, "positional": True})
    kind: Kind | None = _given("Only this kind.")
    title: str | None = _words("Only those with these words in their title, in any order and case.")
    level: Literal["tenant", "personal"] | None = _given(
        "Only this level's (default: from a tenant, personal's too)."
    )
    tasks: bool = field(
        default=True, metadata={"help": "Also the open tasks that are due on those days."}
    )
