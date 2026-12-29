"""Words a hint or a fix shows inside a command, quoted so the command pastes into a shell."""

from __future__ import annotations

import re
import shlex
import sys

# What a double-quoted word still expands somewhere: " $ ` \ in POSIX shells and PowerShell,
# % in cmd.exe, and ! (history in bash and zsh, delayed expansion in cmd.exe) unless `=`
# follows it, so `!=` in a package spec is safe.
_EXPANDS_IN_DOUBLE = re.compile(r'["$`\\%]|!(?!=)')


def quotes_lost(text: object, example: str) -> str:
    """What a hint says more when `text`, which is to be JSON, is as Windows PowerShell 5.1 hands it
    to a program: with no double quote left. `example` is the option with JSON in single quotes,
    with a blank after each colon: 5.1 hands `{\\"a\\":\\"b c\\"}` on as two words, as it puts
    quotes around the whole only for a blank that stands outside of quotes."""
    if sys.platform != "win32" or not isinstance(text, str) or '"' in text:
        return ""
    if not re.fullmatch(r"\s*(?:\{.*\}|\[.*\])\s*", text, re.DOTALL):
        return ""
    escaped = example.replace('"', '\\"')
    return (
        f" Windows PowerShell 5.1 takes the double quotes out: there write {escaped}, with "
        "the blank after the colon."
    )


def word(value: str) -> str:
    """`value` as one shell word, quoted only when a shell would treat it specially (zsh:
    `db[oracle]` is a glob and fails with "no matches found")."""
    return value if re.fullmatch(r"[A-Za-z0-9_./-]+", value) else quoted(value)


def quoted(value: str) -> str:
    """`value` as one shell word. Double quotes when nothing in it expands there: that one
    form works in bash, zsh, cmd.exe and PowerShell. Otherwise single quotes, which cmd.exe
    does not take (nor PowerShell 5.1 around a double quote), or POSIX quoting when it holds
    a single quote too."""
    if not _EXPANDS_IN_DOUBLE.search(value):
        return f'"{value}"'
    if "'" not in value:
        return f"'{value}'"
    return shlex.quote(value)
