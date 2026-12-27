"""Date words in a pipeline: `@yesterday` as the value of a variable or of a source's bind, in the
document or given for a run, and `{date}` in the path of a file it reads.

**A run has one day** (`Asked.today`), and everything in it is worked out from that: what its SQL is
bound to, what its sources are asked, the file it reads. It is its param `today`: the day the call
gives, or else the day it was made on, which the Dispatcher puts there before anything else is done
(`toft.core.params.on_day`), so its plan, its job and run history all have it. Nothing here reads a
clock.

**What is a word.** A document has no type for a date: one is a text, `"2026-12-24"`. So a word in
the document stands for a day, as no other text there does (`own_days`). A variable whose own value
is a day or a word is a date, and a run gives it a day, a word or null, and nothing else: any other
text matches no row, and says nothing (`given_days`). Of one whose own value is null, and of a
slice's, nobody knows what it is: a word is one there. In a variable of any other text `@today` is
that text. A run binds the day as the text a person would type.

**A text that looks like a word** is written with one @ more where a word would be one: `@@today` is
the text `@today`, and so is `{{date}}` the letters `{date}` in a path. Documents have words since
schema version 2. What one of version 1 has are texts, so it is read as the same document in version
2, which writes them so (`of_version_1`).

Light: no driver."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from toft.core.days import (
    TODAY,
    YEARS,
    almost_date_word,
    date_word,
    date_words,
    day_of_word,
    wrong_word,
)
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import SHORTCUT_WORDS
from toft_pipeline._common import refused
from toft_pipeline.ops import OPS, Op

if TYPE_CHECKING:
    from toft_pipeline.document import PipelineDocument, Step

IN_PATH = "{date}"  # as `to_dir` and `to_name` have it, for the day of the run
_BRACES = re.compile(r"\{(date|time|run_id)\}")  # what the name of a file that is written may have
# the same in the path of one that is read: with braces of its own around it, it is those letters
_IN_PATH = re.compile(rf"\{{{_BRACES.pattern}\}}|{_BRACES.pattern}")
_OWN_AT = re.compile(r"(\s*)@(?=@)")
_IT_SELF = "For that very text, write it with one more @ before it, as in @@name."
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


def run_day(today: str | None) -> date:
    """The day of a run, of its param `today`."""
    assert today is not None  # the Dispatcher gives each call its day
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
        "Write it as 2026-12-24. Leave it out for the day this computer has as the run is called.",
        param="today",
    )


# -- words in a document ---------------------------------------------------------------------


def own_word(value: Any) -> str | None:
    """The date word that a value in a document is, or None."""
    return date_word(value) if isinstance(value, str) else None


def own_text(value: Any) -> Any:
    """`value`, which a document has, or each one in it, without the @ that says that it is a text
    (`@@today`). A date word is one still."""
    if isinstance(value, list | tuple):
        return [own_text(one) for one in value]
    return _OWN_AT.sub(r"\1", value, count=1) if _says_text(value) else value


def is_date(value: Any) -> bool:
    """Whether a variable or a bind with this value in the document is a date, or a list of them:
    each is a day or a date word, but for a null."""
    known = [one for one in _each(value) if one is not None]
    return bool(known) and all(map(_is_day, known))


def refuse_slip(value: Any, what: str, who: str = "") -> None:
    """Refuse a text in a document that is a date word but for a slip, of `what`: it would be
    compared as a text, and no row has it. Another text that begins with @ is one."""
    for text in _each(value):
        if isinstance(text, str) and almost_date_word(text):
            raise refused(
                f"{what} is one slip away from a date word, and is none",
                f"The date words are {date_words(text)}. {_IT_SELF}",
                who,
            )


def refuse_name_of_written(path: Any, who: str) -> None:
    """Refuse `{time}` and `{run_id}` in the path of a file that is read."""
    if isinstance(path, str) and _in_path(path) - {IN_PATH}:
        raise refused(
            "`path` takes {date} alone, the day of the run",
            "{time} and {run_id} are of a file that a run writes, and this one is there. A name "
            "that has these very letters is written with two braces, as in {{time}}.",
            who,
        )


def own_days(name: str, value: Any, today: date) -> tuple[Any, list[Dated]]:
    """`value`, which the document has for `name`, with the day of each date word in it, and each
    text as it is meant."""
    if isinstance(value, list | tuple):
        each = [own_days(name, one, today) for one in value]
        return [one for one, _ in each], [dated for _, found in each for dated in found]
    word = own_word(value)
    if word is None:
        return own_text(value), []
    dated = _dated(name, word, today)
    return dated.day, [dated]


def file_days(steps: Iterable[Step], today: date) -> list[Dated]:
    """The day in the path of each file that `steps` read by it."""
    return [Dated(str(s.id), IN_PATH, today.isoformat()) for s in steps if _path_has_day(s)]


def on_day(op: Op, args: Any, today: date) -> Any:
    """A step's `args`, read, with the day in the path of the file it reads."""
    path = None if op.dated is None else getattr(args, op.dated)
    if op.dated is None or path is None or not _IN_PATH.search(path):
        return args
    return dataclasses.replace(args, **{op.dated: path_letters(path, today.isoformat())})


