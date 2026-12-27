"""The rules a call is given and what their verdicts say (light: no driver): a check's rules, a
contract's, from a rules file or inline, the other tables their relationship rules name, and
the failed ones as a message names them. `quality.py` and `contracts.py` read rules here, and
a write (`handlers.py`) the targets and the verdicts of its table's contract."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from toft.contracts import Issue
from toft.core import dsl
from toft.core import rules as core_rules
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError, close_names, did_you_mean
from toft.core.scoped_paths import ScopedPath
from toft.core.sql import ident
from toft.dispatch import HISTORY_TEXT_MAX
from toft_dataset import refs
from toft_dataset.params import CheckParams, ContractParams

MAX_RULES_BYTES = 1024 * 1024  # a rules file is a list of [[rules]] tables: 1 MiB is plenty
UNABLE = "it cannot run on the table"  # the `detail` of a warn-level rule that could not run
_WARN = core_rules.RuleLevel.WARN


def file_form(command: str, table: str = "sales.orders") -> str:
    """How `toft dataset COMMAND` (check or contract) takes a rules file, for a hint."""
    return f"toft dataset {command} {table} --rules-scope work/rules --rules-file orders.toml"


def rules_forms(command: str, rule: str, table: str = "sales.orders") -> str:
    """Both ways `command` takes rules, `rule` the one the inline form shows (JSON, with no
    space in it: a shell passes it whole, and the hint reads as one command)."""
    return (
        f"Pass rules inline: toft dataset {command} {table} --rules '[{rule}]'; or from a TOML "
        f"file in a scope: {file_form(command, table)}"
    )


def rules_in_file(
    ask: refs.Locator, scope: str, path: str, *, command: str, stored: bool = False
) -> list[dict[str, Any]]:
    """The validated rules of the TOML file `path` in `scope`, read in main for `toft dataset
    COMMAND`. Messages name the file as `scope:path`, never a host path."""
    if not PurePosixPath(path.strip().replace("\\", "/")).parts:  # "", "." and the like
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "the rules file path is empty: it must name a file inside the scope",
            f"Pass the file's path inside the scope, as in: {file_form(command)}",
        )
    shown = f"{scope}:{path}"
    # storage refuses `..`, links that lead out and a scope that is not there
    text = _rules_text(ask.path(scope, path), shown)
    return core_rules.load_rules(core_rules.parse_rules_toml(text, source=shown), stored=stored)


def _rules_text(path: ScopedPath, shown: str) -> str:
    """The file's text: RULES_TOO_LARGE past 1 MiB (refused by its size before it is read, and
    the read is capped in case the file grows), RULES_UNREADABLE for what cannot be read:
    the caller named a file that is no rules file, whatever the reason."""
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
    except OSError:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "RULES_UNREADABLE",
            f"the rules file {shown} cannot be read",
            _near_files(path)
            + "See the scope's files with toft storage show SCOPE: the path must name a file.",
        ) from None


def _near_files(path: ScopedPath) -> str:
    """`Did you mean `name`? ` from the files beside `path`: names only, never a path."""
    try:
        names = [p.name for p in path.parent.iterdir() if p.is_file()]
    except (OSError, HandlerError):  # the folder is gone or refused: nothing to suggest
        return ""
    near = did_you_mean(path.name, names)
    return f"{near} " if near else ""


def _too_large(shown: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "RULES_TOO_LARGE",
        f"the rules file {shown} is over 1 MiB",
        "A rules file is a list of [[rules]] tables; split a large one into several files.",
    )


def given_rules(
    params: CheckParams | ContractParams,
    *,
    command: str,
    read: Callable[[str, str], list[dict[str, Any]]],
    stored: bool = False,
) -> list[dict[str, Any]] | None:
    """The rules a call was given: inline (validated here), or the TOML file `rules_file`
    in `rules_scope`, which `read` reads and validates in main; None when it was given
    neither. Both, or half the file pair, is INVALID_PARAMS. `stored`: they are a contract's that
    the table had, and mean what they meant."""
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
        return core_rules.load_rules(list(params.rules), stored=stored)
    if scope is None and path is None:
        return None
    if scope is None or path is None:
        missing = "rules_scope" if scope is None else "rules_file"
        given = "rules_file" if scope is None else "rules_scope"
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"{given} needs {missing} too: a rules file is a path inside a scope",
            f"Add {missing}, as in: {file_form(command)}",
        )
    return read(scope, path)


# -- a rule that is the same for each row ------------------------------------------------------

_SAME_FOR_EACH = "a condition names no column, so it is the same for each row"


def refuse_constant(
    rules: Sequence[Mapping[str, Any]], columns: Callable[[], Sequence[str]]
) -> None:
    """INVALID_RULES for the first of the new `rules` that is the same for each row
    (`core_rules.constant_rules`): it would pass, or fail, whatever the table holds. `columns` gives
    the table's, for the hint: it is asked only then, as good rules need no look at the table."""
    constant = core_rules.constant_rules(rules)
    if constant:
        place, texts = constant[0]
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            core_rules.INVALID_RULES,
            f"rule {place} (expect): {_SAME_FOR_EACH}",
            _name_a_column(texts, columns()),
        )


