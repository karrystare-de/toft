"""Params of the query operations (light: no driver)."""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.days import BIND_WORDS_HELP, TODAY_HELP, refuse_today
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import validate_row_name
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft.core.sql_text import PROFILE_REQUIRED
from toft.dispatch.fetch import FetchAll, FetchMany, FetchOne
from toft.dispatch.writing import NUMBER_MAX, Writing
from toft_query.credentials import with_credentials

QUERY = "query"  # the `complete` type of a query's name: `query.list` lists them
SHOWN_REVISIONS = 20
# what the SQL is written for: a platform db runs it on, or the lake tables, which dataset reads
Engine = Literal["oracle", "postgres", "sqlite", "lakes"]
Kind = Literal["text", "number", "date", "yes_no"]  # an empty text and null are values themselves
KINDS_MAX, BIND_MAX = 1000, 200
OWN_NAME_HELP = (
    "The query's name: lower-case letters, digits, `_`, `.` and `-` (`orders.by-region`)."
)
NAME_HELP = f"{OWN_NAME_HELP} From a tenant, personal:NAME is one of personal's, to read."
REV_HELP = "Revision N of it (default: the one saved last)."


def _name(help: str = NAME_HELP) -> Any:
    return field(metadata={"help": help, "positional": True, "complete": QUERY})


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def _rev() -> Any:
    return field(default=None, metadata={"help": REV_HELP, "revision_of": "name"})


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
class SaveParams(Writing):
    base: int | None = field(
        default=None,
        metadata={
            "help": "The `edit` of the draft this text was, as typed and draft give it: the save "
            "drops that draft, and leaves one that was written since then."
        },
    )
    name: str = _name(OWN_NAME_HELP)
    sql: str | None = field(
        default=None,
        metadata={
            "help": "The SQL: one SELECT (or WITH ... SELECT), kept exactly as given. Its "
            "values are binds, given when it runs: :name (Oracle, SQLite), %(name)s "
            "(PostgreSQL) or $name (the lakes). A shell can change what is in quotes: give longer "
            "SQL with file.",
            "positional": True,
            "piped": True,
            "unrecorded": True,  # the query keeps it; run history keeps its size
        },
    )
    file: OutsidePath | None = field(
        default=None,
        metadata={
            "help": "A UTF-8 file with the SQL, instead of the SQL itself: read as it is, so no "
            "shell changes it.",
            "outside": Outside(),
        },
    )
    engine: Engine = field(
        metadata={
            "help": "What it is written for: a platform, and the query runs only with a profile on "
            "it; or lakes, the lake tables of this level, which needs no profile."
        }
    )
    description: str | None = field(
        default=None,
        metadata={
            "help": "What it is for, replacing what it says (default: kept; '' clears it).",
            "unrecorded": True,
        },
    )
    secret: list[str] | None = field(
        default=None,
        metadata={
            "help": "The binds whose value is a secret, so that what is typed for them is never "
            "kept, beside those that are named like one (default: those that were; '' for none).",
            "unrecorded": True,  # it may be anything
        },
    )
    after: int | None = field(
        default=None,
        metadata={
            "help": "The revision this text was made from: the save is refused when another one "
            "is the latest by now. 0: only as a new query (default: save it in any case)."
        },
    )
    of: str | None = field(
        default=None,
        metadata={
            "help": "The id of the query the text was typed for: the save is refused when another "
            "one has the name by now (default: whichever has it).",
            "unrecorded": True,  # it may be anything, as a draft's `of`
        },
    )
    draft: str | None = field(
        default=None,
        metadata={
            "help": "The draft the text was typed as, which the save drops: new, or another "
            "query's id (default: the query's own).",
            "unrecorded": True,
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only say whether it would be saved, and as what."}
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        if (self.sql is None) == (self.file is None):
            raise _invalid(
                "give the SQL (`sql`) or the file it is in (`file`)"
                + (", not both" if self.sql is not None else ""),
                "A file is read as it is, in UTF-8: toft query save NAME --file FILE --engine "
                "ENGINE",
            )
        if self.after is not None and self.after < 0:
            raise _invalid(
                "`after` is below 0",
                "Give the number of the revision the text was made from, or 0 for a new query.",
            )


def _of() -> Any:
    return field(
        metadata={
            "help": "The query's id, as show and drafts give it; new, a query that is not there "
            "yet; or scratch, the text of the console's Scratch page.",
            "positional": True,
            "unrecorded": True,  # an id is checked by nothing yet: it may be anything
        }
    )


@dataclass(frozen=True, kw_only=True)
class DraftParams(Writing):
    of: str = _of()
    sql: str | None = field(
        default=None,
        metadata={
            "help": "The SQL as it was typed, half a statement too.",
            "positional": True,
            "piped": True,
            "unrecorded": True,
        },
    )
    discard: bool = field(
        default=False,
        metadata={"help": "Throw the draft away, for good and unasked, instead of a text."},
    )
    after: int | None = field(
        default=None,
        metadata={
            "help": "The query's latest revision when the text was begun (default: the one now)."
        },
    )
    rev: int | None = field(
        default=None,
        metadata={"help": "The revision whose text it began as (default: the same)."},
    )
    name: str | None = field(
        default=None,
        metadata={"help": "Of the new query: the name typed for it.", "unrecorded": True},
    )
    engine: Engine | None = field(
        default=None,
        metadata={"help": "Of new and of scratch: what it is written for, a platform or lakes."},
    )
    description: str | None = field(
        default=None, metadata={"help": "Of the new query: what it is for.", "unrecorded": True}
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        if (self.sql is None) != self.discard:
            raise _invalid(
                "give the text that was typed (`sql`), or say `discard`"
                + (", not both" if self.discard else ""),
                "Keep a text: toft query draft ID SQL. Throw the draft away: toft query draft ID "
                "--discard --base N.",
            )
        for name in ("after", "rev"):
            if (number := getattr(self, name)) is not None and not 0 < number <= NUMBER_MAX:
                raise _invalid(f"`{name}` is no revision", "Revisions are numbered from 1.")


@dataclass(frozen=True, kw_only=True)
class RememberParams(Params):
    of: str = _of()
    profile: str | None = field(default=None, metadata={"help": "The profile it was run with."})
    size: int | None = field(default=None, metadata={"help": "How many rows at a time."})
    kinds: Mapping[str, Kind] = field(
        default_factory=dict,
        metadata={
            "help": "How the value of each bind was typed (text, number, date or yes_no), by the "
            "bind's name; never the value.",
            "unrecorded": True,
        },
    )
    values: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "What was typed for each bind, by its name, for the query's own catalog alone: "
            "text, a number, true/false or null. None of a secret one is kept.",
            "unrecorded": True,
        },
    )

    def __post_init__(self) -> None:
        if self.profile is not None:
            validate_row_name(self.profile, "the profile's name")
        if self.size is not None and not 0 < self.size <= NUMBER_MAX:
            raise _invalid("`size` is no number of rows", "Pass 1 or more.")
        if with_credentials(None, None, [("profile", self.profile), *((n, n) for n in self.kinds)]):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "SECRET_IN_TEXT",
                "a bind's name in `kinds`, or `profile`, holds what looks like a password or a "
                "token, so nothing was kept",
                "Pass the binds' names as the query's SQL has them, and never a value.",
            )
        for place, value in enumerate(self.values.values(), start=1):
            if not (value is None or isinstance(value, str | int | float)):
                raise _invalid(
                    f"value {place} of `values` is none that a bind takes",
                    "Pass a text, a number, true/false or null.",
                )
            if isinstance(value, float) and not math.isfinite(value):
                raise _invalid(
                    f"value {place} of `values` is no finite number, and JSON has none such",
                    "Leave it out, or pass null.",
                )
        names = [*self.kinds, *self.values]
        if max(len(self.kinds), len(self.values)) > KINDS_MAX or any(
            len(name) > BIND_MAX for name in names
        ):
            raise _invalid(
                f"`kinds` or `values` has over {KINDS_MAX:,} binds, or a name over {BIND_MAX} "
                "characters",
                "Pass those the query's SQL names.",
            )