def path_letters(path: str, day: str = IN_PATH) -> str:
    """The path of a file that is read, with `day` for each `{date}` in it, and the letters of what
    has braces of its own."""

    def meant(found: re.Match[str]) -> str:
        if found[1]:
            return f"{{{found[1]}}}"
        return day if found[0] == IN_PATH else found[0]

    return _IN_PATH.sub(meant, path)


def path_as_letters(path: str) -> str:
    """The path of a file that has `{date}` in its own name, as a document writes it: with braces
    of its own around those letters."""
    return _BRACES.sub(r"{{\1}}", path)


def _in_path(path: str) -> set[str]:
    """What stands in `path` for something else than itself."""
    return {found[0] for found in _IN_PATH.finditer(path) if not found[1]}


def _path_has_day(step: Step) -> bool:
    op = OPS.get(step.op)
    path = step.args.get(op.dated) if op is not None and op.dated is not None else None
    return isinstance(path, str) and IN_PATH in _in_path(path)


# -- a document of schema version 1 ----------------------------------------------------------


def has_dates(document: PipelineDocument) -> bool:
    """Whether a document has what version 1 has for a text and version 2 for something else: a date
    word, `{date}` in the path of a file, or a text that says that it is none. A toft that knows
    version 1 alone has to refuse it (`PipelineDocument.schema_version`)."""
    return bool(of_version_1(document)[1])


def of_version_1(document: PipelineDocument) -> tuple[PipelineDocument, list[str]]:
    """`document`, whose texts are all what they say, as one of version 2 writes them; and where the
    ones are that it writes another way: each variable, bind and path."""
    changed: list[str] = []
    vars = {}
    for name, value in document.vars.items():
        vars[name] = _as_texts(value)
        if vars[name] != value:
            changed.append(f"the variable `{name}`")
    steps = [_step_of_version_1(step, changed) for step in document.steps]
    if not changed:
        return document, []
    return dataclasses.replace(document, vars=vars, steps=steps), changed


def _step_of_version_1(step: Step, changed: list[str]) -> Step:
    op, args = OPS.get(step.op), dict(step.args)
    if op is None:
        return step
    if op.binds is not None and isinstance(binds := args.get(op.binds), Mapping):
        args[op.binds] = {name: _as_texts(value) for name, value in binds.items()}
        same = args[op.binds]
        changed += [f"the bind `{n}` of `{step.id}`" for n, v in binds.items() if same[n] != v]
    if step.made is not None and step.made.constant:
        args["value"] = _as_texts(step.made.value)
        if args["value"] != step.made.value:
            changed.append(f"the variable `{step.made.name}`")
    if op.dated is not None and isinstance(path := args.get(op.dated), str):
        args[op.dated] = path_as_letters(path)
        if args[op.dated] != path:
            changed.append(f"the `{op.dated}` of `{step.id}`")
    return step if args == step.args else dataclasses.replace(step, args=args)


def _as_texts(value: Any) -> Any:
    """`value`, or each one in it, so written that a document of version 2 has the text itself."""
    if isinstance(value, list | tuple):
        return type(value)(_as_texts(one) for one in value)
    if isinstance(value, str) and (
        date_word(value) or almost_date_word(value) or _says_text(value)
    ):
        return value.replace("@", "@@", 1)
    return value


