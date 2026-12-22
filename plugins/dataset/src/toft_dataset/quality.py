"""`dataset.stats`, `dataset.check`, `dataset.reconcile` and `dataset.read_rules`: what lake
tables hold, whether they keep their rules, and whether two of them agree (light: no driver).

stats, check and reconcile run in a runtime: in main, dataset only reads and writes lake
tables (ADR 0004). The runtime installs the dataset feature, duckdb with it, so main needs no
duckdb. `plan()` asks main what they need (`refs.locate`, and a rules file's rules: main reads
the file, `dataset.read_rules`, so the ticket carries the parsed rules and the runtime reads
no file), and the handler asks again with the same params, answered from the ticket. One
function makes both sets of calls (`_setup`, `_sides`), so they always match. Each reads every
row of one table version on a DuckDB connection of the call's own, which spills to the call's
temp scope (`_spill`).

A failed rule is a *returned* FAILED outcome, not a raised error, so the verdicts (and their
sample rows) survive in the report; so is a reconcile that finds differences.
"""

from __future__ import annotations

import difflib
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue, Status
from toft.core import rules as core_rules
from toft.core.classification import Classification, strictest
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import Outcome, Request
from toft.dispatch.values import temp_scope
from toft_dataset import refs
from toft_dataset.handlers import DatasetHandler, Locating, Planning
from toft_dataset.params import CheckParams, ReadRulesParams, ReconcileParams, StatsParams

if TYPE_CHECKING:
    from toft.dispatch import Planner

MAX_RULES_BYTES = 1024 * 1024  # a rules file is a list of [[rules]] tables: 1 MiB is plenty
_SHOWN = 5  # the failed rules a message names; the report's verdicts hold them all
# no space inside the JSON: a shell passes it whole, and the hint reads as one command
_INLINE_FORM = """toft dataset check sales.orders --rules '[{"type":"not_null","column":"id"}]'"""
_FILE_FORM = "toft dataset check sales.orders --rules-scope work/rules --rules-file orders.toml"
_RULES_FORMS = f"Pass rules inline: {_INLINE_FORM}; or from a TOML file in a scope: {_FILE_FORM}"


class Stats(DatasetHandler):
    """Summarize a lake table: each column's type, minimum, maximum, distinct and null counts.

    DuckDB's SUMMARIZE over every row of the table (`alias.table@3`: version 3): one row per
    column with `column_type`, `min`, `max`, `approx_unique` (the distinct values, counted
    approximately), `avg`, `std`, the quartiles, `count` and `null_percentage`. Values are
    JSON-safe (decimals and times as text)."""

    name = "dataset.stats"
    params_cls = StatsParams
    runs_in = "runtime"  # duckdb is the runtime's: main only reads and writes lake tables
    history_keys = ("table", "version")
    tables = {
        "columns": {
            "column_name": str, "column_type": str, "min": str, "max": str,
            "approx_unique": int, "avg": str, "std": str, "q25": str, "q50": str,
            "q75": str, "count": int, "null_percentage": str,
        }
    }  # fmt: skip

    @classmethod
    def plan(cls, params: StatsParams, planner: Planner) -> None:
        refs.find_table(Planning(planner), refs.parse_table(params.table))

    def on_handle(self, request: Request) -> Outcome:
        found = refs.find_table(Locating(self.context), refs.parse_table(request.params.table))
        version, columns = duckdb_engine().stats(found, spill=_spill(request))
        rows = columns[0]["count"] if columns else 0
        return Outcome(
            report={"table": found.ref.name, "version": version, "columns": columns},
            metrics={"columns": len(columns), "rows": rows},
            classification=found.level,
        )


