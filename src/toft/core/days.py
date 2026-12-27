"""A day as a person types one (`24 Dec`, `fri`, `tomorrow`, `2026-12-24`), by itself or at the
end of a line, and how toft writes one; and a date word (`@yesterday`), which stands for another
day each day, for what runs again and again. Which day today is belongs to whoever asks: it is the
owner's own, at their computer, never UTC's, so nothing here reads a clock. When a day began there
is known here (`begins`)."""

from __future__ import annotations

import calendar
import difflib
import re
from datetime import date, datetime, time, timedelta

from toft.core.errors import ErrorCategory, HandlerError

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_LONG_WEEKDAYS = tuple(day.casefold() for day in calendar.day_name)
MONTHS = tuple(calendar.month_abbr[1:])
_LONG_MONTHS = tuple(month.casefold() for month in calendar.month_name[1:])
YEARS = range(1900, 3000)  # any other is a slip of the keys: 0026, 20266
JUST_WENT = timedelta(days=60)  # a day typed without its year that is longer ago is next year's
HALF_A_YEAR = timedelta(days=183)  # of 366: the nearest one of a date is never farther away
_TYPED_MAX = 40  # no day takes more to type
DAY_HINT = "Write it as 24 Dec, 2026-12-24, fri, tomorrow or next week."
_NOT_HERE = f"The words with an @ are for a pipeline, whose runs work them out anew. {DAY_HINT}"

_ISO = re.compile(r"([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})")
_TYPED = re.compile(r"(?:([a-z]{3,}) )?([0-9]{1,2}) ([a-z]{3,})(?: ([0-9]{4}))?")
_NEXT_WEEK = "next week"
_WORDS_MAX = 4  # of a day: `fri 24 Dec 2027`
# short names of weekdays that are words without a mark in Vietnamese too: `cá thu` is a fish
_ALSO_VIETNAMESE = ("mon", "sun", "thu")

# The date words there are, each with what it stands for, as every help text and refusal says it
_WORDS_SAID = {
    "@today": "@today",
    "@yesterday": "@yesterday",
    "@today-7": "@today-7 (that many days ago)",
    "@month": "@month (the first of this month)",
    "@last-month": "@last-month (the first of last month)",
}
DATE_WORDS = tuple(_WORDS_SAID)
TODAY = DATE_WORDS[0]
_STEMS = ("@today", "@yesterday", "@month", "@last-month")
_AGO = re.compile(r"@today-([0-9]{1,6})")
_WORD_MAX = 30  # no date word takes more to type, blanks and all
_DASHES = re.compile(r"\s*[-\u2010-\u2015\u2212]\s*")  # an editor or a page makes one of a minus


