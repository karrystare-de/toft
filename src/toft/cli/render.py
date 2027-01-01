"""What the CLI prints: a result as a short table or `key: value` lines (or the result contract
with `--json`), a fetched table, each warning and error with its hint, and the exit code that
says what went wrong."""

from __future__ import annotations

import dataclasses
import json
import math
import re
import shutil
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, TextIO

from toft.api import (
    cell,
    columns,
    heading,
    is_records,
    is_table,
    table_rows,
    table_text,
    text_table,
    visible,
)
from toft.cli.flags import flag
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.arrow import as_text, lengths_said
from toft.core.errors import ErrorCategory
from toft.core.params import FieldInfo
from toft.core.terminal import is_terminal, leads_nowhere

if TYPE_CHECKING:
    import pyarrow

EXIT = {
    ErrorCategory.INVALID_INPUT: 2,
    ErrorCategory.NOT_FOUND: 3,
    ErrorCategory.PERMISSION: 4,
}
EXIT_PARTIAL = 5  # a partial result, or findings
EXIT_OTHER = 1
EXIT_INTERRUPTED = 130  # Ctrl-C, as a shell says it (128 + SIGINT)
EXIT_TERMINATED = 143  # SIGTERM: 128 + 15


def exit_code(result: ExecutionResult) -> int:
    """0 success, 2 invalid input, 3 not found, 4 permission, 5 partial, 1 anything else."""
    if result.status is Status.SUCCESS:
        return 0
    if result.status is Status.PARTIAL:
        return EXIT_PARTIAL
    category = result.errors[0].category if result.errors else None
    return EXIT.get(category, EXIT_OTHER) if category is not None else EXIT_OTHER


def flagify(text: str, fields: Sequence[FieldInfo]) -> str:
    """Field names in a params message as the CLI spells them (`--display-name`, `NAME`).
    Only `fields`' own: a flag the CLI refused is shown as it was typed (`--dry_run`)."""
    by_name = {f.name: f for f in fields}
    text = re.sub(
        r"--([a-z0-9_]+)",
        lambda m: flag(by_name[m[1]]) if m[1] in by_name else m[0],
        text,
    )
    text = re.sub(
        r"`([a-z][a-z0-9_]*)`",
        lambda m: f"`{flag(by_name[m[1]])}`" if m[1] in by_name else m[0],
        text,
    )
    return re.sub(
        r"Valid parameters: ([a-z0-9_, ]+)\.",
        lambda m: (
            "Valid parameters: "
            + ", ".join(flag(by_name[n]) if n in by_name else n for n in m[1].split(", "))
            + "."
        ),
        text,
    )


# what names a call's params: its own, or those of the call a run or a preset makes again
_OF_PARAMS = frozenset(
    {"INVALID_PARAMS", "MISSING_PARAMS", "PARAMS_ADDED", "PARAMS_CHANGED", "PRESET_ASKS"}
)


def _flagged(issue: Issue, fields: Sequence[FieldInfo]) -> Issue:
    """A params error as the CLI says it: its fields named by their flags."""
    if issue.code not in _OF_PARAMS:
        return issue
    hint = flagify(issue.hint, fields) if issue.hint else issue.hint
    return dataclasses.replace(issue, message=flagify(issue.message, fields), hint=hint)


type ToLevel = Callable[[ExecutionResult], ExecutionResult]  # `toft.cli.on_level`


def as_cli(
    result: ExecutionResult, fields: Sequence[FieldInfo], on_level: ToLevel | None = None
) -> ExecutionResult:
    """`result` with every params error naming the CLI's flags (`--n`, not `n`), and each command
    in it on the level that was typed (`on_level`), for the plain output and `--json` alike."""
    result = result if on_level is None else on_level(result)
    return dataclasses.replace(
        result,
        warnings=tuple(_flagged(w, fields) for w in result.warnings),
        errors=tuple(_flagged(e, fields) for e in result.errors),
    )


def issue_lines(kind: str, issue: Issue) -> list[str]:
    """`error CODE: message` (or `warning ...`), then `hint: ...` when it has one."""
    lines = [f"{kind} {issue.code}: {issue.message}"]
    if issue.hint:
        lines.append(f"hint: {issue.hint}")
    return lines