class Check(DatasetHandler):
    """Check a lake table against quality rules: one verdict per rule, with sample rows.

    Rules are `rules=[{"type": "not_null", "column": "id"}, ...]` (`--rules` as a JSON list)
    or a TOML file of [[rules]] tables (`rules_scope` and `rules_file`). `alias.table@3`
    checks version 3. The types are not_null, unique, accepted_values, range, relationship,
    freshness, sql, row_count, columns and expect; a rule's `level` is error (default) or
    warn. A `sql` rule selects the violating rows from view `data`, the checked table, and may
    read the views of the relationship targets the same check reads (`__to_0`, `__to_1`, ...
    in the order the rules name them); it never sees another lake table. The result is as
    strict as the strictest of the table's lake and its targets' lakes.

    A failed error-level rule fails the call (RULE_FAILED, CLI exit 1) but the report keeps
    every verdict: `report["verdicts"]`, with up to `sample_rows` violating rows each. From
    Python a failed check raises OperationError; its `.result.report["verdicts"]` holds them.
    A failed warn-level rule is a RULE_WARNING and the call succeeds."""

    name = "dataset.check"
    params_cls = CheckParams
    runs_in = "runtime"  # duckdb is the runtime's: main only reads and writes lake tables
    history_keys = ("table", "version")
    tables = {
        "verdicts": {
            "rule": str, "type": str, "name": str, "level": str, "passed": bool,
            "violations": int, "detail": str,
        }
    }  # fmt: skip

    @classmethod
    def plan(cls, params: CheckParams, planner: Planner) -> None:
        _setup(Planning(planner), params)

    def on_handle(self, request: Request) -> Outcome:
        found, rules, targets = _setup(Locating(self.context), request.params)
        version, verdicts = duckdb_engine().check(
            found,
            rules,
            targets,
            spill=_spill(request),
            now=datetime.now(UTC),
            sample=self.context.config.sample_rows,
        )
        level = strictest(found.level, *(t.level for t in targets.values()))
        return _outcome(found.ref.name, version, verdicts, level)


class Reconcile(DatasetHandler):
    """Reconcile two lake tables, or two versions of one, and report what differs.

    Rows match by `keys` (case-insensitive column names). Values compare in a canonical form:
    NULL is not '', decimals compare at the wider scale, timestamps as UTC, text in NFC, floats
    within `float_tolerance`. `group_by` and `measures` also compare each measure's exact sum
    per group; `exclude` skips columns that differ by design. `alias.table@3` names version 3:
    `sales.orders@3` against `sales.orders` compares two versions.

    The report holds `matched`, `summary` (exact counts), `duplicate_keys`, `mismatches` and
    `groups` (each capped at `sample_rows`). Any difference, duplicate keys included, fails
    the call (TABLES_DIFFER, CLI exit 1) and keeps the report. From Python it raises
    OperationError; its `.result.report` holds the details."""

    name = "dataset.reconcile"
    params_cls = ReconcileParams
    runs_in = "runtime"  # duckdb is the runtime's: main only reads and writes lake tables
    history_keys = ("left", "right", "left_version", "right_version", "matched")

    @classmethod
    def plan(cls, params: ReconcileParams, planner: Planner) -> None:
        _sides(Planning(planner), params)

    def on_handle(self, request: Request) -> Outcome:
        p: ReconcileParams = request.params
        left, right = _sides(Locating(self.context), p)
        left_version, right_version, got = duckdb_engine().reconcile(
            left,
            right,
            keys=p.keys,
            group_by=p.group_by,
            measures=p.measures,
            exclude=p.exclude,
            tolerance=p.float_tolerance,
            spill=_spill(request),
            sample=self.context.config.sample_rows,
        )
        summary = got.summary
        differs = _differs(summary)
        report = core_rules.json_safe(
            {
                "left": left.ref.name,
                "left_version": left_version,
                "right": right.ref.name,
                "right_version": right_version,
                "matched": not differs,
                "summary": summary,
                "duplicate_keys": got.duplicate_keys,
                "mismatches": got.mismatches,
                "groups": got.groups,
            }
        )
        return Outcome(
            status=Status.FAILED if differs else Status.SUCCESS,
            report=report,
            errors=(_tables_differ(summary),) if differs else (),
            warnings=got.warnings,
            metrics={k: v for k, v in summary.items() if isinstance(v, int)},
            classification=strictest(left.level, right.level),
        )


