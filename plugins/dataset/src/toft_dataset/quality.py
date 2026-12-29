"""`dataset.stats`, `dataset.check`, `dataset.rule_query`, `dataset.reconcile` and
`dataset.read_rules`: what lake tables hold, whether they keep their rules, which rows do not, and
whether two of them agree (light: no driver).

stats, check and reconcile run in a runtime: in main, dataset only reads, writes and queries
lake tables and checks a written table's contract (ADR 0004), so they start a runtime with
the dataset feature, duckdb with it, though main has duckdb for its queries and contracts.
`plan()` asks main what they need (`refs.locate`, and a rules file's rules: main reads the
file, `dataset.read_rules`, so the ticket carries the parsed rules and the runtime reads no
file), and the handler asks again with the same params, answered from the ticket. One
function makes both sets of calls (`_setup`, `_sides`), so they always match. Each reads
every row of one table version on a DuckDB connection of the call's own, which spills to the
call's temp scope (`_spill`).

A failed rule is a *returned* FAILED outcome, not a raised error, so the verdicts (and their
sample rows) survive in the report; so is a reconcile that finds differences.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue, Status
from toft.core import rules as core_rules
from toft.core.classification import Classification, strictest
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import Outcome, Request
from toft.dispatch.values import temp_scope
from toft_dataset import refs
from toft_dataset.catalog import checked_as
from toft_dataset.handlers import DatasetHandler, Locating, Planning, Reading, column_names
from toft_dataset.params import (
    CheckParams,
    ReadRulesParams,
    ReconcileParams,
    RuleQueryParams,
    StatsParams,
)
from toft_dataset.rulesets import (
    UNABLE,
    Tested,
    broken,
    contract_of,
    given_rules,
    refuse_constant,
    relationship_targets,
    rules_forms,
    rules_in_file,
    try_rules,
    verdict_counts,
)

if TYPE_CHECKING:
    from toft.dispatch import Planner
    from toft_dataset.types.duckdb.reconcile import Summary

_NOT_NULL = '{"type":"not_null","column":"id"}'  # the rule a hint shows


class Stats(DatasetHandler):
    """Summarize a lake table: each column's type, minimum, maximum, distinct and null counts.

    DuckDB's SUMMARIZE over every row of the table (`alias.table@3`: version 3): one row per
    column with `column_type`, `min`, `max`, `approx_distinct` (an estimate of the distinct
    values, not an exact count), `avg`, `std`, the quartiles, `count` (the rows) and
    `null_count` (exact). Values are JSON-safe (decimals and times as text)."""

    name = "dataset.stats"
    params_cls = StatsParams
    runs_in = "runtime"  # a whole table read for its own sake: never in main (ADR 0004)
    history_keys = ("table", "version")
    tables = {
        "columns": {
            "column_name": str, "column_type": str, "min": str, "max": str,
            "approx_distinct": int, "avg": str, "std": str, "q25": str, "q50": str,
            "q75": str, "count": int, "null_count": int,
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
            report={
                "table": found.ref.name,
                "version": version.number,
                "version_id": version.id,
                "columns": columns,
            },
            metrics={"columns": len(columns), "rows": rows},
            classification=found.level,
        )


class Check(DatasetHandler):
    """Check a lake table against quality rules: one verdict per rule, with sample rows.

    Rules are `rules=[{"type": "not_null", "column": "id"}, ...]` (`--rules` as a JSON list)
    or a TOML file of [[rules]] tables (`rules_scope` and `rules_file`). `alias.table@3`
    checks version 3. The types are not_null, unique, accepted_values, range, relationship,
    freshness, sql, row_count, columns and expect; a rule's `level` is error (default) or
    warn. An `expect` rule names a column without quotes: one with a condition that names none is
    refused, as it is the same for each row. A `sql` rule selects the violating rows from view
    `data`, the checked table, and may read the views of the relationship targets the same check
    reads (`__to_0`, `__to_1`, ... in the order the rules name them); it never sees another lake
    table. The result is as strict as the strictest of the table's lake and its targets' lakes.

    With no rules, the table's contract is checked (`dataset.contract`), as its writes check
    it: over the table as it is now. RULES_REQUIRED when it has none.

    A failed error-level rule fails the call (RULE_FAILED, CLI exit 1) but the report keeps
    every verdict: `report["verdicts"]`, with up to `sample_rows` violating rows each. From
    Python a failed check raises OperationError; its `.result.report["verdicts"]` holds them.
    A failed warn-level rule is a RULE_WARNING and the call succeeds."""

    name = "dataset.check"
    params_cls = CheckParams
    runs_in = "runtime"  # a whole table read for its own sake: never in main (ADR 0004)
    # checked_as: which contract it checked, at which version; none for rules that were given.
    # broken: how each rule went, by place and count alone
    history_keys = ("table", "version", "checked_as", "broken")
    tables = {"verdicts": core_rules.VERDICT_COLUMNS}

    @classmethod
    def plan(cls, params: CheckParams, planner: Planner) -> None:
        _setup(Planning(planner), params)

    def on_handle(self, request: Request) -> Outcome:
        found, tested, kept = _setup(Locating(self.context), request.params)
        version, verdicts = duckdb_engine().check(
            found,
            tested.rules,
            tested.targets,
            spill=_spill(request),
            now=datetime.now(UTC),
            sample=self.context.config.sample_rows,
            kept=kept,
        )
        level = strictest(found.level, *tested.levels)
        told = {"table": found.ref.name, "version": version.number}
        told["checked_as"] = checked_as(tested.contract_id, *version)
        return _outcome(told, verdicts, level)


class RuleQuery(DatasetHandler):
    """Write the SELECT that finds the rows that break a rule of a lake table's contract.

    It is the check's own, with its values in the text and the version that was checked in the
    table's name, so it finds the rows that the check counted whenever it runs; but for a rule that
    looks into another table, which it reads as that is by then (`others`). `checked_as` says which
    contract at which version the caller means: CONTRACT_REPLACED when the table has another. A
    rule about the table as a whole has none (RULE_HAS_NO_ROWS), and neither has a `sql` rule that
    names its rows as only a check can (RULE_NOT_A_QUERY), nor one that would read an archived lake,
    which no query sees (LAKE_ARCHIVED). It reads no row."""

    name = "dataset.rule_query"
    params_cls = RuleQueryParams
    reads_only = True
    hidden = True  # the console's: a terminal has the check's own sample

    def on_handle(self, request: Request) -> Outcome:
        p: RuleQueryParams = request.params
        ask = Reading(self.context)
        found = refs.find_table(ask, refs.parse_table(p.table))
        name = found.ref.name
        tested = contract_of(ask, found.ref, found.lake_id)
        if not 0 < p.place <= len(tested.rules):
            raise _another_contract(name)
        told = duckdb_engine().finds(
            found, p.place, tested.rules, tested.targets, now=datetime.now(UTC)
        )
        if checked_as(tested.contract_id, *told.version) != p.checked_as:
            raise _another_contract(name)
        if told.sql is None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "RULE_HAS_NO_ROWS",
                f"rule {p.place} ({tested.rules[p.place - 1]['type']}) is about the table as a "
                "whole, so no row breaks it",
                f"A check says how far off it is: toft dataset check {name}.",
            )
        _refuse_archived(refs.lakes(ask), name, told.others)
        report = {"table": name, "version": told.version.number, "sql": told.sql}
        return Outcome(
            report={**report, "others": told.others},
            classification=strictest(found.level, *tested.levels),
        )


def _refuse_archived(lakes: Iterable[Mapping[str, Any]], table: str, others: Iterable[str]) -> None:
    """Refuse the statement of `table`'s rule when a query can't see each lake that it reads."""
    read = {name.partition(".")[0] for name in (table, *others)}
    for row in lakes:
        if row["alias"] in read and row.get("status") == "archived":
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "LAKE_ARCHIVED",
                f"the lake {row['alias']} is archived, and a query reads the active lakes alone",
                "A check shows some of the rows that break a rule all the same: toft dataset check "
                f"{table}. To query them, open the lake again: toft storage mark {row['name']} "
                "--status open.",
            )


def _another_contract(table: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CONTRACT_REPLACED",
        f"{table} or its contract is another by now than the one that was checked",
        f"Check it again: toft dataset check {table}.",
    )


class Reconcile(DatasetHandler):
    """Reconcile two lake tables, or two versions of one, and report what differs.

    Rows match by `keys` (case-insensitive column names). Values compare in a canonical form:
    NULL is not '', decimals compare at the wider scale, timestamps as UTC, text in NFC, floats
    within `float_tolerance`. `group_by` and `measures` also compare each measure's exact sum
    per group. A column that only one of them has is a difference; `exclude` skips columns that
    differ by design. `alias.table@3` names version 3:
    `sales.orders@3` against `sales.orders` compares two versions.

    The report holds `matched`, `summary` (exact counts), `duplicate_keys`, `mismatches` and
    `groups` (each capped at `sample_rows`). Any difference, duplicate keys included, fails
    the call (TABLES_DIFFER, CLI exit 1) and keeps the report. From Python it raises
    OperationError; its `.result.report` holds the details."""

    name = "dataset.reconcile"
    params_cls = ReconcileParams
    runs_in = "runtime"  # a whole table read for its own sake: never in main (ADR 0004)
    history_keys = ("left", "right", "left_version", "right_version", "matched")
    tables = {  # `key` and `group` map the columns a call names to their values
        "mismatches": {"key": dict, "column": str, "left_value": str, "right_value": str},
        "groups": {
            "measure": str, "group": dict, "left_value": str, "right_value": str,
            "difference": str,
        },
    }  # fmt: skip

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
        differs = summary.differs
        report = core_rules.json_safe(
            {
                "left": left.ref.name,
                "left_version": left_version,
                "right": right.ref.name,
                "right_version": right_version,
                "matched": not differs,
                "summary": asdict(summary),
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
            metrics={k: v for k, v in asdict(summary).items() if isinstance(v, int)},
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
        rules = rules_in_file(Locating(self.context), p.scope, p.path, command="check")
        return Outcome(report={"rules": rules}, metrics={"rules": len(rules)})


# -- check ---------------------------------------------------------------------------------


def _setup(ask: refs.Locator, params: CheckParams) -> tuple[refs.Located, Tested, bool]:
    """What a check needs, in the order its refusals come: the table, the rules (those given,
    else the table's contract, which the last value says), then each relationship target.
    `plan()` and the handler both call it, so they ask the same things."""
    found = refs.find_table(ask, refs.parse_table(params.table))
    rules = given_rules(
        params, command="check", read=lambda scope, path: _read_rules(ask, scope, path)
    )
    if rules is not None:
        refuse_constant(rules, lambda: column_names(found))
        return found, Tested(rules, relationship_targets(ask, rules)), False
    contract = contract_of(ask, found.ref, found.lake_id)
    if not contract.rules:
        name = found.ref.name
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "RULES_REQUIRED",
            f"{name} has no contract, so dataset.check needs rules to check it against",
            f"{rules_forms('check', _NOT_NULL, name)}. To keep rules with the table, and have "
            f"every write checked, give the same options to: toft dataset contract {name}.",
        )
    return found, contract, True


def _read_rules(ask: refs.Locator, scope: str, path: str) -> list[dict[str, Any]]:
    """A rules file's rules, read in main by `dataset.read_rules` (a job's are answered from
    its ticket)."""
    return list(ask("dataset.read_rules", scope=scope, path=path)["rules"])


def _outcome(
    told: dict[str, Any], verdicts: Sequence[core_rules.Verdict], level: Classification
) -> Outcome:
    """The verdicts as an outcome, with what else is `told` of the check: FAILED (returned, so
    the report stays) when an error-level rule failed, a warning for each failed warn-level
    rule. A message names a rule by its place and kind (`rule_places`)."""
    errors, warned = core_rules.failed_rules(verdicts), core_rules.warned_rules(verdicts)
    return Outcome(
        status=Status.FAILED if errors else Status.SUCCESS,
        report={**told, "broken": broken(verdicts), "verdicts": [v.to_dict() for v in verdicts]},
        warnings=tuple(
            _warning(
                core_rules.rule_places(verdicts, [v]),
                try_rules(told["table"]) if v.detail == UNABLE else _SAMPLES,
            )
            for v in warned
        ),
        errors=(_failure(len(errors), core_rules.rule_places(verdicts, errors)),) if errors else (),
        metrics=verdict_counts(verdicts),
        classification=level,
    )


def _failure(count: int, rules: str) -> Issue:
    return Issue(
        "RULE_FAILED",
        f"{count} rule{'s' * (count != 1)} failed: {rules}",
        "The report's `verdicts` hold every rule's result and up to `sample_rows` violating "
        "rows each in `sample` (toft dataset check ... --json; from Python, "
        "OperationError's .result.report; in a notebook sys.last_value is that error); fix the "
        "data, or the rule.",
        ErrorCategory.CONFLICT,
    )


_SAMPLES = "A warn-level rule does not fail the call; the report's `verdicts` hold its sample rows."


def _warning(rule: str, hint: str) -> Issue:
    return Issue("RULE_WARNING", f"warn rule failed: {rule}", hint)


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


def _tables_differ(s: Summary) -> Issue:
    """The counts of what differs, never a key or a value, and the columns that were not compared,
    as one of the tables has them only."""
    sides = ((s.only_left_columns, "left"), (s.only_right_columns, "right"))
    alone = ", ".join(f"{_first(names)} ({side})" for names, side in sides if names)
    return Issue(
        "TABLES_DIFFER",
        f"the tables differ: {s.mismatched_values} value, {s.only_left + s.only_right} "
        f"key-only ({s.only_left} left, {s.only_right} right) and "
        f"{s.group_differences} group differences; duplicate keys: "
        f"{s.left_duplicate_keys} left, {s.right_duplicate_keys} right"
        + (f"; columns of one table only: {alone}" if alone else ""),
        "The report's `mismatches`, `groups` and `duplicate_keys` hold up to `sample_rows` "
        "of each (--json shows them). Skip columns that differ by design, or that one table is "
        "to have alone, with `exclude`, or fix the data.",
        ErrorCategory.CONFLICT,
    )


def _first(names: Sequence[str]) -> str:
    """The first ten of `names`, and how many more there are."""
    more = len(names) - 10
    return ", ".join(names[:10]) + (f" and {more} more" if more > 0 else "")


HANDLERS = (Stats, Check, RuleQuery, Reconcile, ReadRules)
