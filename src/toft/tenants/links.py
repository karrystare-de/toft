"""The links of a document's text, for a copy of it in personal: `[[name]]`, `[[name#heading]]`
and `![[name]]`, which shows the thing in the document.

A link names something of the tenant, which the copy does not have, so its text stays and its
brackets go. One of personal's (`[[personal:name]]`) is the copy's own level's, and stays a link
without the prefix. Code is left as it is: brackets there are no link."""

from __future__ import annotations

import re
from dataclasses import dataclass

from toft.core.personal import PREFIX

# a fenced block to its end (or the text's), code in a line, or a link
_LINKS = re.compile(
    r"^ {0,3}(?P<fence>`{3,}|~{3,})[^\n]*"
    r"(?:\n(?! {0,3}(?P=fence))[^\n]*)*(?:\n {0,3}(?P=fence)[^\n]*)?"
    r"|(?P<ticks>`+)[^`\n](?:[^\n]{0,1000}?[^`\n])?(?P=ticks)(?!`)"
    r"|(?P<shown>!?)\[\[(?P<name>[^\[\]\n]{1,400})\]\]",
    re.MULTILINE,
)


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

    def plain(found: re.Match[str]) -> str:
        nonlocal links, shown
        name = found["name"]
        if name is None:
            return found[0]
        if name.startswith(PREFIX):
            return f"{found['shown']}[[{name.removeprefix(PREFIX)}]]"
        if found["shown"]:
            shown += 1
        else:
            links += 1
        return name

    return Unlinked(_LINKS.sub(plain, text), links, shown)