@dataclass(frozen=True)
class Room:
    """What a terminal `width` letters wide has of the lists of a report: of each that `first`
    names, those columns and then the others, as far as there is room. `left_out` gets the rest."""

    first: Mapping[str, Sequence[str]]
    width: int
    left_out: list[str] = dataclasses.field(default_factory=list)

    def fitted(
        self, key: str, rows: Sequence[Mapping[str, Any]], indent: int = 0
    ) -> Sequence[Mapping[str, Any]]:
        if key not in self.first or not rows:
            return rows
        times = {name for name in self.first[key] if name.endswith("_at")}
        rows = [{k: _here(v) if k in times else v for k, v in row.items()} for row in rows]
        has, left, shown = columns(rows), self.width - 1 - indent, []
        for name in dict.fromkeys((*(c for c in self.first[key] if c in has), *has)):
            needs = max(map(len, text_table([{name: r.get(name)} for r in rows]).splitlines()))
            if needs <= left:
                shown.append(name)
                left -= needs + 2  # and the gap before the next
            else:
                self.left_out.append(name)
        return [{name: row.get(name) for name in shown} for row in rows]


def _here(stamp: str | None) -> str | None:
    """A time of toft's as a person reads it: this computer's, to the minute."""
    return stamp and f"{datetime.fromisoformat(stamp).astimezone():%Y-%m-%d %H:%M}"


def plain(
    report: Mapping[str, Any], shape: Mapping[str, Any] | None = None, room: Room | None = None
) -> str:
    """A report as a table (one list of records), as its text (one of several lines) or as `key:
    value` lines, never a raw dict;
    text of several lines, and a value that holds a list of records (a contract's rules) or a
    `hint`, as `key:` and its lines indented below. `shape` decides which
    (the report itself by default): a result's `own_report()`, so the keys an executor added
    to say where it ran the call do not keep a list of records from being a table, which then
    shows alone; `--json` shows them. `room`: what the terminal has room for."""
    room = room or Room({}, 0)
    shape = report if shape is None else shape
    if is_table(shape):
        ((key, rows),) = shape.items()
        return text_table(room.fitted(key, for_people(rows))) if rows else f"(no {heading(key)})"
    if len(shape) == 1 and isinstance(only := next(iter(shape.values())), str) and "\n" in only:
        return "\n".join(map(visible, only.splitlines()))
    return "\n".join(_key_lines(report, room))


def _key_lines(report: Mapping[str, Any], room: Room) -> list[str]:
    """`plain`'s lines for a report that is no table by itself: each key and its value."""
    lines = []
    for key, v in report.items():
        k = heading(key)  # a key is escaped as a value is
        if isinstance(v, Mapping | list | tuple) and not v:
            lines.append(f"{k}: none")  # JSON keeps the empty container; plain says so
        elif is_table({key: v}):
            table = text_table(room.fitted(key, for_people(v), indent=2))
            lines += [f"{k}:", *("  " + x for x in table.splitlines())]
        elif isinstance(v, Mapping) and _reads_as_lines(v):
            lines += [f"{k}:", *("  " + x for x in _key_lines(v, Room({}, 0)))]
        elif isinstance(v, list | tuple) and not any(isinstance(x, Mapping | list) for x in v):
            lines.append(f"{k}: {', '.join(map(cell, v))}")  # names read better bare
        elif isinstance(v, str) and "\n" in v:  # a log, say: it reads as lines
            lines += [f"{k}:", *("  " + visible(x) for x in v.splitlines())]
        else:
            lines.append(f"{k}: {cell(v)}")
    return lines


def _reads_as_lines(value: Mapping[str, Any]) -> bool:
    """Whether a value holds a list of records, or says what to do next: that is for a person, and
    one line of JSON is not."""
    return bool(value.get("hint")) or any(x and is_records(x) for x in value.values())


# a column for programs, and the one that says the same readably: `1.2 GiB`, or a sentence
FOR_PROGRAMS = {
    "bytes": "size",
    "inputs_detail": "inputs",
    "mark": "updated",
    "at_least": "weighs",
    "download_bytes": "downloads",
    "parts": "downloads",
}


