"""The words of a tenant's promote word list: what one may be, and how two are told apart.

Promote looks for each word in any case and inside longer words, so a word is kept as a person
reads it: in NFC, trimmed, each run of spaces one plain space. A value of several lines is a word
a line. An empty one is dropped, and one that differs only in case from another is kept once.

What can't be kept, or would never be found, is INVALID_WORD, which names the word by its place
among those given (the blank ones are not counted) and never quotes it: the words stay in their
tenant, and an error is kept, logged and shown elsewhere."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from toft.contracts import Issue
from toft.core.descriptions import looks_secret, shows
from toft.core.errors import ErrorCategory, HandlerError

MOST_WORDS = 1000
WORD_MAX = 200
SHORT = 3  # a word under so many characters is inside many others
_NAMED = 10  # a warning names at most so many places


@dataclass(frozen=True)
class Words:
    """The words to keep, in the order given; how many were given twice; and the places of the
    short ones."""

    kept: tuple[str, ...]
    repeated: int
    short: tuple[int, ...]

    def warnings(self) -> tuple[Issue, ...]:
        if not self.short:
            return ()
        named = [str(place) for place in self.short[:_NAMED]]
        if len(self.short) > _NAMED:
            named.append(f"{len(self.short) - _NAMED} more")
        many = len(self.short) > 1
        places = f"{', '.join(named[:-1])} and {named[-1]}" if many else named[0]
        return (
            Issue(
                "WORD_SHORT",
                f"{'words' if many else 'word'} {places} {'are' if many else 'is'} under {SHORT} "
                "characters: inside many other words, so expect findings that are none",
                "Leave a short word out, or write more of it, unless promote has to look for it.",
            ),
        )


def word_key(word: str) -> str:
    """What two words are compared by: `ORA7` is `ora7`, and `Straße` is `STRASSE`."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", word).casefold())


def read_words(given: Sequence[str], there: Sequence[str] = ()) -> Words:
    """The words of `there`, a list's, and of `given`, cleaned; INVALID_WORD for one that can't be
    kept and TOO_MANY_WORDS for more than `MOST_WORDS`."""
    kept: dict[str, str] = {word_key(word): word for word in there}
    short: list[int] = []
    place = 0
    for value in given:
        for line in value.splitlines():
            word = " ".join(unicodedata.normalize("NFC", line).split())
            if not word:
                continue
            place += 1
            _refuse(word, place)
            key = word_key(word)
            if key in kept:
                continue
            kept[key] = word
            if len(word) < SHORT:
                short.append(place)
    if len(kept) > MOST_WORDS:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "TOO_MANY_WORDS",
            f"a promote word list holds at most {MOST_WORDS:,} words, and this one would have "
            f"{len(kept):,}",
            "Keep the words that give the tenant away: promote looks inside longer words too, so "
            "one short name stands for every word that holds it.",
        )
    return Words(tuple(kept.values()), place + len(there) - len(kept), tuple(short))


def _refuse(word: str, place: int) -> None:
    if len(word) > WORD_MAX:
        raise _invalid(place, f"is over {WORD_MAX} characters", "Give the part that is a name.")
    if not shows(word):
        raise _invalid(
            place,
            "holds a character that does not show, so no text would ever match it",
            "Type the word again, without an emoji: a word pasted from a page or a chat may "
            "carry one along.",
        )
    if looks_secret(word):
        raise _invalid(
            place,
            "looks like it holds a secret (a password, a token, a key or a connection string)",
            "Leave the credential out: promote finds those by itself. Give a host or a name alone.",
        )


def _invalid(place: int, why: str, fix: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_WORD", f"word {place} {why}", fix)