def parse_day(text: str, field: str, today: date) -> date:
    """The day `text` says: `today`, `tomorrow`, `next week` (its Monday), a weekday (the next
    one after today), `24 Dec` with or without a weekday and a year, or `2026-12-24`, in any
    case. INVALID_PARAMS for anything else, also for a weekday that is not the date's; the message
    names the field, never what was given."""
    if date_word(text) is not None:
        raise wrong_word(text, f"`{field}` takes a day as one says it", _NOT_HERE)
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
    words begin. One without its year is the nearest of that date, before today or after it: who
    writes a date field means a day to come, but `Notes of the outage 28 Dec` in January says what
    was. None when the line ends in no day, and where that is in doubt:

    - a word that is a day by itself (`fri`, `today`) is one in small letters only: with a capital
      it may be a name (`USA Today`, `Black Friday`);
    - in a line with letters that English has not got, `mon`, `sun` and `thu` may be words of it;
    - of a weekday beside a date that is another one's, one is a slip;
    - 29 Feb, when none is near."""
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
        if (whole := _with_year(typed, today)) is None:
            return None
        try:
            return start, parse_day(whole, "day", today)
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


def _with_year(words: str, today: date) -> str | None:
    """`words` of a day, with the year of the nearest one when they are a date without it; None
    when that date is nowhere near."""
    typed = _TYPED.fullmatch(words)
    if typed is None or typed[4]:
        return words
    month = (_starting(typed[3], _LONG_MONTHS) or 0) + 1
    of_date = (_that_day(today.year + off, month, int(typed[2])) for off in (1, 0, -1))
    near = [day for day in of_date if day is not None and abs(day - today) <= HALF_A_YEAR]
    # of two that are as far away `min` takes the first: the one to come
    return f"{words} {min(near, key=lambda day: abs(day - today)).year}" if near else None


def _that_day(year: int, month: int, day: int) -> date | None:
    return date(year, month, day) if 1 <= day <= calendar.monthrange(year, month)[1] else None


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


def date_word(text: str) -> str | None:
    """The date word that `text` is, as toft writes it (`@today-7`); None for any other text. Its
    case is free, and so are blanks around it and around its minus."""
    word = _DASHES.sub("-", text[: _WORD_MAX + 1].strip().lower())
    if len(text.strip()) > _WORD_MAX or not word.isascii():
        return None
    ago = _AGO.fullmatch(word)
    return word if word in _STEMS else f"@today-{int(ago[1])}" if ago else None


def day_of_word(word: str, today: date) -> date | None:
    """The day that `word`, one of `date_word`'s, stands for when `today` is the day; None for one
    before 1900. `@month` is the first of the month, `@last-month` the first of the one before."""
    first = today.replace(day=1)
    if word == "@month":
        return first
    if word == "@last-month":
        return (first - timedelta(days=1)).replace(day=1)
    ago = _AGO.fullmatch(word)
    back = timedelta(days=int(ago[1]) if ago else word == "@yesterday")
    earliest = date(YEARS.start, 1, 1)
    return today - back if today - earliest >= back else None


def wrong_word(word: str, takes: str, hint: str) -> HandlerError:
    """The refusal of a word of toft's that begins with @ in the place of the other kind: a date
    word stands for a day, `@last` and `@last-run` for a name. `takes` says what goes there."""
    said = "a date word" if date_word(word) is not None else word
    kind = "day" if date_word(word) is not None else "name"
    message = f"{said} stands for a {kind}, and {takes}"
    return HandlerError(ErrorCategory.INVALID_INPUT, "WRONG_WORD", message, hint)


def almost_date_word(text: str) -> bool:
    """Whether `text` is meant for a date word and is none: one letter off, or one with what it does
    not take (`@today+1`). `@bob` is a text, and so is one with two of them (`@@today`): that is how
    a text that looks like a word is written."""
    word = _DASHES.sub("-", text[: _WORD_MAX + 1].strip().lower())
    if not re.match("@(?!@)", word) or len(text.strip()) > _WORD_MAX or date_word(text) is not None:
        return False
    return any(re.match(rf"{stem}\s*[+-]", word) or _one_off(word, stem) for stem in _STEMS)


def date_words(near: str = "") -> str:
    """The date words there are, with what they stand for: the ones like `near` first."""
    like = near.lower()[:_WORD_MAX]
    alike = {word: difflib.SequenceMatcher(None, like, word).ratio() for word in DATE_WORDS}
    return ", ".join(_WORDS_SAID[word] for word in sorted(DATE_WORDS, key=lambda w: -alike[w]))


def _one_off(text: str, word: str) -> bool:
    """Whether one letter more, less or other, or two that changed places, make `text` of `word`."""
    while text and word and text[0] == word[0]:
        text, word = text[1:], word[1:]
    while text and word and text[-1] == word[-1]:
        text, word = text[:-1], word[:-1]
    return max(len(text), len(word)) <= 1 or (len(text) == 2 and text == word[::-1])


def begins(day: date) -> datetime:
    """The first moment of the day at this computer, with summer time or without, as it is then.
    Windows knows no zone of a day before 1970: such a one begins as those of 1971 do."""
    at = datetime.combine(day, time())
    try:
        return at.astimezone()
    except OSError:
        return at.replace(tzinfo=datetime(1971, 1, 1).astimezone().tzinfo)


def monday(day: date) -> date:
    """The Monday of the week `day` is in."""
    return day - timedelta(days=day.weekday())


def month_day(day: date) -> str:
    """`21 Dec`, in English whatever the computer's language."""
    return f"{day.day} {MONTHS[day.month - 1]}"


def day_text(day: date) -> str:
    """`Mon 21 Dec 2026`."""
    return f"{WEEKDAYS[day.weekday()]} {month_day(day)} {day.year}"