def _says_text(value: Any) -> bool:
    return isinstance(value, str) and _OWN_AT.match(value) is not None


def _each(value: Any) -> Iterable[Any]:
    return value if isinstance(value, list | tuple) else (value,)


# -- words given for a run -------------------------------------------------------------------


def given_days(
    name: str,
    value: Any,
    own: Iterable[Any],
    today: date,
    what: str = "variable",
    *,
    cut: bool = False,
) -> tuple[Any, list[Dated]]:
    """`value`, given for the variable or the bind (`what`) `name`, with the day of each date word
    in it. `own`: what the document has for it, which says whether it is a date (`is_date`): that
    takes a day, a date word or null. Where nobody knows, a word is one, and another text with an @
    is refused, as it is most likely a slip of one; of a slice's variable (`cut`), whose rows are
    texts as often, a slip alone is."""
    if isinstance(value, list | tuple):
        each = [given_days(name, one, own, today, what, cut=cut) for one in value]
        return [one for one, _ in each], [dated for _, found in each for dated in found]
    known = [one for one in own if one is not None]
    word = date_word(value) if isinstance(value, str) else None
    if is_date(known):
        if word is None and value is not None and not _a_day(value):
            raise _no_day(name, value, what)
    elif not isinstance(value, str) or not value.lstrip().startswith("@"):
        return value, []
    elif known and not any(map(_is_day, known)):
        if not all(isinstance(one, str) and _MOMENT.fullmatch(one) for one in known):
            return value, []  # a text, or what a number is refused as
        raise wrong_word(
            _known(value) or TODAY,
            f"the {what} `{name}` is a moment in the document",
            "A date word is a whole day. Give the moment itself, such as 2026-12-24 06:00.",
        )
    elif word is None:
        if _says_text(value):
            return own_text(value), []
        if not cut or almost_date_word(value):
            raise _no_word(name, value, what, unsure=True)
    if word is None:
        return value, []
    dated = _dated(name, word, today)
    return dated.day, [dated]


def _is_day(value: Any) -> bool:
    return isinstance(value, str) and (own_word(value) or _DAY.fullmatch(value)) is not None


def _a_day(value: Any) -> bool:
    """Whether a value given for a date is a day there is: as the text a document has it as, or, in
    Python, a date."""
    if isinstance(value, date):
        return not isinstance(value, datetime)
    try:
        return isinstance(value, str) and bool(_DAY.fullmatch(value) and date.fromisoformat(value))
    except ValueError:  # 2026-02-30
        return False


def _dated(name: str, word: str, today: date) -> Dated:
    day = day_of_word(word, today)
    if day is None:
        raise _refused(
            f"the date word of `{name}` goes back to before {YEARS.start}",
            "Give fewer days, as in @today-7, or the day itself, such as 2026-12-24.",
        )
    return Dated(name, word, day.isoformat())


def _no_day(name: str, given: Any, what: str) -> HandlerError:
    """The refusal of what is no day for a date: a run would compare it with one, find no row and
    say nothing, or empty the table it writes."""
    if isinstance(given, str) and given.lstrip().startswith("@"):
        return _no_word(name, given, what, unsure=False)
    near = f"@{given.strip()}" if isinstance(given, str) else ""
    return _refused(
        f"the {what} `{name}` is a date, and was given what is no day",
        f"Give a day as 2026-12-24, or a date word: {date_words(near)}.",
    )


def _no_word(name: str, given: str, what: str, *, unsure: bool) -> HandlerError:
    """The refusal of a text with an @ that is no date word, with the ones there are: the nearest
    first. It never says what was given, but for a word of toft's own."""
    takes = f"the {what} `{name}` " + ("takes a date word" if unsure else "is a date")
    hint = f"The date words are {date_words(given)}; or give the day itself, such as 2026-12-24."
    if unsure:
        hint += f" {_IT_SELF}"
    if (word := _known(given)) is not None:
        return wrong_word(word, takes, hint)
    return _refused(f"{takes}, and was given a text with an @ that is no date word", hint)


def _known(given: str) -> str | None:
    """The word of toft's for a name that `given` is."""
    return word if (word := given.strip().lower()) in SHORTCUT_WORDS else None


def _refused(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_VARIABLE", message, hint)