def for_people(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """A table's rows as plain output shows them: a column for programs goes where a readable one
    says the same; `--json` and `to_arrow()` keep both."""
    if not all(isinstance(r, Mapping) for r in rows):
        return list(rows)
    left_out = {raw for raw, said in FOR_PROGRAMS.items() if all(said in r for r in rows)}
    return [{k: v for k, v in r.items() if k not in left_out} for r in rows]


def json_text(data: Any) -> str:
    """What `--json` prints: strict JSON (`allow_nan=False`), a number JSON cannot hold (NaN,
    infinity) as null, anything else JSON has no type for as its text."""
    return json.dumps(_finite(data), indent=2, default=as_text, allow_nan=False)


def _finite(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, Mapping):
        return {key: _finite(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_finite(item) for item in value]
    return value


CURSOR_KEYS = ("cursor", "done")  # what the Dispatcher adds to a cursor call's report


def render(
    result: ExecutionResult,
    *,
    as_json: bool,
    fields: Sequence[FieldInfo] = (),
    value: pyarrow.Table | None = None,
    preview: bool = False,
    on_level: ToLevel | None = None,
    none_found: str = "",
    shows_first: Mapping[str, Sequence[str]] = MappingProxyType({}),
) -> int:
    """Print a result, its warnings and its errors; its exit code. With `as_json` stdout gets
    the result contract and nothing else. Params errors name the CLI's flags either way.
    `value` is a fetched table: plain output shows it instead of the report, or after it when
    it is a `preview`, and JSON adds its rows as `value` (readers ignore a field they do not
    know), a length of time in the words that plain output has. `none_found` is what a plain
    listing that is empty says besides (`Handler.none_found`); `shows_first` the columns that a
    terminal has first when it has no room for all (`Handler.shows_first`)."""
    result = as_cli(result, fields, on_level)
    if as_json:
        data = result.to_dict()
        if value is not None:
            data["value"] = lengths_said(table_rows(value))
        say(json_text(data))
        return exit_code(result)
    report, shape = result.report, result.own_report()
    if not result.ok:  # nor a cursor's bookkeeping nor where it ran mean anything now
        report = shape = {k: v for k, v in shape.items() if k not in CURSOR_KEYS}
    if report and (value is None or preview):
        seen = is_terminal(sys.stdout)
        room = Room(shows_first if seen else {}, shutil.get_terminal_size().columns)
        say(plain(report, shape, room))
        if room.left_out:
            names = ", ".join(map(heading, dict.fromkeys(room.left_out)))
            whole = "--wide or --json" if any(f.name == "wide" for f in fields) else "--json"
            say(f"hint: no room here for {names}. {whole} has them.", sys.stderr)
        if none_found and result.ok and is_table(shape) and not any(shape.values()):
            say(f"hint: {none_found}", sys.stderr)
    if value is not None:
        say(("\n" if preview else "") + table_text(value))
        if not preview and (days := _days(report)):  # stdout has the table alone, maybe no row
            say("\n".join(days), sys.stderr)
    return issues(result)


def say(text: str, stream: TextIO | None = None) -> None:
    """Print `text`. Where nobody reads it any more (`toft ... | head -1`) nothing is said: the
    exit code still tells how the call went."""
    stream = sys.stdout if stream is None else stream
    try:
        print(text, file=stream)
    except OSError as exc:
        if not (leads_nowhere(stream) or isinstance(exc, BrokenPipeError)):
            raise


def _days(report: Mapping[str, Any]) -> list[str]:
    """What each date word of a fetch's binds became, a line each: its report shows nowhere else."""
    dates = report.get("dates")
    if not isinstance(dates, list) or not is_records(dates):
        return []
    return [f"{cell(d.get('name'))}: {cell(d.get('word'))} is {cell(d.get('day'))}" for d in dates]


def issues(result: ExecutionResult) -> int:
    """Print a result's warnings and errors, with their hints, to stderr; its exit code."""
    lines = []
    if result.status is Status.PARTIAL:
        n = len(result.warnings)
        lines.append(
            f"warning PARTIAL: {result.operation} finished only partly"
            + (f" ({n} warning{'s' * (n != 1)} below)" if n else "")
        )
    lines += [x for w in result.warnings for x in issue_lines("warning", w)]
    lines += [x for e in result.errors for x in issue_lines("error", e)]
    if lines:
        say("\n".join(lines), sys.stderr)
    return exit_code(result)
