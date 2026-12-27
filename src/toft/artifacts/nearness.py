"""How near an artifact's name is to what is typed of one: the order in which names are offered as
somebody types. The catalog asks it of every name (`ArtifactCatalog.near`), as SQLite's own function
`name_near`: some 20,000 in a thirtieth of a second, so there is no index to be out of step."""

from __future__ import annotations

import functools
import json
import re

from toft.core.search import Typed, folded, folded_words

IS_IT, BEGINS, BEGINS_WORDS, INSIDE = range(4)
OTHER_MARKS = 4  # is added for a name without the marks that were typed


class Near:
    """`near(name)`: 0 for the name itself, more for what is less near, None for a name that lacks a
    word of `typed`. Case and marks don't count, but that names with the marks that were typed come
    before those that have others."""

    def __init__(self, typed: str) -> None:
        self.typed = typed
        self._words = folded_words(typed)
        self._key = " ".join(folded(typed).split())
        self._begin = [re.compile(rf"(?<![^\W_]){re.escape(word)}") for word in self._words]
        self._marks = Typed(typed.split(), starts=True)

    def __call__(self, name: str) -> int | None:
        if not self._key:
            return BEGINS
        plain = folded(name)
        for word in self._words:  # most names end here, so it is written to be quick
            if word not in plain:
                return None
        near = INSIDE
        if plain == self._key:
            near = IS_IT
        elif plain.startswith(self._key):
            near = BEGINS
        elif all(begin.search(plain) for begin in self._begin):
            near = BEGINS_WORDS
        return near + (OTHER_MARKS if self._marks and not self._marks.in_text(name) else 0)


@functools.lru_cache(maxsize=16)
def _read(asked: str) -> Near:
    return Near(json.loads(asked))


def name_near(name: str, asked: str) -> int | None:
    """What SQLite calls, for each name: `asked` is `typed` as JSON, so that nothing in it is
    another thing to SQLite than text."""
    return _read(asked)(name)