def constant_in_contract(
    table: str, rules: Sequence[Mapping[str, Any]], columns: Sequence[str] | None = None
) -> Issue | None:
    """CONTRACT_RULE_CONSTANT: rules of `table`'s contract that are the same for each row, from
    before toft refused such a one. They keep their meaning. With the table's `columns` the hint
    says what to write in their place, else where that is said."""
    constant = core_rules.constant_rules(rules)
    if not constant:
        return None
    places = " and ".join(str(place) for place, _ in constant)
    if columns is None:
        hint = f"See what to write instead with: toft dataset show {table}."
    else:
        texts = [text for _, of_one in constant for text in of_one]
        hint = f"{_name_a_column(texts, columns)} {_set_contract(table)}."
    return Issue(
        "CONTRACT_RULE_CONSTANT",
        f"rule{'s' * (len(constant) > 1)} {places} (expect) of {table}'s contract: "
        f"{_SAME_FOR_EACH}",
        hint,
    )


def _name_a_column(texts: Sequence[str], columns: Sequence[str]) -> str:
    """How to name the column that one of `texts`, a rule's, is the name of or close to. None of
    `texts` is repeated: one may be a value. A lake table's column has no other name in a rule, so
    one that an expression can't write goes in a rule of another type."""
    found, asks = dsl.meant_columns(texts, columns), ""
    if not found:
        found = tuple(near for text in texts for near in close_names(text, columns, most=1))[:1]
        asks = "".join(f"Did you mean `{near}`? " for near in found)
    if not found:
        hint = "Name a column of the table, without quotes, such as status == 'open'."
        if columns:
            hint += f" The columns are {refs.listed(columns)}."
        for column in _unwritten(columns or ["Unit price"])[:1]:
            hint += f" An expression can't write {column}. {_other_rules(column)}"
        return hint
    a_text = f"{asks}In quotes {'it' if len(found) == 1 else 'each'} is a text"
    unwritten = _unwritten(found)
    if not unwritten:
        return f"{a_text}: write {' and '.join(found)} without quotes."
    which = "that name" if len(found) == 1 else " and ".join(unwritten)
    return f"{a_text}, and an expression can't write {which}. {_other_rules(unwritten[0])}"


def _unwritten(columns: Sequence[str]) -> list[str]:
    """Those of `columns` whose name an expression can't write."""
    return [column for column in columns if not dsl.can_name(column)]


def _other_rules(column: str) -> str:
    """The rules that take a column's name as it is."""
    rule = {"type": "accepted_values", "column": column, "values": ["open"]}
    return (
        "A rule of another type takes the name as it is: "
        f"{json.dumps(rule, ensure_ascii=False)}, or one of not_null, unique or range. For any "
        "other condition, a sql rule selects the rows that break it: SELECT * FROM data WHERE "
        f"{ident(column)} = 'cancelled'."
    )


# -- a contract's rules ------------------------------------------------------------------------


@dataclass(frozen=True)
class Tested:
    """The rules a write or a check tests a table by (a contract's: none when the table has no
    contract), and where each relationship rule's other table is, by the rule's `to` (None: a
    warn-level rule's that is not there, so the rule cannot run). `contract_id`: the
    contract's, when they are one."""

    rules: list[dict[str, Any]]
    targets: Mapping[str, refs.Located | None]
    contract_id: str | None = None

    @property
    def levels(self) -> list[Classification]:
        """The levels of the tables the relationship rules read."""
        return [target.level for target in self.targets.values() if target is not None]