@dataclass(frozen=True, kw_only=True)
class DraftsParams(Params):
    pass


@dataclass(frozen=True, kw_only=True)
class TypedParams(Params):
    of: str = _of()


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    name: str = _name()
    rev: int | None = _rev()
    limit: int = field(
        default=SHOWN_REVISIONS,
        metadata={"help": f"List at most this many revisions (default {SHOWN_REVISIONS})."},
    )
    brief: bool = field(
        default=False,
        metadata={
            "help": "Only the query itself: not what was typed for its binds last, how its runs "
            "went, nor who uses it."
        },
    )


@dataclass(frozen=True, kw_only=True)
class ForgetParams(Params):
    name: str = _name(OWN_NAME_HELP)


@dataclass(frozen=True, kw_only=True)
class TextParams(Params):
    name: str = _name()
    rev: int | None = _rev()


def _compared(help: str) -> Any:
    return field(metadata={"help": help, "positional": True, "revision_of": "name"})


@dataclass(frozen=True, kw_only=True)
class DiffParams(Params):
    name: str = _name()
    a: int = _compared("The revision to compare from.")
    b: int = _compared("The revision to compare it with.")


def _edited() -> Any:
    return field(
        metadata={
            "help": "An edited text, as it is typed: nothing keeps it.",
            "unrecorded": True,  # run history keeps its size
        }
    )