def duckdb_engine() -> Any:
    """The DuckDB engine, imported when a call runs (it imports duckdb)."""
    from toft_dataset.types.duckdb import engine

    return engine


def _spill(request: Request) -> ScopedPath:
    """The call's temp scope, where DuckDB spills: every runtime call has one, gone with it."""
    planned = request.planned
    if planned is None or planned.temp is None:  # only main's own calls have no ticket
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "NO_TEMP_SCOPE",
            f"{request.operation} ran without a temp scope: it runs in a runtime only",
            "This is a bug in the dataset plugin; report it.",
        )
    return temp_scope(planned.temp, writable=True)


class ReadRules(DatasetHandler):
    """Read a TOML rules file in a scope and validate its rules, for `dataset.check` to plan.

    Main reads the file, so a runtime never does: its ticket carries the parsed rules."""

    name = "dataset.read_rules"
    params_cls = ReadRulesParams
    hidden = True
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        p: ReadRulesParams = request.params
        rules = rules_in_file(Locating(self.context), p.scope, p.path)
        return Outcome(report={"rules": rules}, metrics={"rules": len(rules)})


def rules_in_file(ask: refs.Locator, scope: str, path: str) -> list[dict[str, Any]]:
    """The validated rules of the TOML file `path` in `scope`, read in main (what
    `dataset.read_rules` answers). Messages name the file as `scope:path`, never a host
    path."""
    if not PurePosixPath(path.strip().replace("\\", "/")).parts:  # "", "." and the like
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "the rules file path is empty: it must name a file inside the scope",
            f"Pass the file's path inside the scope, as in: {_FILE_FORM}",
        )
    shown = f"{scope}:{path}"
    # storage refuses `..`, links that lead out and a scope that is not there
    text = _rules_text(ask.path(scope, path), shown)
    return core_rules.load_rules(core_rules.parse_rules_toml(text, source=shown))


def _rules_text(path: ScopedPath, shown: str) -> str:
    """The file's text: RULES_TOO_LARGE past 1 MiB (the size is checked before reading, and
    the read is capped in case the file grows), RULES_UNREADABLE for what cannot be read."""
    try:
        if not path.is_file():
            raise FileNotFoundError(shown)
        if path.stat().st_size > MAX_RULES_BYTES:
            raise _too_large(shown)
        with path.open("rb") as handle:
            raw = handle.read(MAX_RULES_BYTES + 1)
        if len(raw) > MAX_RULES_BYTES:
            raise _too_large(shown)
        return raw.decode("utf-8-sig")  # a BOM (Windows editors add one) is not TOML
    except UnicodeDecodeError:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "RULES_UNREADABLE",
            f"the rules file {shown} is not UTF-8 text",
            "Save the file as UTF-8 text (TOML files are).",
        ) from None
    except OSError as exc:
        missing = isinstance(exc, FileNotFoundError)
        raise HandlerError(
            ErrorCategory.NOT_FOUND if missing else ErrorCategory.EXTERNAL,
            "RULES_UNREADABLE",
            f"the rules file {shown} cannot be read",
            _near_files(path)
            + "Check the scope and the path (toft storage show SCOPE), and that it is a file.",
        ) from None


def _near_files(path: ScopedPath) -> str:
    """`Did you mean `name`? ` from the files beside `path`: names only, never a path."""
    try:
        names = [p.name for p in path.parent.iterdir() if p.is_file()]
    except (OSError, HandlerError):  # the folder is gone or refused: nothing to suggest
        return ""
    near = difflib.get_close_matches(path.name, names, n=1)
    return f"Did you mean `{near[0]}`? " if near else ""


