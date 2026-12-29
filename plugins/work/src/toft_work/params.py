"""Params of the work operations (light: no driver).

A task's title, what it waits for and its description are the owner's own words: run history keeps
the length of each, never the words (`unrecorded`)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft_work.catalog import Priority, TaskStatus
from toft_work.initiative_params import named_initiative, text_read

TASK = "task"  # the artifact type
TASK_NAMES = "work_task"  # the `complete` type `work.names` lists: `task` is a project's folder
LISTED = 100
AT_ONCE = 500  # tasks one call changes
NONE = "none"  # what clears a date, a rule or a parent
CLEARED = ("", NONE)

DUE_HELP = "The day it is due: 24 Dec, 2026-12-24, fri, tomorrow or next week."
REPEAT_HELP = (
    "How it comes back once it is done: daily, weekly, monthly, yearly, or a rule such as "
    "FREQ=WEEKLY;BYDAY=MO,TH or FREQ=MONTHLY;BYMONTHDAY=-1;UNTIL=20270331 (in quotes)."
)
WAITING_HELP = "Who or what it waits for, and since when: one line."
DESCRIPTION_HELP = "What there is to say about it, in Markdown: when it is done, say."
TASK_FIELD: dict[str, Any] = {
    "help": "A task: its id, @last, or its title in any case when one task has it.",
    "positional": True,
    "complete": TASK_NAMES,
    "unrecorded": True,
}


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def _words(help: str, **more: Any) -> Any:
    return field(default=None, metadata={"help": help, "unrecorded": True, **more})


def _tasks() -> Any:
    return field(
        metadata={
            **TASK_FIELD,
            "help": f"The tasks to change, up to {AT_ONCE}: each an id, @last, or a title one "
            "task has.",
        }
    )


def _seen() -> Any:
    help = (
        "How you saw each: its id, and its `edit` in the list (toft --json work list). One that "
        "changed since is left as it is and told, and the rest goes through."
    )
    # a key may be a title by mistake; and 500 of them would be 16 kB in each run
    return field(default_factory=dict, metadata={"help": help, "unrecorded": True})


def _dry_run() -> Any:
    help = "Say what would change, and change nothing."
    return field(default=False, metadata={"help": help})


@dataclass(frozen=True, kw_only=True)
class TaskParams(Params):
    task: str = field(metadata=TASK_FIELD)


@dataclass(frozen=True, kw_only=True)
class ShowParams(TaskParams):
    task: str = field(
        metadata=TASK_FIELD
        | {"help": f"{TASK_FIELD['help']} From a tenant, personal:TITLE is one of personal's."}
    )


@dataclass(frozen=True, kw_only=True)
class CreateParams(Params):
    title: str = field(
        metadata={"help": "What is to be done: one line.", "positional": True, "unrecorded": True}
    )
    due: str | None = field(default=None, metadata={"help": f"{DUE_HELP} Default: no date."})
    priority: Priority = field(default="normal", metadata={"help": "high, normal or low."})
    repeat: str | None = field(
        default=None,
        metadata={"help": f"{REPEAT_HELP} Without --due, its first day is the rule's next one."},
    )
    parent: str | None = _words(
        "The task it is a subtask of: subtasks go one level deep.", complete=TASK_NAMES
    )
    initiative: str | None = named_initiative(
        "The initiative it belongs to (toft work initiatives): its name or its id."
    )
    description: str | None = _words(DESCRIPTION_HELP, piped=True)
    tags: list[str] | None = _words("Its tags (comma-separated, or repeated).", complete="tag")


Said = Literal["day", "priority", "tag"]  # what a line's end can say of a task


@dataclass(frozen=True, kw_only=True)
class AddParams(Params):
    line: str = field(
        metadata={
            "help": 'What is to be done, in double quotes: "Ask the DBA fri !high #oracle". A day, '
            "!high, !normal or !low and #tags are read at its end; of several lines the first "
            "counts. A bash or zsh you type into reads a ! itself: put it in single quotes there.",
            "positional": True,
            "unrecorded": True,
        }
    )
    keep: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "Words at its end that belong to the title, as they are typed there: fri.",
            "unrecorded": True,
        },
    )
    read_on: str | None = _words(
        "The day it was read on, for a program that showed what it says first: fri is the one "
        "after that day (today)."
    )
    parent: str | None = _words(
        "The task it is a subtask of: subtasks go one level deep.", complete=TASK_NAMES
    )
    initiative: str | None = named_initiative(
        "The initiative it belongs to (toft work initiatives): its name or its id."
    )
    description: str | None = _words("What else there is to say of it.")
    tags: list[str] | None = _words(
        "Tags beside those in the line (comma-separated, or repeated).", complete="tag"
    )
    unsorted: bool = field(
        default=False,
        metadata={"help": "It waits in the inbox to be sorted.", "internal": True},
    )


@dataclass(frozen=True, kw_only=True)
class LineParams(Params):
    line: str = field(
        metadata={
            "help": "What was typed; of several lines the first is read.",
            "positional": True,
            "unrecorded": True,
        }
    )
    keep: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "Words at its end that belong to the title, as they are typed there: fri.",
            "unrecorded": True,
        },
    )
    leave: tuple[Said, ...] = field(
        default=(),
        metadata={
            "help": "What is told but stays in the title: day and priority for a note, as only "
            "a task has them."
        },
    )
    read_on: str | None = _words("The day it is read on: fri is the one after that day (today).")


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    status: TaskStatus | Literal["all"] | None = field(
        default=None,
        metadata={"help": "Only this status, or all (default: those not done or dropped)."},
    )
    due: str | None = field(
        default=None,
        metadata={
            "help": "late (its day has passed and it waits for nobody), overdue (one that waits "
            "too), today, week (today to Sunday), none, a day, or days from..to "
            "(2026-12-01..2026-12-24; either end may be left out). Subtasks are listed too."
        },
    )
    priority: Priority | None = field(default=None, metadata={"help": "Only this priority."})
    title: str | None = _words(
        "Words of the title, in any order and case, with or without their marks. Subtasks are "
        "listed too."
    )
    parent: str | None = _words("Only the subtasks of this task.", complete=TASK_NAMES)
    initiative: str | None = named_initiative("Only the tasks that belong to this initiative.")
    subtasks: bool = field(
        default=False, metadata={"help": "Subtasks too, not only the tasks they are part of."}
    )
    closed: str | None = field(
        default=None,
        metadata={
            "help": "Of the done and dropped ones, only those of this long (7d, 12h), or closed on "
            "a day, or on days from..to (2026-12-14..2026-12-20; either end may be left out)."
        },
    )
    level: Literal["tenant", "personal"] | None = field(
        default=None,
        metadata={"help": "Only this level's (default: from a tenant, personal's too)."},
    )
    ids: list[str] | None = field(
        default=None,
        metadata={"help": "Only these, by their whole ids, subtasks too.", "internal": True},
    )
    put_away: bool = field(
        default=False, metadata={"help": "Those that were archived too.", "internal": True}
    )
    today: str | None = field(
        default=None,
        metadata={
            "help": "The day that is today (default: this computer's), of a call that began "
            "before midnight.",
            "internal": True,
        },
    )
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
            "help": "Only the titles with these words, those that start so first.",
            "unrecorded": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class StatusParams(Params):
    status: TaskStatus = field(
        metadata={
            "help": "open, in_progress, waiting, done or dropped. A repeating task that is done "
            "makes the next one; dropped, it ends there.",
            "positional": True,
        }
    )
    tasks: list[str] = _tasks()
    waiting_for: str | None = _words(f"With waiting: {WAITING_HELP[0].lower()}{WAITING_HELP[1:]}")
    seen: Mapping[str, int] = _seen()
    dry_run: bool = _dry_run()


@dataclass(frozen=True, kw_only=True)
class DueParams(Params):
    due: str = field(
        metadata={
            "help": f"{DUE_HELP} none takes it away. A task that repeats goes to its rule's first "
            "day from then on.",
            "positional": True,
        }
    )
    tasks: list[str] = _tasks()
    seen: Mapping[str, int] = _seen()
    dry_run: bool = _dry_run()


@dataclass(frozen=True, kw_only=True)
class PriorityParams(Params):
    priority: Priority = field(metadata={"help": "high, normal or low.", "positional": True})
    tasks: list[str] = _tasks()
    seen: Mapping[str, int] = _seen()
    dry_run: bool = _dry_run()


@dataclass(frozen=True, kw_only=True)
class UpdateParams(TaskParams):
    title: str | None = _words("Its new title.")
    due: str | None = field(default=None, metadata={"help": f"{DUE_HELP} none takes it away."})
    priority: Priority | None = field(default=None, metadata={"help": "high, normal or low."})
    repeat: str | None = field(
        default=None, metadata={"help": f"{REPEAT_HELP} none makes it come back no more."}
    )
    waiting_for: str | None = _words(f"{WAITING_HELP} '' clears it. Only a waiting task has one.")
    description: str | None = _words(f"{DESCRIPTION_HELP} '' clears it.", piped=True)
    was: str | None = text_read("description", "DESCRIPTION_CHANGED")
    parent: str | None = _words(
        "Make it a subtask of this task; none makes it a task of its own.", complete=TASK_NAMES
    )


@dataclass(frozen=True, kw_only=True)
class UndoParams(Params):
    run_id: str = field(
        metadata={
            "help": "The run that made the change: its whole id (toft runs list, or `undo` in the "
            "change's report).",
            "positional": True,
            "complete": "run",
            "offers": "work_change",
        }
    )


@dataclass(frozen=True, kw_only=True)
class RefusedParams(Params):
    run_ids: list[str] = field(metadata={"help": "The runs that made the changes."})
    but: list[str] = field(
        default_factory=list,
        metadata={
            "help": "Links that whoever asks made since, each by its id, and takes away before."
        },
    )


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    repair: bool = field(
        default=False,
        metadata={"help": "Fix what is found; without it, only list it and how to fix it."},
    )
