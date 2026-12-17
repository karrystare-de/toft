"""The log block: reads plain, .gz, .bz2 and .xz logs (or - for stdin), finds each line's
timestamp and level, and joins continuation lines (stack traces) to the record they belong
to. The log utilities carry it (errorgroup, loggrep, timeline and others).

A carrier imports bz2, datetime as dt, glob, gzip, lzma and zoneinfo.
"""

from __future__ import annotations

import bz2
import contextlib
import datetime as dt
import glob
import gzip
import json
import lzma
import re
import sys
import zoneinfo
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kit_util import EXIT_INPUT, Env, bad_input

# --- log block: begin (from template/blocks/log.py; do not edit) ---
# Reads plain, .gz, .bz2 and .xz logs (or - for stdin), finds each line's timestamp and level,
# and joins continuation lines (stack traces) to the record they belong to.
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *LOG_ERRORS).
LOG_ERRORS = (
    ("NO_FILE", EXIT_INPUT, "A path matches no file.", "Check the path or glob."),
    ("BAD_TIME", EXIT_INPUT, "--since or --until is not a time.",
     "Use 2026-12-06 02:00, or 2h for two hours ago."),
)  # fmt: skip
MONTHS = {
    m: i
    for i, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
    )
}
STAMPS = (
    # 2026-12-06T02:50:39.123Z, 2026-12-06 02:50:39,123 +07:00, 20261206T025039Z
    re.compile(
        r"(?P<y>\d{4})-?(?P<mo>\d{2})-?(?P<d>\d{2})[T ](?P<h>\d{2}):?(?P<mi>\d{2}):?"
        r"(?P<s>\d{2})(?:[.,](?P<f>\d{1,9}))?\s?(?P<z>Z|[+-]\d{2}:?\d{2})?"
    ),
    # [06/Dec/2026:02:50:39 +0000] (Apache, nginx)
    re.compile(
        r"(?P<d>\d{2})/(?P<mon>[A-Za-z]{3})/(?P<y>\d{4}):(?P<h>\d{2}):(?P<mi>\d{2}):"
        r"(?P<s>\d{2})(?:\s(?P<z>[+-]\d{4}))?"
    ),
    # Dec  6 02:50:39 (syslog, no year)
    re.compile(
        r"(?P<mon>[A-Z][a-z]{2})\s{1,2}(?P<d>\d{1,2}) (?P<h>\d{2}):(?P<mi>\d{2}):(?P<s>\d{2})"
    ),
)
LEVELS = {"trace": 0, "debug": 1, "info": 2, "notice": 2, "warn": 3, "warning": 3, "error": 4,
          "err": 4, "severe": 4, "fatal": 5, "critical": 5, "crit": 5, "alert": 5, "emerg": 5,
          "panic": 5}  # fmt: skip
LEVEL_WORD = re.compile(r"\b(TRACE|DEBUG|INFO|NOTICE|WARN(?:ING)?|ERROR|ERR|SEVERE|FATAL|"
                        r"CRITICAL|CRIT|ALERT|EMERG|PANIC)\b", re.IGNORECASE)  # fmt: skip
JSON_TIME_KEYS = ("@timestamp", "timestamp", "time", "ts", "t", "date")
JSON_LEVEL_KEYS = ("level", "severity", "lvl", "loglevel", "log.level")
SEARCH_CHARS = 64  # a timestamp must start within this many characters of the line start


@dataclass
class Record:
    time: dt.datetime | None
    level: str
    lines: list[str]
    source: str = ""

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def rank(self) -> int:
        return LEVELS.get(self.level, -1)


def log_paths(items: Sequence[str]) -> list[str]:
    """Files, folders (every file in them) and globs; - is stdin. Sorted, no duplicates."""
    found: list[str] = []
    for item in items:
        if item == "-":
            found.append(item)
            continue
        path = Path(item).expanduser()
        if path.is_dir():
            found += sorted(str(p) for p in path.iterdir() if p.is_file())
        elif path.is_file():
            found.append(str(path))
        else:
            matches = sorted(p for p in glob.glob(str(path), recursive=True) if Path(p).is_file())
            if not matches:
                raise bad_input("NO_FILE", f"{item!r} matches no file.", "Check the path or glob.")
            found += matches
    return list(dict.fromkeys(found))