def _too_large(shown: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "RULES_TOO_LARGE",
        f"the rules file {shown} is over 1 MiB",
        "A rules file is a list of [[rules]] tables; split a large one into several files.",
    )


# -- check ---------------------------------------------------------------------------------


def _setup(
    ask: refs.Locator, params: CheckParams
) -> tuple[refs.Located, list[dict[str, Any]], dict[str, refs.Located]]:
    """What a check needs, in the order its refusals come: the table, the rules, then each
    relationship target. `plan()` and the handler both call it, so they ask the same
    things."""
    found = refs.find_table(ask, refs.parse_table(params.table))
    rules = given_rules(params, read=lambda scope, path: _read_rules(ask, scope, path))
    if rules is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "RULES_REQUIRED",
            f"dataset.check needs rules to check {found.ref.name} against",
            f"{_RULES_FORMS}.",
        )
    return found, rules, relationship_targets(ask, rules)


def _read_rules(ask: refs.Locator, scope: str, path: str) -> list[dict[str, Any]]:
    """A rules file's rules, read in main by `dataset.read_rules` (a job's are answered from
    its ticket)."""
    return list(ask("dataset.read_rules", scope=scope, path=path)["rules"])


def given_rules(
    params: CheckParams, *, read: Callable[[str, str], list[dict[str, Any]]]
) -> list[dict[str, Any]] | None:
    """The rules a call was given: inline (validated here), or the TOML file `rules_file`
    in `rules_scope`, which `read` reads and validates in main; None when it was given
    neither. Both, or half the file pair, is INVALID_PARAMS."""
    scope, path = params.rules_scope, params.rules_file
    if params.rules is not None and (scope, path) != (None, None):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "pass rules or a rules file, not both",
            "Leave out rules_scope and rules_file to pass inline rules, or leave out rules "
            "to read a file.",
        )
    if params.rules is not None:
        return core_rules.load_rules(list(params.rules))
    if scope is None and path is None:
        return None
    if scope is None or path is None:
        missing = "rules_scope" if scope is None else "rules_file"
        given = "rules_file" if scope is None else "rules_scope"
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"{given} needs {missing} too: a rules file is a path inside a scope",
            f"Add {missing}, as in: {_FILE_FORM}",
        )
    return read(scope, path)


def relationship_targets(
    ask: refs.Locator, rules: Sequence[Mapping[str, Any]]
) -> dict[str, refs.Located]:
    """Each relationship rule's other table, by the rule's `to`, and it must exist
    (TABLE_NOT_FOUND, with close names, while planning). Its current version is read: a `to`
    with `@N` is refused by `load_rules`, which runs first."""
    targets: dict[str, refs.Located] = {}
    for rule in rules:
        to = rule["to"] if rule["type"] == core_rules.RuleType.RELATIONSHIP else None
        if to is not None and to not in targets:
            targets[to] = refs.find_table(ask, refs.parse_table(to))
    return targets


def failed_rules(verdicts: Sequence[core_rules.Verdict]) -> list[core_rules.Verdict]:
    """The error-level rules that failed: a check fails on them."""
    return [v for v in verdicts if v.level is core_rules.RuleLevel.ERROR and not v.passed]


def warned_rules(verdicts: Sequence[core_rules.Verdict]) -> list[core_rules.Verdict]:
    """The warn-level rules that failed: a warning each."""
    return [v for v in verdicts if v.level is core_rules.RuleLevel.WARN and not v.passed]


def rule_labels(verdicts: Sequence[core_rules.Verdict]) -> str:
    """The rules' labels and violation counts (the first few): never a value from a row."""
    shown = [f"{v.rule} ({v.detail or f'{v.violations} violations'})" for v in verdicts[:_SHOWN]]
    more = len(verdicts) - _SHOWN
    return "; ".join(shown) + (f"; and {more} more" if more > 0 else "")