@dataclass(frozen=True, kw_only=True)
class CompareParams(Params):
    name: str = _name()
    sql: str = _edited()
    rev: int | None = _rev()


@dataclass(frozen=True, kw_only=True)
class BindsParams(Params):
    sql: str = _edited()
    engine: Engine = field(metadata={"help": "What it is written for, a platform or lakes."})


@dataclass(frozen=True, kw_only=True)
class RenameParams(Params):
    name: str = _name(OWN_NAME_HELP)
    to: str = field(metadata={"help": "Its new name.", "positional": True})


def _wide(more: str = "") -> Any:
    return field(
        default=False,
        metadata={
            "help": "More columns: how many lines the last change added and removed, and the "
            f"first of them{more}. A narrow terminal then has them all too."
        },
    )


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    wide: bool = _wide()
    brief: bool = field(
        default=False,
        metadata={
            "help": "Only the queries themselves: not where they run, how that went, nor whether "
            "they are pinned."
        },
    )


@dataclass(frozen=True, kw_only=True)
class SearchParams(Params):
    text: str = field(
        metadata={
            "help": "The words to look for in the names, descriptions, tags and SQL; each must "
            "match, in any case and with or without its marks. A word that starts with - "
            "goes after --: search -- -x.",
            "positional": True,
            "unrecorded": True,
        }
    )
    part: bool = field(
        default=False,
        metadata={"help": "The start of a word of the SQL is enough, as while you type."},
    )
    sql: bool = field(
        default=False,
        metadata={
            "help": "Look in the SQL alone, the best match there first: a query that is only "
            "called so, or described so, is left out."
        },
    )
    level: Literal["tenant", "personal"] | None = field(
        default=None,
        metadata={"help": "Only this level's (default: from a tenant, personal's too)."},
    )
    limit: int = field(default=20, metadata={"help": "At most this many (default 20)."})
    wide: bool = _wide(", and the line of the SQL that holds the words, without a secret in it")
    ids: list[str] | None = field(
        default=None,
        metadata={"help": "Look among these queries alone, by their ids (default: all of them)."},
    )


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    repair: bool = field(
        default=False,
        metadata={"help": "Fix what is found; without it, only list it and how to fix it."},
    )


@dataclass(frozen=True, kw_only=True)
class FetchParams(Params):
    """What every fetch of a saved query takes; each verb adds the own params it has in db and
    dataset."""

    name: str = _name("The query to run: one of this level's own.")
    profile: str | None = field(
        default=None,
        metadata={
            "help": "The profile to run it with, on the query's own platform. A query over the "
            "lakes takes none.",
            "positional": True,
            "complete": "profile",
            "ask_after": (PROFILE_REQUIRED,),  # only the query says whether it needs one
        },
    )
    binds: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "A value for each bind the SQL declares, by name, e.g. region=EU: text, "
            f"numbers, true/false or null. {BIND_WORDS_HELP}",
            "day_words": "today",
        },
    )
    today: str | None = field(default=None, metadata={"help": TODAY_HELP})
    rev: int | None = _rev()
    id: str | None = field(
        default=None,
        metadata={
            "help": "The query's id, as save and show give it: the run is refused when `name` is "
            "another query's by now.",
            "revision_of": "name",
            "is_id": True,
        },
    )
    seen: int | None = _seen()

    @property
    def revision(self) -> int | None:
        """The one that runs; None: the latest."""
        return self.seen if self.rev is None else self.rev

    def __post_init__(self) -> None:
        if self.rev is not None and self.seen is not None:
            raise _invalid(
                "give `rev` or `seen`, not both: each says which revision runs",
                "Leave out `seen` to run revision `rev`.",
            )
        refuse_today(self.today)


def _fetch_params(verb: type[FetchOne] | type[FetchMany] | type[FetchAll]) -> type[FetchParams]:
    """`FetchParams` with the params db's `verb` adds (`max_rows`, `to`, `size` ...): the same
    fields, so a saved query is read with everything its SQL is."""
    return dataclasses.make_dataclass(
        f"{verb.__name__}Params",
        verb.own_fields(),
        bases=(FetchParams,),
        frozen=True,
        kw_only=True,
        module=__name__,
    )


FetchOneParams = _fetch_params(FetchOne)
FetchManyParams = _fetch_params(FetchMany)
FetchAllParams = _fetch_params(FetchAll)