def contract_of(
    ask: refs.Locator, ref: refs.TableRef, lake_id: str, *, stamp: str | None = None
) -> Tested:
    """The table's contract (`dataset.contract_rules`, answered in main) and its targets:
    `plan()` and the handler ask the same things. A write asks by the contract's `stamp`
    (`locking.py`), so a job whose plan saw another one gets no answer (NOT_GRANTED).
    CONTRACT_UNREADABLE when what is stored is damaged, so no write goes on unchecked."""
    asked = ask("dataset.contract_rules", table=ref.name, lake_id=lake_id, stamp=stamp)
    rules = list(asked["rules"])
    targets = contract_targets(ask, ref, lake_id, rules, asked["lakes"])
    return Tested(rules, targets, asked["id"])


def relationship_targets(
    ask: refs.Locator, rules: Sequence[Mapping[str, Any]], *, own: str | None = None
) -> dict[str, refs.Located]:
    """Each other table the relationship rules given to a call name, by the rule's `to`, and
    it must exist (TABLE_NOT_FOUND, with close names, while planning). Its current version is
    read: a `to` with `@N` is refused by `load_rules`, which runs first. `own`, the table a
    contract is set for, is left out: a rule that names it reads the table being checked."""
    named = [to for to in named_tables(rules) if to != own]
    return {to: refs.find_table(ask, refs.parse_table(to)) for to in named}


def contract_targets(
    ask: refs.Locator,
    ref: refs.TableRef,
    lake_id: str,
    rules: Sequence[Mapping[str, Any]],
    lakes: Mapping[str, str],
    *,
    find: Callable[[refs.Locator, refs.TableRef], refs.Located] = refs.find_table,
    warn_too: bool = False,
) -> dict[str, refs.Located | None]:
    """Each other table the contract of `ref` (in lake `lake_id`) names. A rule names it by
    its lake's alias, and `lakes` says which lake that was when the contract was set (by the
    rule's `to`, its scope id): an alias another lake has now names another table, which is
    refused, never read. So is one that is gone; but a warn-level rule never stops a write, so
    its target is None then (`warn_too`: refused as well, for the doctor, which also gives a
    `find` that remembers what it found)."""
    targets: dict[str, refs.Located | None] = {}
    for to, (place, level) in named_tables(rules).items():
        if to == ref.name and lakes.get(to) == lake_id:
            continue  # the table itself: the rule reads it as the write leaves it
        try:
            found = find(ask, refs.parse_table(to))
            if found.lake_id != lakes.get(to):
                raise _another_lake(found.ref.alias)
            targets[to] = found
        except HandlerError as exc:
            if level == _WARN and not warn_too:
                targets[to] = None
            elif exc.category is ErrorCategory.NOT_FOUND:
                raise _stale_target(ask, exc, ref.name, place, to, lakes.get(to)) from None
            else:
                raise
    return targets


def named_tables(rules: Sequence[Mapping[str, Any]]) -> dict[str, tuple[int, str]]:
    """The tables the relationship rules name, in order, each with the place (from 1) and
    level of the first rule that needs it: an error-level one, if any does."""
    named: dict[str, tuple[int, str]] = {}
    for place, rule in enumerate(rules, 1):
        if rule["type"] == core_rules.RuleType.RELATIONSHIP:
            was = named.get(rule["to"])
            if was is None or (was[1], rule["level"]) == (_WARN, core_rules.RuleLevel.ERROR):
                named[rule["to"]] = (place, rule["level"])
    return named


def _another_lake(alias: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "LAKE_NOT_FOUND",
        f"the alias {alias!r} is another lake's now than when the contract was set",
    )


def _stale_target(
    ask: refs.Locator, exc: HandlerError, table: str, place: int, to: str, lake_id: str | None
) -> HandlerError:
    """A contract's relationship target that is not there. Every write stays refused
    (fail-closed) until the table is back, or the contract names it as it is now."""
    where = _where_now(ask, refs.parse_table(to), lake_id)
    return HandlerError(
        exc.category,
        exc.code,
        f"rule {place} (relationship) of {table}'s contract names {to}: {exc.message}",
        f"{where or exc.hint or ''} {_set_contract(table)}; see it with: toft dataset show "
        f"{table}.".lstrip(),
    )


