"""A line as it is being typed into bash: the words toft would get, and how a name is written so
that the line goes on with it. bash gives a completion the words cut at each `:`, `=` and `@`, with
their quotes, and puts its answer in the place of the last piece as it is (zsh and PowerShell need
none of this: see their scripts)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_BLANK = " \t\n"
_SPECIAL = re.compile(r"[]\s!\"#$&'()*;<>?\[\\^`{|}~]")
_IN_DOUBLE = '$`"\\'  # what a backslash takes the meaning of, in double quotes


@dataclass(frozen=True)
class TypedLine:
    words: list[str]  # as toft would get them, after `toft`; the last is still being typed
    quote: str  # the one it is in: `'`, `"` or none
    kept: int  # how much of the last word stays: what is typed after it is replaced

    def takes(self, name: str) -> bool:
        """Whether `name` can take the place of the last part: an id that is offered by the start of
        a title can't, where bash cut the word."""
        return not self.kept or name.startswith(self.words[-1])

    def goes_on(self, name: str) -> str:
        """`name`, which begins with the last word, as what takes the place of its last part."""
        rest = name[self.kept :]
        if self.quote == "'":
            return rest.replace("'", r"'\''")
        if self.quote:  # a `!` is history's there, and a backslash before it stays
            escaped = "".join(f"\\{c}" if c in _IN_DOUBLE else c for c in rest)
            return escaped.replace("!", "\"'!'\"")
        return _SPECIAL.sub(r"\\\g<0>", rest)


def read_line(line: str, breaks: str) -> TypedLine:
    """The line up to the cursor; `breaks` is bash's COMP_WORDBREAKS. Nothing in it is run: a
    `$(...)` is the characters it is."""
    words, word, begun = list[str](), "", False
    quote, opened, broken = "", 0, 0
    chars = iter(line)
    for c in chars:
        if quote == "'" and c != quote:
            word += c
        elif c == quote:
            quote = ""
        elif c == "\\":
            meant = next(chars, "")
            word += c * (bool(quote) and meant not in _IN_DOUBLE) + meant
        elif quote:
            word += c
        elif c in "'\"":
            quote, opened, begun = c, len(word), True
        elif c in _BLANK:
            if word or begun:
                words.append(word)
            word, begun, broken = "", False, 0
        else:
            if c in breaks:  # bash keeps an `@` with what follows it
                broken = len(word) + (c != "@")
            word += c
    return TypedLine([*words, word][1:], quote, opened if quote else broken)
