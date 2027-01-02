"""What was typed for a query's binds last, so that its page has it again: kept in the query's
catalog, for the binds of its latest revision, and nowhere else. A page of the console alone gives
it (`query.remember`) and gets it (`query.values`): no cell, command, run or module does, and
anyone else is told of which binds one is kept, by their names.

**Not every value is kept.** None of a bind that is secret: one that is named like a secret, and one
that the owner marked (`query.save --secret`), which stays marked whatever becomes of the SQL. None
that looks like a secret, or has one of the level's vault in it: who types a password for a bind
called `name` did not mean to leave it here. Which of these it was is not said, or whoever asks
would learn what the vault has in it (`MAY_BE_SECRET`). And none that is too long, which is no value
that anyone types again. What is not kept is said by the bind's name, and never cut: half a value is
another value. The one of before goes too, or the page would offer an older one as the last.

**It goes as it came.** A bind that the SQL lost, or that became secret, loses its value with that
save; `query.forget` takes all of a query's. Each is overwritten in the file (`SECURE_DELETE`), and
SQLite's log is emptied after it. A backup of the level that was made meanwhile has it: a backup
has the level's catalogs whole."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum

from toft.core.redact import holds_unmistakable_credential, redact
from toft.core.sql_text import bind_key
from toft_query.catalog import BindRow

VALUE_MAX = 4000  # bytes: as much as a VARCHAR2 takes
DIGIT = 3.5  # bits: a little more than one takes, so that what is under so many still has a text

type Value = str | int | float | bool | None  # what a run's `binds` takes


class NotKept(StrEnum):
    """Why a value that was typed is not kept."""

    SECRET = "secret"
    TOO_LONG = "too_long"
    # it looks like one, or has one of the level's in it, or the keyring would not tell whether it
    # has: one word for the three, as a yes to a guess is what nobody is to get
    MAY_BE_SECRET = "may_be_secret"


def sorted_out(
    given: Mapping[str, Value],
    binds: Sequence[BindRow],
    engine: str,
    in_vault: Callable[[tuple[str, ...]], Sequence[bool] | None],
) -> tuple[dict[str, str], dict[str, NotKept]]:
    """Of the values that were `given`, those for the query's `binds`: what is kept, as JSON by the
    bind's key, and by its name why any other is not. A name that is no bind's is in neither: it may
    be a value that was typed in its place. `in_vault` says of texts whether a secret is in them,
    None when nobody can tell."""
    of = {bind.key: bind for bind in binds if bind.place is not None}
    kept: dict[str, str] = {}
    texts: dict[str, tuple[str, str]] = {}  # by the bind's key: the name and the text to ask about
    why: dict[str, NotKept] = {}
    for given_name, value in given.items():
        bind = of.get(key := bind_key(given_name, engine))
        if bind is None:
            continue
        name = bind.name
        if bind.secret:
            why[name] = NotKept.SECRET
        elif _too_long(value):
            why[name] = NotKept.TOO_LONG
        elif isinstance(value, str) and _looks_secret(value):
            why[name] = NotKept.MAY_BE_SECRET
        else:
            kept[key] = json.dumps(value)
            if value is not None and not isinstance(value, bool):
                texts[key] = (name, str(value))
    if texts:
        told = in_vault(tuple(text for _, text in texts.values()))
        for place, (key, (name, _)) in enumerate(texts.items()):
            if told is None or told[place]:
                why[name] = NotKept.MAY_BE_SECRET
                del kept[key]
    return kept, why


def _too_long(value: Value) -> bool:
    if isinstance(value, int) and value.bit_length() > DIGIT * VALUE_MAX:
        return True  # Python writes no number of more than 4,300 digits
    return len(str(value).encode("utf-8", "surrogatepass")) > VALUE_MAX


def _looks_secret(text: str) -> bool:
    return redact(text) != text or holds_unmistakable_credential(text)
