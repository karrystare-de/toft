"""The `[[links]]` of a document's text (`toft.core.mentions`), for a copy of it at another level.

**Up, in personal** (`unlinked`).
A link names something of the tenant, which the copy does not have, so its text stays and its
brackets go: of `[[name|words]]` the words. One of personal's (`[[personal:name]]`) is the copy's
own level's, and stays a link without the prefix. What another reader may take for code is left as
it is written, and is a link of the copy all the same.

**Down, in a tenant** (`linked_back`). A tenant reads personal's things, so a link to one stays a
link: `[[name]]` becomes `[[personal:name]]`, or it would name a thing of the tenant's own."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import islice

from toft.core.mentions import mentions_in, plain
from toft.core.personal import PREFIX, personal_part
from toft.tenants.rewritten import Rewritten

MOST = 5_000  # links of one text that are looked at: docs links no more
_WORDS = re.compile(r"(?:[^|\\]|\\.)*+\|(?=.*\S)", re.DOTALL)  # up to the words a link shows


@dataclass(frozen=True)
class Unlinked:
    """A text for personal, how many links in it became plain text, and how many things of the
    tenant it showed."""

    text: str
    links: int = 0
    shown: int = 0


def unlinked(text: str) -> Unlinked:
    """`text` with no link to the tenant's own things."""
    links = shown = 0
    places = []
    for one in mentions_in(text):
        theirs = personal_part(one.target.lstrip())
        if not one.sure:
            continue
        if theirs is not None:
            places.append((one.start, one.end, theirs))
            continue
        start = one.start - len("[[")
        if one.shows:
            start -= 1
            shown += 1
        else:
            links += 1
        words = _WORDS.match(one.target)
        said = plain(one.target[words.end() if words is not None else 0 :])
        places.append((start, one.end + len("]]"), said))
    return Unlinked(Rewritten.of(text, places).text, links, shown)


def linked_back(text: str) -> tuple[str, int]:
    """Personal's `text` for a tenant, each link to a thing of personal's saying so, and how many
    there are. A link to a heading of the text itself (`[[#Flow]]`) is the copy's."""
    links = [
        one for one in mentions_in(text) if one.sure and not one.target.lstrip().startswith("#")
    ]
    places = [
        (one.start, one.start, PREFIX)
        for one in links
        if personal_part(one.target.lstrip()) is None
    ]
    return Rewritten.of(text, places).text, len(links)


def links_of(text: str) -> list[str]:
    """What is between the brackets of each link of `text`, each once."""
    return list(dict.fromkeys(one.target for one in islice(mentions_in(text), MOST)))


def in_personal(target: str) -> str:
    """How a text of the tenant's says what `target` names in one of personal's."""
    return target if personal_part(target.lstrip()) is not None else f"{PREFIX}{target}"
