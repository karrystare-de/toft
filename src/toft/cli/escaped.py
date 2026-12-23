"""A toft command written so that every shell gives toft the same words: what the console
copies (`command_line`), and how toft reads one back (`unescaped`).

bash, Windows PowerShell and PowerShell 7 share few rules. A word without quotes of its own is
the same in single quotes everywhere, so most commands are written as a person types them. A
word that some shell would change has no spelling that all of them take: PowerShell 5.1 loses a
double quote and an empty word on the way to a program, `''` is two things, Git Bash turns
`/x` into a Windows path, and a line break may not outlive the clipboard. Then the command's
first word is `--escaped`, and in each word after it a backslash begins an escape: `\\n` a line
break, `\\t` a tab, `\\\\` a backslash, `\\uXXXX` a character by its number (as in JSON), `\\z`
nothing (an empty word is `'\\z'`). Such a command is one line, and is read the same everywhere.
A second `--escaped` ends that: the words after it are as they are typed, for what a person
puts in a placeholder's place.

`run.bat` hands its words on through cmd, which reads more of them as its own (`BATCH`)."""

from __future__ import annotations

import itertools
import re
import sys
from collections.abc import Iterable, Sequence

from toft.core.errors import ErrorCategory, HandlerError

ESCAPED = "--escaped"
WINDOWS = sys.platform == "win32"

# PowerShell takes `-a.txt` and `-a:b` without quotes for a flag and its value: two words
_BARE = re.compile(
    r"(?:--)?[A-Za-z0-9_](?:[A-Za-z0-9_./:-]*[A-Za-z0-9_])?|-(?:[A-Za-z0-9_-]*[A-Za-z0-9_])"
)
_SINGLE = "'\u2018\u2019\u201a\u201b"  # PowerShell ends a single-quoted text at each of these
_STOP = "--%"  # to PowerShell, even in quotes: take the rest of the line as it is
# what a double-quoted text gives a meaning to, in one shell or another
_IN_DOUBLE = set('"\u201c\u201d\u201e$`\\!')
BATCH = '%&|<>^,;=!()"'  # cmd's own, some even between quotes
# what stands before a `/` that is one of a name's (`a/b`, `~/x`), and what looks like it but has
# Git Bash see a path begin there: a flag of one letter (`-I/usr`, `x=-I/usr`), `=~/x`, `_/x`
_IN_A_NAME = re.compile(r"[\w.~-]\Z")
_AT_A_FLAG = re.compile(r"(?:\A|[^A-Za-z0-9])(?:-[A-Za-z]|_+)\Z|[^A-Za-z0-9]~\Z")
_ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|(.)|$)", re.DOTALL)
_NAMED = {"n": "\n", "t": "\t", "\\": "\\", "z": ""}


def command_line(words: Sequence[str], *, hard: str = "") -> str:
    """`words` as one line of a shell. `hard`: characters that what starts toft would change
    besides (`BATCH`)."""
    if any(_needs_escape(word, hard) for word in words):
        return " ".join([ESCAPED, *(_quoted(_escaped(word, hard)) for word in words)])
    return " ".join(map(_quoted, words))


def _quoted(word: str) -> str:
    if _BARE.fullmatch(word):
        return word
    return f'"{word}"' if any(c in word for c in _SINGLE) else f"'{word}'"


def _needs_escape(word: str, hard: str) -> bool:
    if not word or word.endswith("\\") or '"' in word or not word.isprintable():
        return True
    if any(c in word for c in _SINGLE) and any(c in _IN_DOUBLE for c in word):
        return True
    if word in (_STOP, ESCAPED):
        return True
    return bool(_rewritten(word)) or any(c in hard for c in word)


def _escaped(word: str, hard: str) -> str:
    if not word:
        return "\\z"
    if word in (_STOP, ESCAPED):
        return "\\z" + word
    rewritten = _rewritten(word)
    out = []
    for i, c in enumerate(word):
        if c == "\\" and i < len(word) - 1:
            out.append("\\\\")
        elif c == "\n":
            out.append("\\n")
        elif c == "\t":
            out.append("\\t")
        elif c in hard or c in _SINGLE or c in '"\\' or not c.isprintable() or i in rewritten:
            out.append(_by_number(c))
        else:
            out.append(c)
    return "".join(out)


def _by_number(c: str) -> str:
    units = c.encode("utf-16-be", "surrogatepass")
    return "".join(f"\\u{units[i : i + 2].hex()}" for i in range(0, len(units), 2))


def _rewritten(word: str) -> set[int]:
    """The characters of `word` by which Git Bash may take it for a path of its own, and give a
    Windows program another word: a `/` that follows no name (`a/b`, `C:/x`) becomes
    `C:/Program Files/Git/`, and the `:` of `a/b:.c` a `;`, as in a list of paths. That one is
    escaped in every word, as the backslash of any escape makes it one."""
    if not WINDOWS:
        return set()
    drive = re.match(r"[A-Za-z]:/", word) is not None
    paths = {
        i
        for i, c in enumerate(word)
        if c == "/" and not (drive and i == 2)
        if not _IN_A_NAME.search(word, 0, i) or _AT_A_FLAG.search(word, 0, i)
    }
    return paths | {found.start() for found in re.finditer(r":(?=\.)", word)}


def unescaped(words: Iterable[str]) -> list[str]:
    """The words after `--escaped`, read back, and those after a second one as they are;
    INVALID_ARGS for one with a backslash that begins no escape."""
    left = iter(words)
    return [*map(_read, itertools.takewhile(lambda word: word != ESCAPED, left)), *left]


def _read(word: str) -> str:
    def one(found: re.Match[str]) -> str:
        if found[1] is not None:
            return chr(int(found[1], 16))
        if (known := _NAMED.get(found[2] or "")) is None:
            raise _not_escaped()
        return known

    text = _ESCAPE.sub(one, word)
    try:  # a character beyond U+FFFF is two numbers
        return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
    except UnicodeDecodeError:
        raise _not_escaped() from None


def _not_escaped() -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_ARGS",
        f"a word after `{ESCAPED}` holds a backslash that begins no escape",
        f"There, \\n is a line break, \\t a tab, \\\\ a backslash, \\uXXXX a character by its "
        f"number and \\z nothing. Leave out `{ESCAPED}` to type words as they are.",
    )
