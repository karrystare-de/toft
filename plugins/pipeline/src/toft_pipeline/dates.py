"""Date words in a pipeline: `@yesterday` as the value of a variable or of a source's bind, in the
document or given for a run, and `{date}` in the path of a file it reads.

**A run has one day** (`Asked.today`), and everything in it is worked out from that: what its SQL is
bound to, what its sources are asked, the file it reads. It is the day the call was planned on by
this computer (`Planner.planned_at`, which the run and a job's ticket carry too), or the one the
call gives as `today`. Nothing here reads a clock.

**What is a word.** A document has no type for a date: one is a text, `"2026-12-24"`. So a word in
the document stands for a day, as no other text there does (`own_day`), and a word given for a run
does where the document's own value is a day, a word or null (`given_days`). In a variable of any
other text `@today` is that text. A run binds the day as the text a person would type.

Light: no driver."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from toft.core.days import YEARS, almost_date_word, date_word, date_words, day_of_word
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import SHORTCUT_WORDS
from toft_pipeline._common import refused
from toft_pipeline.ops import OPS, Op

if TYPE_CHECKING:
    from toft_pipeline.document import PipelineDocument, Step

TODAY = "@today"
IN_PATH = "{date}"  # as `to_dir` and `to_name` have it, for the day of the run
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_MOMENT = re.compile(rf"{_DAY.pattern}[T ][0-9]{{2}}:.*", re.DOTALL)


@dataclass(frozen=True, order=True)
class Dated:
    """A date word of a run, and its day there: of the variable or the bind `name`, or, as
    `{date}`, of the file that the step `name` reads."""

    name: str
    word: str
    day: str

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "word": self.word, "day": self.day}


# -- the day of a run ------------------------------------------------------------------------


def run_day(today: str | None, planned_at: datetime) -> date:
    """The day of a run that was planned at `planned_at` and given `today`."""
    if today is None or date_word(today) == TODAY:
        return planned_at.date()
    return date.fromisoformat(today)


def refuse_today(today: str | None) -> None:
    """Refuse a `today` that is no day."""
    if today is None or date_word(today) == TODAY:
        return
    if _DAY.fullmatch(today):
        try:
            if date.fromisoformat(today).year in YEARS:
                return
        except ValueError:  # 2026-02-30
            pass
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_PARAMS",
        "`today` is no day",
        "Write it as 2026-12-24. Leave it out for the day this computer has as the run is planned.",
    )


# -- words in a document ---------------------------------------------------------------------


def own_word(value: Any) -> str | None:
    """The date word that a value in a document is, or None."""
    return date_word(value) if isinstance(value, str) else None


def refuse_slip(value: Any, what: str, who: str = "") -> None:
    """Refuse a text in a document that is a date word but for a slip, of `what`: it would be
    compared as a text, and no row has it. Another text that begins with @ is one."""
    for text in value if isinstance(value, list | tuple) else (value,):
        if isinstance(text, str) and almost_date_word(text):
            raise refused(
                f"{what} is one slip away from a date word, and is none",
                f"The date words are {date_words(text)}. A text that is so like one can't be a "
                "value in a document.",
                who,
            )


def own_days(name: str, value: Any, today: date) -> tuple[Any, list[Dated]]:
    """`value`, which the document has for `name`, with the day of each date word in it."""
    if isinstance(value, list | tuple):
        each = [own_days(name, one, today) for one in value]
        return [one for one, _ in each], [dated for _, found in each for dated in found]
    word = own_word(value)
    if word is None:
        return value, []
    dated = _dated(name, word, today)
    return dated.day, [dated]


def file_days(steps: Iterable[Step], today: date) -> list[Dated]:
    """The day in the path of each file that `steps` read by it."""
    return [Dated(str(s.id), IN_PATH, today.isoformat()) for s in steps if _path_has_day(s)]


def on_day(op: Op, args: Any, today: date) -> Any:
    """A step's `args`, read, with the day in the path of the file it reads."""
    path = None if op.dated is None else getattr(args, op.dated)
    if op.dated is None or path is None or IN_PATH not in path:
        return args
    return dataclasses.replace(args, **{op.dated: path.replace(IN_PATH, today.isoformat())})


