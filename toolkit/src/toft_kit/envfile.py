"""Read a kit's ``.env`` the way the kit's script does (``template/kit_common.py``).

``kit show``, ``kit bundle``, ``kit verify``, the README generator and the kit contract all
read it here, so they agree on every line: a value is what a run would see, and a line the
script would skip (neither blank, a comment nor ``KEY=VALUE``) is reported, since a value
there would ship unnoticed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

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

    @property
    def filled(self) -> list[str]:
        """The keys with a real value: neither empty nor a ``<placeholder>``."""
        return [entry.key for entry in self.entries if not is_placeholder(entry.value)]


def is_placeholder(value: str) -> bool:
    """True for an empty value or a ``<...>`` placeholder."""
    return value == "" or bool(PLACEHOLDER.match(value))


def unquote(raw: str) -> str:
    """A value as the script reads it: quotes removed, a trailing `` # comment`` dropped."""
    raw = raw.strip()
    if raw.startswith("#"):
        return ""
    if raw[:1] in ("'", '"'):
        end = raw.find(raw[0], 1)
        if end > 0 and (raw[end + 1 :].strip() == "" or raw[end + 1 :].lstrip().startswith("#")):
            return raw[1:end]
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def parse_env(text: str) -> EnvFile:
    entries: list[EnvEntry] = []
    not_understood: list[int] = []
    comment: list[str] = []
    for number, line in enumerate(text.removeprefix("﻿").splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            comment = []
        elif stripped.startswith("#"):
            comment.append(stripped.lstrip("#").strip())
        elif match := ENV_LINE.match(stripped):
            entries.append(EnvEntry(match.group(1), unquote(match.group(2)), " ".join(comment)))
            comment = []
        else:
            not_understood.append(number)
            comment = []
    return EnvFile(tuple(entries), tuple(not_understood))


def read_env(path: Path) -> EnvFile:
    return parse_env(path.read_text(encoding="utf-8-sig"))
