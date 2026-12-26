"""What a run is found by, and what its row says of its error: one text for both, so a word that
is found is one that shows. `RunCatalog` gives `finds` to its SQLite connection, by that name."""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from toft.core.search import folded

ERROR_MAX = 200  # the most characters of an error that a run's row says
# to a full stop that something new begins after (not `e.g. its`, `1.5` or `orders.csv`), or a line
_SENTENCE = re.compile(r"[^\r\n]*?[.!?](?=\s+[^\sa-z]|\s*$)|[^\r\n]*")
_AS_IT_IS = re.compile(r"[!#-\[\]-~]+")  # what JSON, as history keeps it, writes as it is

CUT = "…"  # what stands for the rest of a longer one: history does not hold it

_NO_WILDCARD = re.compile(r"[%_|]")


@dataclass(frozen=True)
class Said:
    """What a run's row says of its error: the code, and the first sentence of the message."""

    code: str
    text: str | None


def first_error(result: Any) -> Said | None:
    """The first error of a run's result as history keeps it (redacted), if it has one."""
    errors = result.get("errors") if isinstance(result, dict) else None
    first = errors[0] if isinstance(errors, list) and errors else None
    if not isinstance(first, dict) or not isinstance(code := first.get("code"), str):
        return None
    message = first.get("message")
    found = _SENTENCE.match(message.strip()) if isinstance(message, str) else None
    text = found.group().rstrip() if found else ""
    return Said(code, (text if len(text) <= ERROR_MAX else text[: ERROR_MAX - 1] + CUT) or None)


# Whether a run may have a word at all, by SQLite itself: reading the JSON of each run of a long
# history takes several times as long. As it was kept it holds each text there is, and more; a
# letter beyond ASCII is escaped in it.
_LIKE = "LIKE ? ESCAPE '|'"  # in any case, and quicker than `instr(lower(...), ?)`
_MAY_HAVE = (
    f"(operation {_LIKE} OR params_json {_LIKE} OR params_json GLOB '*\\u*'"
    f" OR substr(id, 1, ?) = ? OR artifacts_json {_LIKE}"
    f" OR (status != 'success' AND (result_json {_LIKE} OR result_json GLOB '*\\u*')))"
)
_FINDS = (
    "finds(?, id, operation, artifacts_json, params_json,"
    # only a run that did not succeed has an error: no other's result is read
    " CASE WHEN status != 'success' THEN result_json END)"
)


def condition(words: Sequence[str]) -> tuple[str, tuple[str | int, ...]]:
    """The SQL condition on a run's columns that it has each of `words` (`folded_words`), and the
    values it binds: `finds`, for each run that may have the longest piece of them that history
    holds: what a row shows of a long error ends in `CUT`."""
    pieces = (piece for word in words for piece in word.split(CUT))
    word = max(pieces, key=len)[:100]  # SQLite takes no pattern of any length
    kept = word if _AS_IT_IS.fullmatch(word) else "\\"  # it is there only where one is escaped
    text, artifact = (f"%{_NO_WILDCARD.sub(r'|\g<0>', w)}%" for w in (kept, f'"{word}'))
    may = (text, text, len(word), word.upper(), artifact, text)
    return f"{_MAY_HAVE} AND {_FINDS}", (*may, json.dumps(words))


def finds(
    wanted: str, run_id: str, operation: str, artifacts: str, params: str, ended: str | None
) -> bool:
    """Whether a run has each of the `wanted` words: in its operation, in the value of one of its
    `params` or in its error (`first_error` of `ended`, its result), or as the first part of its
    id or of an artifact's that it touched. Each word may be in another of them."""
    left: Sequence[str] = _wanted(wanted)
    error = first_error(_read(ended))
    said = (error.code, error.text or "") if error else ()
    for text in (operation, *said, *_texts(_read(params))):
        left = _missing(text, left)
    return _begin(run_id, artifacts, left)


def _missing(text: str, words: Iterable[str]) -> list[str]:
    """Those of `words` that `text` does not hold, by the rule of every filter (`holds_words`)."""
    plain = folded(text)
    return [word for word in words if word not in plain]


def _begin(run_id: str, artifacts: str, words: Sequence[str]) -> bool:
    """Whether each word is the first part of the run's id, or of an artifact's."""
    if not words:
        return True
    touched = artifacts.upper()
    return all(
        run_id.startswith(word) or f'"{word}' in touched for word in (w.upper() for w in words)
    )


@functools.lru_cache(maxsize=16)
def _wanted(words: str) -> tuple[str, ...]:
    return tuple(json.loads(words))


def _read(kept: str | None) -> Any:
    try:
        return json.loads(kept) if kept else None
    except ValueError:
        return None  # it was kept badly: there is no text in it


def _texts(value: Any) -> Iterator[str]:
    """Each text among the values of a run's params, never their names."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict | list):
        for one in value.values() if isinstance(value, dict) else value:
            yield from _texts(one)