def _path_has_day(step: Step) -> bool:
    op = OPS.get(step.op)
    path = step.args.get(op.dated) if op is not None and op.dated is not None else None
    return isinstance(path, str) and IN_PATH in path


def has_dates(document: PipelineDocument) -> bool:
    """Whether a document has a date word, or `{date}` in the path of a file. A toft that knows
    neither would take each for a text (`PipelineDocument.schema_version`)."""
    if any(map(_has_word, document.vars.values())):
        return True
    for step in document.steps:
        op = OPS.get(step.op)
        if op is None:
            continue
        binds = step.args.get(op.binds) if op.binds is not None else None
        if isinstance(binds, Mapping) and any(map(_has_word, binds.values())):
            return True
        made = step.made
        if _path_has_day(step) or (made and made.constant and _has_word(made.value)):
            return True
    return False


def _has_word(value: Any) -> bool:
    return any(map(own_word, value if isinstance(value, list | tuple) else (value,)))


# -- words given for a run -------------------------------------------------------------------


def given_days(
    name: str, value: Any, own: Iterable[Any], today: date, what: str = "variable"
) -> tuple[Any, list[Dated]]:
    """`value`, given for the variable or the bind (`what`) `name`, with the day of each date word
    in it. `own`: what the document has for it, which says whether it is a date. A text that
    begins with @ and is no date word is refused for a date, and for one that may be any."""
    if isinstance(value, list | tuple):
        each = [given_days(name, one, own, today, what) for one in value]
        return [one for one, _ in each], [dated for _, found in each for dated in found]
    if not isinstance(value, str) or not value.lstrip().startswith("@"):
        return value, []
    known = [one for one in own if one is not None]
    if known and not any(_is_day(one) for one in known):
        if not all(isinstance(one, str) and _MOMENT.fullmatch(one) for one in known):
            return value, []  # a text, or what a number is refused as
        raise _refused(
            f"the {what} `{name}` is a moment in the document, and was given a word with an @",
            "A date word is a whole day. Give the moment itself, such as 2026-12-24 06:00.",
        )
    word = date_word(value)
    if word is None:
        raise _no_word(name, value, what, unsure=not known)
    dated = _dated(name, word, today)
    return dated.day, [dated]


def words_given(value: Any) -> Any:
    """The date words that a value is, as toft writes them: one, or a list of them; None when it
    is another value, or has one in it."""
    if isinstance(value, list | tuple):
        words = [own_word(one) for one in value]
        return words if words and all(words) else None
    return own_word(value)


def _is_day(value: Any) -> bool:
    return isinstance(value, str) and (own_word(value) or _DAY.fullmatch(value)) is not None


def _dated(name: str, word: str, today: date) -> Dated:
    day = day_of_word(word, today)
    if day is None:
        raise _refused(
            f"the date word of `{name}` goes back to before {YEARS.start}",
            "Give fewer days, as in @today-7, or the day itself, such as 2026-12-24.",
        )
    return Dated(name, word, day.isoformat())


def _no_word(name: str, given: str, what: str, *, unsure: bool) -> HandlerError:
    """The refusal of a text with an @ that is no date word, with the ones there are: the nearest
    first. It never says what was given, but for a word of toft's own."""
    word = given.strip().lower()
    takes = f"the {what} `{name}` " + ("takes a date word" if unsure else "is a date")
    if word in SHORTCUT_WORDS:
        message = f"{word} stands for a name, and {takes}"
    else:
        message = f"{takes}, and was given a text with an @ that is no date word"
    hint = f"The date words are {date_words(given)}; or give the day itself, such as 2026-12-24."
    if unsure:
        hint += " For another text with an @, give it a text as its value in the document."
    return _refused(message, hint)


def _refused(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_VARIABLE", message, hint)