def _outcome(
    table: str, version: int, verdicts: Sequence[core_rules.Verdict], level: Classification
) -> Outcome:
    """The verdicts as an outcome: FAILED (returned, so the report stays) when an error-level
    rule failed, a warning for each failed warn-level rule."""
    errors, warned = failed_rules(verdicts), warned_rules(verdicts)
    return Outcome(
        status=Status.FAILED if errors else Status.SUCCESS,
        report={"table": table, "version": version, "verdicts": [v.to_dict() for v in verdicts]},
        warnings=tuple(_warning(v) for v in warned),
        errors=(_failure(errors),) if errors else (),
        metrics={"rules": len(verdicts), "failed": len(errors), "warned": len(warned)},
        classification=level,
    )


def _failure(errors: Sequence[core_rules.Verdict]) -> Issue:
    return Issue(
        "RULE_FAILED",
        f"{len(errors)} rule{'s' * (len(errors) != 1)} failed: {rule_labels(errors)}",
        "The report's `verdicts` hold every rule's result and up to `sample_rows` violating "
        "rows each in `sample` (toft dataset check ... --json); fix the data, or the rule.",
        ErrorCategory.CONFLICT,
    )


def _warning(verdict: core_rules.Verdict) -> Issue:
    return Issue(
        "RULE_WARNING",
        f"warn rule failed: {rule_labels([verdict])}",
        "A warn-level rule does not fail the call; the report's `verdicts` hold its sample rows.",
    )


# -- reconcile -----------------------------------------------------------------------------


def _sides(ask: refs.Locator, params: ReconcileParams) -> tuple[refs.Located, refs.Located]:
    """What a reconcile needs, in the order its refusals come: the parameters, then the two
    tables. `plan()` and the handler both call it, so they ask the same things."""
    _refuse_bad_params(params)
    return (
        refs.find_table(ask, refs.parse_table(params.left)),
        refs.find_table(ask, refs.parse_table(params.right)),
    )


def _refuse_bad_params(params: ReconcileParams) -> None:
    if not params.keys:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "keys needs at least one column: rows are matched by their key",
            "Name the columns that identify a row: toft dataset reconcile sales.a sales.b "
            "--keys id",
        )
    if bool(params.group_by) != bool(params.measures):
        given, missing = ("group_by", "measures") if params.group_by else ("measures", "group_by")
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"{given} needs {missing} too: group sums are compared per group",
            f"Add {missing}, or leave out {given}.",
        )
    tolerance = params.float_tolerance
    if not math.isfinite(tolerance) or tolerance < 0:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "float_tolerance must be a finite number that is not negative",
            "Use a small non-negative number, e.g. 1e-9 (the default), or 0 for an exact match.",
        )


_DIFFERENCES = (
    "mismatched_values",
    "only_left",
    "only_right",
    "group_differences",
    "left_duplicate_keys",
    "right_duplicate_keys",
)


def _differs(summary: Mapping[str, Any]) -> bool:
    return any(summary[k] for k in _DIFFERENCES)


def _tables_differ(s: Mapping[str, Any]) -> Issue:
    """The counts of what differs: numbers only, never a key or a value."""
    return Issue(
        "TABLES_DIFFER",
        f"the tables differ: {s['mismatched_values']} value, {s['only_left'] + s['only_right']} "
        f"key-only ({s['only_left']} left, {s['only_right']} right) and "
        f"{s['group_differences']} group differences; duplicate keys: "
        f"{s['left_duplicate_keys']} left, {s['right_duplicate_keys']} right",
        "The report's `mismatches`, `groups` and `duplicate_keys` hold up to `sample_rows` "
        "of each (--json shows them). Skip columns that differ by design with exclude, "
        "or fix the data.",
        ErrorCategory.CONFLICT,
    )


HANDLERS = (Stats, Check, Reconcile, ReadRules)
