"""What the inbox operations take."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath

AT_ONCE = 100  # captures that one call sorts or deletes: what the tasks it makes can be undone of
WAITING = "waiting"  # what completes a capture: its title in the level's Inbox
KIND = "document_kind"  # and a kind of document, as docs lists them

Captured = Literal["note", "task", "idea", "link", "file", "log"]


_ONCE = re.compile(r"[A-Za-z0-9_-]{1,64}")


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def _words(help: str, **more: Any) -> Any:
    return field(default=None, metadata={"help": help, "unrecorded": True, **more})


@dataclass(frozen=True, kw_only=True)
class DetailsParams(Params):
    """What a capture may have beside its text."""

    title: str | None = _words(
        "A file's title (default: its name). Any other has its first line's."
    )
    about: str | None = _words(
        "What it is about: a run (run:ID) or an artifact's id. It is linked to that.",
        complete="artifact",
    )
    confirm: bool = field(
        default=False,
        metadata={"help": "Copy a file without asking, however large."},
    )
    once: str | None = field(
        default=None,
        metadata={
            "help": "A word of your own for this one capture, for a program that may send it "
            "again: the same word finds the capture that it made, and makes no second one."
        },
    )

    def __post_init__(self) -> None:
        if self.once is not None and not _ONCE.fullmatch(self.once):
            raise invalid(
                "`once` is a word of 1 to 64 letters, digits, - and _",
                "Make a new one for each capture, a UUID say.",
            )


@dataclass(frozen=True, kw_only=True)
class CaptureParams(DetailsParams):
    text: str | None = _words(
        "What to keep, in double quotes: \"Call Anna about the lock\". Its first line is its "
        "title. For a file: what it is, if you like.",
        positional=True, piped=True, ask=True, ask_unless=("file",),
    )  # fmt: skip
    kind: Captured | None = field(
        default=None,
        metadata={
            "help": "What it is. log: a line for today's log. Default: a web address alone is a "
            "link, any other text a note, and --file a file."
        },
    )
    file: OutsidePath | None = _words(
        "A file to keep: it is copied into the Library, and stays where it is.", outside=Outside()
    )
    keep: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "Words at the end of the line that stay in the title, as they are typed "
            "there: fri, or #oracle.",
            "unrecorded": True,
        },
    )
    read_on: str | None = _words(
        "The day a task's line was read on, for a program that showed what it says first."
    )


@dataclass(frozen=True, kw_only=True)
class CaptureFileParams(DetailsParams):
    name: str = field(metadata={"help": "The file's name.", "unrecorded": True})
    text: str | None = _words("What it is, if you like.")
    bytes: int | None = field(
        default=None, metadata={"help": "How many there are, of a value they are read from."}
    )


@dataclass(frozen=True, kw_only=True)
class ReadParams(Params):
    text: str = field(metadata={"help": "What is typed.", "unrecorded": True})
    kind: Literal["note", "task", "idea", "link"] = "note"
    keep: tuple[str, ...] = field(
        default=(), metadata={"help": "Words that stay in the title.", "unrecorded": True}
    )
    read_on: str | None = _words("The day it is read on: that of its capture (today).")


def _captures(what: str) -> Any:
    return field(
        metadata={
            "help": f"The captures to {what}, up to {AT_ONCE}: each an id, or its title "
            "(toft inbox list).",
            "positional": True,
            "complete": WAITING,
            "unrecorded": True,
        }
    )


def _dry_run() -> Any:
    return field(default=False, metadata={"help": "List what would change, and change nothing."})


@dataclass(frozen=True, kw_only=True)
class SortParams(Params):
    captures: list[str] = _captures("sort")
    as_: str | None = field(
        default=None,
        metadata={
            "help": "What to file them as: task, or a kind of document (note, runbook ...: toft "
            "docs kinds). Default: what each is.",
            "complete": KIND,
        },
    )
    initiative: str | None = _words(
        "The initiative they belong to from now on: its name or its id.", complete="initiative"
    )
    about: str | None = _words(
        "Link them to this too: a run (run:ID) or an artifact's id.", complete="artifact"
    )
    title: str | None = _words("What to call it from now on: a document, or the task it becomes.")
    due: str | None = _words(
        "The day it is due, when it becomes a task: fri, 24 Dec or 2026-12-24; none: no day. "
        "Default: the day its title ends in, as it was meant when it was captured."
    )
    tags: list[str] | None = _words(
        "Its tags from now on, in place of those it has (comma-separated, or repeated; '': none).",
        complete="tag",
    )
    suggested: bool = field(
        default=False,
        metadata={
            "help": "File each as toft inbox list suggests. One it suggests nothing for is left, "
            "unless you give an initiative or a link for all."
        },
    )
    dry_run: bool = _dry_run()

    def __post_init__(self) -> None:
        if self.suggested and self.as_ is not None:
            raise invalid("`suggested` does not go with `as_`", "Pass one or the other.")
        said = (self.title, self.due, self.tags)
        if len(self.captures) > 1 and any(one is not None for one in said):
            raise invalid(
                "a title, a day and tags are said of one capture at a time", "Sort them one by one."
            )


@dataclass(frozen=True, kw_only=True)
class DeleteParams(Params):
    captures: list[str] = _captures("delete")
    dry_run: bool = _dry_run()


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    limit: int = field(default=500, metadata={"help": "At most this many (default 500)."})


@dataclass(frozen=True, kw_only=True)
class UndoParams(Params):
    run_id: str = field(
        metadata={
            "help": "The run that made the change: its whole id (`undo` in its report, or toft "
            "runs list).",
            "positional": True,
            "complete": "run",
            "offers": "inbox_change",
        }
    )