def open_text(name: str) -> Any:
    if name == "-":
        return sys.stdin
    lower = name.lower()
    opener = (gzip.open if lower.endswith(".gz") else bz2.open if lower.endswith(".bz2")
              else lzma.open if lower.endswith((".xz", ".lzma")) else open)  # fmt: skip
    return opener(name, "rt", encoding="utf-8", errors="replace", newline="")


def zone(text: str | None, default: dt.tzinfo) -> dt.tzinfo:
    if not text:
        return default
    if text == "Z":
        return dt.UTC
    sign = -1 if text[0] == "-" else 1
    digits = text[1:].replace(":", "")
    return dt.timezone(sign * dt.timedelta(hours=int(digits[:2]), minutes=int(digits[2:4])))


def stamp_in(line: str, local: dt.tzinfo, year: int) -> dt.datetime | None:
    """The timestamp at (or near) the start of a line, as an aware time; None if there is none."""
    head = line[: SEARCH_CHARS + 40]
    if head.startswith("{"):
        return json_stamp(line, local)
    for pattern in STAMPS:
        match = pattern.search(head)
        if not match or match.start() > SEARCH_CHARS:
            continue
        parts = match.groupdict()
        try:
            month = int(parts["mo"]) if parts.get("mo") else MONTHS[parts["mon"].lower()]
            fraction = (parts.get("f") or "0")[:6].ljust(6, "0")
            return dt.datetime(int(parts.get("y") or year), month, int(parts["d"]),
                               int(parts["h"]), int(parts["mi"]), int(parts["s"]), int(fraction),
                               tzinfo=zone(parts.get("z"), local))  # fmt: skip
        except (KeyError, ValueError):
            continue
    return None


def json_stamp(line: str, local: dt.tzinfo) -> dt.datetime | None:
    try:
        data = json.loads(line)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    for key in JSON_TIME_KEYS:
        value = data.get(key)
        if isinstance(value, (int, float)) and value > 0:
            seconds = value / 1000 if value > 1e11 else value  # millis or seconds
            return dt.datetime.fromtimestamp(seconds, dt.UTC)
        if isinstance(value, str):
            found = stamp_in(value, local, dt.date.today().year)
            if found:
                return found
    return None


def level_in(line: str) -> str:
    if line.startswith("{"):
        with contextlib.suppress(ValueError, AttributeError):
            data = json.loads(line)
            for key in JSON_LEVEL_KEYS:
                if isinstance(data.get(key), str):
                    return data[key].lower()
    match = LEVEL_WORD.search(line[:160])
    return match.group(1).lower() if match else ""


def records(name: str, local: dt.tzinfo, label: str = "") -> Any:
    """Records of one log: a line with a timestamp starts one; lines without join it."""
    year = dt.date.today().year
    current: Record | None = None
    with open_text(name) as handle:
        for raw in handle:
            line = raw.rstrip("\r\n")
            if not line:
                continue
            when = stamp_in(line, local, year)
            if when is None and current is not None:
                current.lines.append(line)
                continue
            if current is not None:
                yield current
            current = Record(when, level_in(line), [line], label or name)
    if current is not None:
        yield current


def parse_when(text: str, local: dt.tzinfo, now: dt.datetime) -> dt.datetime:
    """An ISO time (2026-12-06 02:00, local unless it says Z or +hh:mm) or 'ago' (90m, 2h, 1d)."""
    text = text.strip()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(s|m|h|d)", text, re.IGNORECASE)
    if match:
        unit = {"s": 1, "m": 60, "h": 3600, "d": 86400}[match.group(2).lower()]
        return now - dt.timedelta(seconds=float(match.group(1)) * unit)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        text += " 00:00:00"
    elif re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", text):
        text += ":00"
    found = stamp_in(text, local, now.year)
    if found is None:
        raise bad_input("BAD_TIME", f"{text!r} is not a time like 2026-12-06 02:00 or 2h (ago).")
    return found


def local_zone(env: Env, key: str) -> dt.tzinfo:
    name = env.get(key)
    if not name:
        return dt.datetime.now().astimezone().tzinfo or dt.UTC
    if re.fullmatch(r"Z|[+-]\d{2}:?\d{2}", name):
        return zone(name, dt.UTC)
    try:
        return zoneinfo.ZoneInfo(name)
    except (ValueError, KeyError, OSError):
        raise bad_input(
            "BAD_SETTING", f"{key} is not a time zone like Asia/Saigon or +07:00."
        ) from None


# --- log block: end ---
