"""Read a kit's ``.env`` the way the kit's script does (``template/kit_common.py``).

``kit show``, ``kit bundle``, ``kit verify``, the README generator and the kit contract all
read it here, so they agree on every line: a value is what a run would see, and a line the
script would skip (neither blank, a comment nor ``KEY=VALUE``) is reported, since a value
there would ship unnoticed. A comment is looked at too, as that is where an old password stands:
``# KEY=value`` and what follows a value's ``#`` are read as they would be without the ``#``. A
comment that is a sentence has no value that can be told from its words.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from toft_kit.errors import InvalidInput

ENV_LINE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
PLACEHOLDER = re.compile(r"^<[^<>]+>$")


@dataclass(frozen=True)
class EnvEntry:
    key: str
    value: str
    # The comment lines directly above the key, joined.
    comment: str


@dataclass(frozen=True)
class EnvFile:
    entries: tuple[EnvEntry, ...]
    # Line numbers (from 1) that are neither blank, a comment nor KEY=VALUE.
    not_understood: tuple[int, ...]
    # Line numbers (from 1) with a value in a comment: a name can be part of it, so none is said.
    in_comments: tuple[int, ...]

    @property
    def filled(self) -> list[str]:
        """The keys with a real value: neither empty nor a ``<placeholder>``."""
        return [entry.key for entry in self.entries if not is_placeholder(entry.value)]


def is_placeholder(value: str) -> bool:
    """True for an empty value or a ``<...>`` placeholder."""
    return value == "" or bool(PLACEHOLDER.match(value))


def unquote(raw: str) -> str:
    """A value as the script reads it: quotes removed, a trailing `` # comment`` dropped."""
    return _value_and_comment(raw)[0]


def _value_and_comment(raw: str) -> tuple[str, str]:
    raw = raw.strip()
    if raw.startswith("#"):
        return "", _without_mark(raw)
    if raw[:1] in ("'", '"'):
        end = raw.find(raw[0], 1)
        after = raw[end + 1 :].strip()
        if end > 0 and (not after or after.startswith("#")):
            return raw[1:end], _without_mark(after)
    value, _, comment = (*re.split(r"\s+(#)", raw, maxsplit=1), "", "")[:3]
    return value.strip(), _without_mark(comment)


def _without_mark(comment: str) -> str:
    return comment.strip().lstrip("#").strip()


def _holds_value(raw: str) -> bool:
    """Whether ``raw``, what follows a key's ``=``, has a real value or a comment that is one."""
    return not all(map(is_placeholder, _value_and_comment(raw)))


def parse_env(text: str) -> EnvFile:
    entries: list[EnvEntry] = []
    not_understood: list[int] = []
    in_comments: list[int] = []
    comment: list[str] = []
    for number, line in enumerate(text.removeprefix("﻿").splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            comment = []
        elif stripped.startswith("#"):
            said = _without_mark(stripped)
            comment.append(said)
            if (match := ENV_LINE.match(said)) and _holds_value(match.group(2)):
                in_comments.append(number)
        elif match := ENV_LINE.match(stripped):
            value, after = _value_and_comment(match.group(2))
            entries.append(EnvEntry(match.group(1), value, " ".join(comment)))
            if not is_placeholder(after):
                in_comments.append(number)
            comment = []
        else:
            not_understood.append(number)
            comment = []
    return EnvFile(tuple(entries), tuple(not_understood), tuple(in_comments))


def decode_env(data: bytes, name: str) -> str:
    """The text of the .env ``name`` (``demo/.env``). In another encoding than UTF-8 the values
    could not be found, so it is refused; UTF-16 without its mark reads as UTF-8 with NULs."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        raise InvalidInput(
            "ENV_NOT_UTF8",
            f"{name} is not UTF-8 text",
            hint="Save it as UTF-8: in Notepad, Save as, Encoding: UTF-8.",
        )
    return text


def read_env(path: Path) -> EnvFile:
    return parse_env(decode_env(path.read_bytes(), f"{path.parent.name}/{path.name}"))
