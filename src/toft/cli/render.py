"""What the CLI prints: a result as a short table or `key: value` lines (or the result contract
with `--json`), a fetched table, each warning and error with its hint, and the exit code that
says what went wrong."""

from __future__ import annotations

import dataclasses
import json
import re
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from toft.api import cell, is_table, text_table, visible
from toft.cli.flags import flag
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory
from toft.core.params import FieldInfo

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
    """Field names in a params message as the CLI spells them (`--display-name`, `NAME`)."""
    by_name = {f.name: f for f in fields}
    text = re.sub(r"--([a-z0-9_]+)", lambda m: "--" + m[1].replace("_", "-"), text)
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


def _flagged(issue: Issue, fields: Sequence[FieldInfo]) -> Issue:
    """A params error as the CLI says it: its fields named by their flags."""
    if issue.code != "INVALID_PARAMS":
        return issue
    hint = flagify(issue.hint, fields) if issue.hint else issue.hint
    return dataclasses.replace(issue, message=flagify(issue.message, fields), hint=hint)


def as_cli(result: ExecutionResult, fields: Sequence[FieldInfo]) -> ExecutionResult:
    """`result` with every params error naming the CLI's flags (`--n`, not `n`), for the
    plain output and `--json` alike."""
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


def plain(report: Mapping[str, Any]) -> str:
    """A report as a table (one list of records) or `key: value` lines, never a raw dict;
    text of several lines as `key:` and its lines indented below."""
    if is_table(report):
        ((key, rows),) = report.items()
        return text_table(rows) if rows else f"(no {key})"
    lines = []
    for k, v in report.items():
        if isinstance(v, Mapping | list | tuple) and not v:
            lines.append(f"{k}: none")  # JSON keeps the empty container; plain says so
        elif is_table({k: v}):
            lines += [f"{k}:", *("  " + x for x in text_table(v).splitlines())]
        elif isinstance(v, list | tuple) and not any(isinstance(x, Mapping | list) for x in v):
            lines.append(f"{k}: {', '.join(map(cell, v))}")  # names read better bare
        elif isinstance(v, str) and "\n" in v:  # a log, say: it reads as lines
            lines += [f"{k}:", *("  " + visible(x) for x in v.splitlines())]
        else:
            lines.append(f"{k}: {cell(v)}")
    return "\n".join(lines)


def table_text(table: Any) -> str:
    """A fetched `pyarrow.Table` as a plain table; with no rows, its columns and a note."""
    rows = table.to_pylist()
    if rows:
        return text_table(rows)
    header = "  ".join(visible(name) for name in table.column_names)
    return f"{header}\n(no rows)" if header else "(no rows)"


CURSOR_KEYS = ("cursor", "done")  # what the Dispatcher adds to a cursor call's report


def render(
    result: ExecutionResult,
    *,
    as_json: bool,
    fields: Sequence[FieldInfo] = (),
    value: Any = None,
) -> int:
    """Print a result, its warnings and its errors; its exit code. With `as_json` stdout gets
    the result contract and nothing else. Params errors name the CLI's flags either way.
    `value` is a fetched table: plain output shows it instead of the report, and JSON adds
    its rows as `value` (readers ignore a field they do not know)."""
    result = as_cli(result, fields)
    if as_json:
        data = result.to_dict()
        if value is not None:
            data["value"] = value.to_pylist()
        print(json.dumps(data, indent=2, default=str))
        return exit_code(result)
    report = result.report
    if not result.ok:  # a cursor's bookkeeping means nothing once the call failed
        report = {k: v for k, v in report.items() if k not in CURSOR_KEYS}
    if value is not None:
        print(table_text(value))
    elif report:
        print(plain(report))
    return issues(result)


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
        print("\n".join(lines), file=sys.stderr)
    return exit_code(result)
