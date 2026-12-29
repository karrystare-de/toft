"""Params of the pipeline operations (light: no driver)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.classification import Classification
from toft.core.days import date_words, refuse_today
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft_pipeline.saved import SHOWN_REVISIONS

# the `complete` types: a pipeline's name, and, of the one named before it, a revision's number
# and a variable's name
PIPELINE = "pipeline"
REVISION = "pipeline_revision"
VARIABLE = "pipeline_variable"
SHOWN_RUNS = 20
NAME_HELP = (
    "The pipeline's name: lower-case letters, digits, `_`, `.` and `-` (`sales.daily`). From a "
    "tenant, personal:NAME is one of personal's, to read."
)
REV_HELP = "Revision N of it (default: the one saved last)."


def _name(help: str = NAME_HELP) -> Any:
    return field(metadata={"help": help, "positional": True, "complete": PIPELINE})


def _rev() -> Any:
    of = {"complete": REVISION, "revision_of": "name"}
    return field(default=None, metadata={"help": REV_HELP, **of})


def _seen() -> Any:
    return field(
        default=None,
        metadata={
            "help": "The latest revision as you saw it: that one runs, also when another was saved "
            "since. The same call made again runs the latest one of then, as with neither this "
            "nor rev.",
            "revision_of": "name",
            "as_seen": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    inputs: bool = field(
        default=True,
        metadata={
            "help": "Look at the tables each reads, to say whether they are newer than its last "
            "good run."
        },
    )


@dataclass(frozen=True, kw_only=True)
class SaveParams(Params):
    document: Mapping[str, Any] = field(
        metadata={
            "help": "The pipeline's document, one JSON object: what `toft pipeline load NAME "
            "--json` gives as `document`, and p.document.to_dict() in a notebook, where p.save() "
            "saves one.",
            "unrecorded": True,  # the pipeline keeps it; run history keeps its size
        }
    )
    if_exists: Literal["revise", "fail"] = field(
        default="revise",
        metadata={
            "help": "For a name a pipeline here has: keep the document as a revision of it, or "
            "refuse."
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only say whether it would be saved, and as what."}
    )


@dataclass(frozen=True, kw_only=True)
class NamedParams(Params):
    document: Mapping[str, Any] = field(
        metadata={
            "help": "A pipeline's document, one JSON object, whether it can be saved or not.",
            "unrecorded": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class LoadParams(Params):
    name: str = _name()
    rev: int | None = _rev()


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    name: str = _name()
    rev: int | None = _rev()
    limit: int = field(
        default=SHOWN_REVISIONS,
        metadata={"help": "List at most this many revisions."},
    )


@dataclass(frozen=True, kw_only=True)
class RunsParams(Params):
    name: str = _name()
    limit: int = field(default=SHOWN_RUNS, metadata={"help": "List at most this many."})


@dataclass(frozen=True, kw_only=True)
class DiffParams(Params):
    name: str = _name()
    a: int = field(
        metadata={
            "help": "The revision to compare from.",
            "positional": True,
            "complete": REVISION,
            "revision_of": "name",
        }
    )
    b: int = field(
        metadata={
            "help": "The revision to compare it with.",
            "positional": True,
            "complete": REVISION,
            "revision_of": "name",
        }
    )


@dataclass(frozen=True, kw_only=True)
class RenameParams(Params):
    name: str = _name("The pipeline to rename: one of this level's own.")
    to: str = field(metadata={"help": "Its new name.", "positional": True})


@dataclass(frozen=True, kw_only=True)
class PrepareParams(Params):
    name: str = _name("The saved pipeline: one of this level's own.")
    rev: int | None = _rev()
    dry_run: bool = field(
        default=False,
        metadata={"help": "Only say what would be made, installed and removed; change nothing."},
    )


@dataclass(frozen=True, kw_only=True)
class DatesParams(Params):
    """What says the day of a run (`RunParams`)."""

    name: str | None = field(default=None, metadata={"help": NAME_HELP, "complete": PIPELINE})
    rev: int | None = _rev()
    vars: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "The values the run would be given.",
            "unrecorded": True,
            "bound": True,
            "day_words": "today",
        },
    )
    document: Mapping[str, Any] | None = field(
        default=None,
        metadata={"help": "The document of one that is not saved.", "unrecorded": True},
    )
    today: str | None = field(
        default=None, metadata={"help": "The day of the run.", "day_always": True}
    )
    seen: int | None = _seen()

    @property
    def revision(self) -> int | None:
        """The one that runs; None: the latest."""
        return self.seen if self.rev is None else self.rev

    def __post_init__(self) -> None:
        refuse_today(self.today)
        if (self.name is None) == (self.document is None):
            raise _invalid("give one of `name` and `document`", "Name a saved pipeline.")


@dataclass(frozen=True, kw_only=True)
class RunParams(Params):
    name: str | None = field(
        default=None,
        metadata={
            "help": "The saved pipeline to run: one of this level's own.",
            "positional": True,
            "complete": PIPELINE,
            "ask": True,
            "ask_unless": ("document",),
        },
    )
    rev: int | None = _rev()
    vars: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "A value for one of the pipeline's variables, or for a bind of its sources, "
            "in place of its own: since=2026-03-01. It is JSON when it reads as JSON (12, true, "
            "null, [1,2]), else text; text that reads as JSON goes in quotes of its own: "
            "'flag=\"true\"'. A date may be a date word, in quotes (a bare @ is PowerShell's): "
            f"'day=@yesterday'. There are {date_words()}. A variable that is a date takes a day or "
            "a date word and nothing else. Run history, logs and errors never keep a value; of a "
            "date word they keep the word and its day.",
            "flag": "var",
            "day_words": "today",
            "complete": VARIABLE,
            "unrecorded": True,
            "bound": True,
        },
    )
    today: str | None = field(
        default=None,
        metadata={
            "help": "The day of the run, which @today and {date} are, and which the other date "
            "words count from: 2026-12-24, for a day that was missed (default: this computer's, "
            "as the run is called).",
            "day_always": True,  # the document may have words, and {date}, of its own
        },
    )
    dry_run: bool = field(
        default=False,
        metadata={
            "help": "Run every step on the first rows of each source, and write nothing: what "
            "each step gives, and what is wrong."
        },
    )
    rows: int | None = field(
        default=None,
        metadata={
            "help": "With dry_run: at most this many rows of each source (default: the config's "
            "dry_run_rows, 1000)."
        },
    )
    document: Mapping[str, Any] | None = field(
        default=None,
        metadata={
            "help": "With dry_run: a document that was never saved, instead of a name.",
            "unrecorded": True,
        },
    )
    allow_classification: Classification | None = field(
        default=None,
        metadata={
            "help": "Let this one run write rows of up to this classification into a lake that "
            "holds less strict ones. A saved pipeline can't say it."
        },
    )
    id: str | None = field(
        default=None,
        metadata={
            "help": "The pipeline's id, as save and load give it: the run is refused when `name` "
            "is another pipeline's by now.",
            "revision_of": "name",
            "as_seen": True,
        },
    )
    seen: int | None = _seen()

    @property
    def revision(self) -> int | None:
        """The one that runs; None: the latest."""
        return self.seen if self.rev is None else self.rev

    def __post_init__(self) -> None:
        """What is wrong whatever the pipeline is: refused before anything is read."""
        if (self.name is None) == (self.document is None):
            raise _invalid(
                "give a pipeline's `name`"
                + (" or a `document`, not both" if self.name is not None else ""),
                "Run a saved one: toft pipeline run NAME (toft pipeline list names them). A "
                "document that was never saved takes dry_run=True.",
            )
        if self.document is not None:
            if not self.dry_run:
                raise _invalid(
                    "a `document` only dry runs: what runs for real is a saved revision",
                    "Save it first, then run it by its name: p.save(), and p.run(). To try it as "
                    "it is: p.dry_run().",
                )
            for one in ("rev", "id", "seen"):
                if getattr(self, one) is not None:
                    raise _invalid(
                        f"`{one}` is of a saved pipeline, and a `document` was given",
                        f"Leave out `{one}`, or give the pipeline's `name`.",
                    )
        if self.rev is not None and self.seen is not None:
            raise _invalid(
                "give `rev` or `seen`, not both: each says which revision runs",
                "Leave out `seen` to run revision `rev`.",
            )
        if self.rows is not None and not self.dry_run:
            raise _invalid(
                "`rows` is for a dry run: a real run reads every row",
                "Add `dry_run`, or leave out `rows`.",
            )
        if self.rows is not None and self.rows < 1:
            raise _invalid("`rows` must be 1 or more", "Give how many rows to read of each source.")
        refuse_today(self.today)


@dataclass(frozen=True, kw_only=True)
class RecordRunParams(Params):
    run: str = field(metadata={"help": "The run's id."})
    status: str = field(metadata={"help": "How it ended."})
    pipeline: str | None = field(default=None, metadata={"help": "The pipeline's id."})
    rev: int | None = field(default=None, metadata={"help": "The revision that ran."})


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)
