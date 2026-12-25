"""A day as a person types one (`24 Dec`, `fri`, `tomorrow`, `2026-12-24`), by itself or at the
end of a line, and how toft writes one. Which day today is belongs to whoever asks: it is the
owner's own, at their computer, never UTC's, so nothing here reads a clock."""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

from toft.core.errors import ErrorCategory, HandlerError

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_LONG_WEEKDAYS = tuple(day.casefold() for day in calendar.day_name)
MONTHS = tuple(calendar.month_abbr[1:])
_LONG_MONTHS = tuple(month.casefold() for month in calendar.month_name[1:])
YEARS = range(1900, 3000)  # any other is a slip of the keys: 0026, 20266
JUST_WENT = timedelta(days=60)  # a day typed without its year that is longer ago is next year's
_TYPED_MAX = 40  # no day takes more to type
DAY_HINT = "Write it as 24 Dec, 2026-12-24, fri, tomorrow or next week."

_ISO = re.compile(r"([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})")
_TYPED = re.compile(r"(?:([a-z]{3,}) )?([0-9]{1,2}) ([a-z]{3,})(?: ([0-9]{4}))?")
_NEXT_WEEK = "next week"
_WORDS_MAX = 4  # of a day: `fri 24 Dec 2027`
# short names of weekdays that are words without a mark in Vietnamese too: `cá thu` is a fish
_ALSO_VIETNAMESE = ("mon", "sun", "thu")


def parse_day(text: str, field: str, today: date) -> date:
    """The day `text` says: `today`, `tomorrow`, `next week` (its Monday), a weekday (the next
    one after today), `24 Dec` with or without a weekday and a year, or `2026-12-24`, in any
    case. INVALID_PARAMS for anything else, also for a weekday that is not the date's; the message
    names the field, never what was given."""
    words = _words(text[: _TYPED_MAX + 1])
    if words == "today":
        return today
    if words == "tomorrow":
        return today + timedelta(days=1)
    if words == _NEXT_WEEK:
        return monday(today) + timedelta(days=7)
    if (weekday := _starting(words, _LONG_WEEKDAYS)) is not None:
        return today + timedelta(days=(weekday - today.weekday() - 1) % 7 + 1)
    iso, typed = _ISO.fullmatch(words), _TYPED.fullmatch(words)
    if len(text) > _TYPED_MAX or iso is None and typed is None:
        raise _no_day(field)
    if iso is not None:
        return _day(int(iso[1]), int(iso[2]), int(iso[3]), field)
    assert typed is not None
    month = _starting(typed[3], _LONG_MONTHS)
    weekday = _starting(typed[1] or "", _LONG_WEEKDAYS)
    if month is None or (typed[1] and weekday is None):
        raise _no_day(field)
    if typed[4]:
        year = int(typed[4])
    else:  # is this year's long past? then it is next year's
        near = date(today.year, month + 1, min(max(int(typed[2]), 1), 28))
        year = today.year + (near < today - JUST_WENT)
    day = _day(year, month + 1, int(typed[2]), field)
    if weekday not in (None, day.weekday()):
        raise _invalid(
            f"`{field}`: its weekday is not the date's",
            f"That date is {day_text(day)}: correct one of the two, or leave the weekday out.",
        )
    return day


def day_at_end(line: str, today: date) -> tuple[int, date] | None:
    """The day that ends `line` (in NFC), as `parse_day` reads one, with where in the line its
    words begin; None when it ends in none, and where that is in doubt:

    - a word that is a day by itself (`fri`, `today`) is one in small letters only: with a capital
      it may be a name (`USA Today`, `Black Friday`);
    - in a line with letters that English has not got, `mon`, `sun` and `thu` may be words of it;
    - of a weekday beside a date that is another one's, one is a slip."""
    line = line.rstrip()
    after = max(0, len(line) - _TYPED_MAX)  # none begins before it
    words = list(re.finditer(r"\S+", line[after:]))[-_WORDS_MAX:]
    for first in words:
        start = after + first.start()
        text = line[start:]
        if start and not line[start - 1].isspace():
            continue  # the word that `after` cut
        typed = _words(text)
        dated = _is_dated(typed)
        if not text.isascii() or not (dated or _is_day_word(typed)):
            continue
        if typed.split(" ")[0] in _ALSO_VIETNAMESE and _is_foreign(line[:start]):
            continue
        if not dated and text != text.lower():
            return None
        try:
            return start, parse_day(text, "day", today)
        except HandlerError:
            return None
    return None


def _words(text: str) -> str:
    return " ".join(re.sub("[.,]", " ", text).casefold().split())


def _is_day_word(words: str) -> bool:
    known = ("today", "tomorrow", _NEXT_WEEK)
    return words in known or _starting(words, _LONG_WEEKDAYS) is not None


def _is_dated(words: str) -> bool:
    """Whether `words` are written as a date, with a month there is; not whether there is that
    day."""
    if _ISO.fullmatch(words):
        return True
    typed = _TYPED.fullmatch(words)
    if typed is None or _starting(typed[3], _LONG_MONTHS) is None:
        return False
    return not typed[1] or _starting(typed[1], _LONG_WEEKDAYS) is not None


def _is_foreign(text: str) -> bool:
    return any(c.isalpha() and not c.isascii() for c in text)


def _starting(word: str, names: tuple[str, ...]) -> int | None:
    """Which of `names` starts with `word`, three letters of it or more."""
    if len(word) < 3:
        return None
    return next((at for at, name in enumerate(names) if name.startswith(word)), None)


def _day(year: int, month: int, day: int, field: str) -> date:
    if year not in YEARS or not 1 <= month <= 12:
        raise _no_day(field)
    last = calendar.monthrange(year, month)[1]
    if not 1 <= day <= last:
        raise _invalid(
            f"`{field}`: that month has no such day",
            f"{calendar.month_name[month]} {year} ends on {day_text(date(year, month, last))}.",
        )
    return date(year, month, day)


def _no_day(field: str) -> HandlerError:
    return _invalid(f"`{field}` is no day", DAY_HINT)


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def monday(day: date) -> date:
    """The Monday of the week `day` is in."""
    return day - timedelta(days=day.weekday())


def month_day(day: date) -> str:
    """`21 Dec`, in English whatever the computer's language."""
    return f"{day.day} {MONTHS[day.month - 1]}"


def day_text(day: date) -> str:
    """`Mon 21 Dec 2026`."""
    return f"{WEEKDAYS[day.weekday()]} {month_day(day)} {day.year}"