def _where_now(ask: refs.Locator, ref: refs.TableRef, lake_id: str | None) -> str:
    """Where a contract's target went, and what brings it back: its lake (`lake_id`) has
    another alias, or the table or its lake is in the trash. "" when none of these is so, and
    in a job, which may ask only what its plan did."""
    try:
        alias = next((row["alias"] for row in refs.lakes(ask) if row["id"] == lake_id), None)
        if alias is not None and alias != ref.alias:
            return f"An alias change moved it: name it {alias}.{ref.table}."
        trash = ask("storage.trash_list")["trash"]
    except HandlerError:
        return ""
    for item in reversed([item for item in trash if item["scope_id"] == lake_id]):  # newest
        if item["path"] is None:
            back = f"Its lake is in the trash: toft storage restore {item['trash_id']}"
        elif item["path"] == ref.table and item["lake_table"]:
            back = f"It is in the trash: toft dataset restore {item['trash_id']}"
        else:
            continue
        return f"{back} brings it back. Otherwise take the rule out."
    return ""


def rule_cannot_run(exc: core_rules.RuleNotRun, table: str) -> core_rules.Verdict:
    """A rule of `table`'s contract that cannot run on it (a column the table does not have,
    SQL the engine or its sandbox refuses). An error-level one refuses the call: the contract
    is what to fix. A warn-level one never stops a write, so it is a failed verdict, which
    says so (`UNABLE`); but one that was cut short (an interrupt, no memory left) tells nothing
    of the table, and refuses the call too. What the engine says of a rule can repeat it, and it
    may hold a value, so that is left out: a check with the same rules says it."""
    if exc.rule_is_wrong and exc.rule.get("level") == _WARN:
        return core_rules.verdict(exc.place, exc.rule, passed=False, detail=UNABLE)
    raise not_run(exc, table) from None


def not_run(exc: core_rules.RuleNotRun, table: str) -> HandlerError:
    """The error of a rule of `table`'s contract that cannot run on it."""
    return HandlerError(
        exc.category,
        exc.code,
        f"rule {exc.place} ({exc.rule['type']}) of {table}'s contract cannot run on the table"
        + (f": {exc.safe}" if exc.safe else ""),
        f"{exc.safe_hint} {try_rules(table)}".lstrip(),
    )


def no_query(exc: core_rules.RuleNotRun, table: str) -> HandlerError:
    """RULE_NOT_A_QUERY: a `sql` or `expect` rule whose own text can't stand in a statement."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "RULE_NOT_A_QUERY",
        f"rule {exc.place} ({exc.rule['type']}) of {table}'s contract can't be written as a "
        "statement of its own",
        "A check shows some of the rows that break it. A statement has the rows by the name `data` "
        "alone, so a rule that writes that name another way (main.data, query_table('data')), or a "
        f"text with a line end of another kind, has none. {_set_contract(table)}.",
    )


def try_rules(table: str) -> str:
    """How to see why a contract's rule cannot run, and to put it right."""
    return (
        f"Try the rules to see why: toft dataset check {table} --rules-scope SCOPE "
        f"--rules-file FILE. {_set_contract(table)}."
    )


def _set_contract(table: str) -> str:
    """What to do about a contract that is wrong."""
    return (
        f"Then set the contract again: toft dataset contract {table} --rules-scope SCOPE "
        "--rules-file FILE (or --rules '[...]')"
    )


def broken(verdicts: Sequence[core_rules.Verdict]) -> str | None:
    """The rules that did not hold, as run history and a version's commit keep them: each one's
    place and how many rows broke it, or `-` when it could not run (`4:- 2:6`); None when each
    held. It ends in `+` when there are more than history keeps of a text; those that could not
    run come first, as they say most. A rule's name and bounds may hold a value, so they are left
    out."""
    said = ""
    went = [(v.detail != UNABLE, place, v) for place, v in enumerate(verdicts, 1) if not v.passed]
    for ran, place, verdict in sorted(went, key=lambda one: one[:2]):
        one = f"{place}:{verdict.violations if ran else '-'}"
        if len(said) + len(one) + 3 > HISTORY_TEXT_MAX:
            return f"{said} +"
        said = f"{said} {one}".lstrip()
    return said or None


def verdict_counts(verdicts: Sequence[core_rules.Verdict]) -> dict[str, int]:
    """The metrics of a check or a checked write: rules run, failed and warned."""
    failed, warned = core_rules.failed_rules(verdicts), core_rules.warned_rules(verdicts)
    return {"rules": len(verdicts), "failed": len(failed), "warned": len(warned)}
