"""The rules a call is given and what their verdicts say (light: no driver): a check's rules, a
contract's, from a rules file or inline, the other tables their relationship rules name, and
the failed ones as a message names them. `quality.py` and `contracts.py` read rules here, and
a write (`handlers.py`) the targets and the verdicts of its table's contract."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from toft.core import rules as core_rules
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.scoped_paths import ScopedPath
from toft_dataset import refs
from toft_dataset.params import CheckParams, ContractParams

MAX_RULES_BYTES = 1024 * 1024  # a rules file is a list of [[rules]] tables: 1 MiB is plenty
UNABLE = "it cannot run on the table"  # the `detail` of a warn-level rule that could not run
_WARN = core_rules.RuleLevel.WARN
_SHOWN = 5  # the failed rules a message names; the report's verdicts hold them all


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
    ask: refs.Locator, scope: str, path: str, *, command: str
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
    return core_rules.load_rules(core_rules.parse_rules_toml(text, source=shown))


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
            f"Add {missing}, as in: {file_form(command)}",
        )
    return read(scope, path)


@dataclass(frozen=True)
class Tested:
    """The rules a write or a check tests a table by (a contract's: none when the table has no
    contract), and where each relationship rule's other table is, by the rule's `to` (None: a
    warn-level rule's that is not there, so the rule cannot run)."""

    rules: list[dict[str, Any]]
    targets: Mapping[str, refs.Located | None]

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
    return Tested(rules, contract_targets(ask, ref, lake_id, rules, asked["lakes"]))


def relationship_targets(
    ask: refs.Locator, rules: Sequence[Mapping[str, Any]], *, own: str | None = None
) -> dict[str, refs.Located]:
    """Each other table the relationship rules given to a call name, by the rule's `to`, and
    it must exist (TABLE_NOT_FOUND, with close names, while planning). Its current version is
    read: a `to` with `@N` is refused by `load_rules`, which runs first. `own`, the table a
    contract is set for, is left out: a rule that names it reads the table being checked."""
    named = [to for to in _named(rules) if to != own]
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
    for to, (place, level) in _named(rules).items():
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


def _named(rules: Sequence[Mapping[str, Any]]) -> dict[str, tuple[int, str]]:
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
    says so (`UNABLE`). What the engine says of it can repeat the rule, which may hold a value,
    so that is left out: a check with the same rules says it."""
    kind = exc.rule["type"]
    if exc.rule.get("level") == _WARN:
        return core_rules.verdict(exc.place, exc.rule, passed=False, detail=UNABLE)
    raise HandlerError(
        exc.category,
        exc.code,
        f"rule {exc.place} ({kind}) of {table}'s contract cannot run on the table"
        + (f": {exc.safe}" if exc.safe else ""),
        f"{exc.safe_hint} {try_rules(table)}".lstrip(),
    ) from None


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


def failed_rules(verdicts: Sequence[core_rules.Verdict]) -> list[core_rules.Verdict]:
    """The error-level rules that failed: a check fails on them."""
    return [v for v in verdicts if v.level is core_rules.RuleLevel.ERROR and not v.passed]


def warned_rules(verdicts: Sequence[core_rules.Verdict]) -> list[core_rules.Verdict]:
    """The warn-level rules that failed: a warning each."""
    return [v for v in verdicts if v.level is core_rules.RuleLevel.WARN and not v.passed]


def verdict_counts(verdicts: Sequence[core_rules.Verdict]) -> dict[str, int]:
    """The metrics of a check or a checked write: rules run, failed and warned."""
    failed, warned = failed_rules(verdicts), warned_rules(verdicts)
    return {"rules": len(verdicts), "failed": len(failed), "warned": len(warned)}


def rule_places(
    verdicts: Sequence[core_rules.Verdict], picked: Sequence[core_rules.Verdict]
) -> str:
    """`picked` of a contract's `verdicts` (the first few), as a message names them: by place
    and kind, with a count (`rule 2 (unique): 3 violations`). A contract is stored, and a
    rule's name, bound or list may hold a value, so none is repeated."""
    places = {id(v): n for n, v in enumerate(verdicts, 1)}
    shown = [f"rule {places[id(v)]} ({v.type}): {_count(v)}" for v in picked[:_SHOWN]]
    return _few(shown, len(picked))


def _count(verdict: core_rules.Verdict) -> str:
    """How far off a verdict is, in counts, or that the rule cannot run: a row_count rule's
    `detail` is `<n> rows, <its bound>`, and the bound is the rule's."""
    if verdict.detail is not None:
        return verdict.detail.partition(",")[0]
    return f"{verdict.violations} violation{'s' * (verdict.violations != 1)}"


def rule_labels(verdicts: Sequence[core_rules.Verdict]) -> str:
    """The rules' labels and violation counts (the first few): never a value from a row."""
    shown = [f"{v.rule} ({v.detail or f'{v.violations} violations'})" for v in verdicts[:_SHOWN]]
    return _few(shown, len(verdicts))


def _few(shown: Sequence[str], count: int) -> str:
    """The first of `count` things, and how many more there are."""
    more = count - len(shown)
    return "; ".join(shown) + (f"; and {more} more" if more > 0 else "")
