"""Notes and contracts: what a lake table carries besides its rows, kept in main (light: no
driver).

`dataset.annotate` keeps a note with a table, and `dataset.contract` the quality rules every
write to it must keep; `dataset.show` says both. They live in the tenant's dataset catalog
(`DatasetCatalog`), keyed by the lake's scope id and the table's folder, so an alias change or
a scope rename keeps them. The rules are validated when they are set, and each relationship
rule's other table must be there then. Setting them opens no table, but for the hint of a rule
that names no column, which is refused; so a column the table does not have is found by a trial
`dataset.check(table, rules=...)`, or by the next write. A
write asks `dataset.contract_rules` for the rules, in a job while it is planned, and tests them
where it runs; `locking.py` keeps them the live ones until it has committed.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any

from toft.contracts import Issue
from toft.core import ages
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import holds_unmistakable_credential
from toft.core.rules import refuse_not_finite
from toft.dispatch import Handler, Outcome, Request
from toft_dataset import locking, refs
from toft_dataset.catalog import Change, DatasetCatalog, Key, contract_unreadable, key_of
from toft_dataset.handlers import DatasetHandler, Locating, column_names
from toft_dataset.params import AnnotateParams, ContractParams, ContractRulesParams
from toft_dataset.rulesets import (
    MAX_RULES_BYTES,
    given_rules,
    refuse_constant,
    relationship_targets,
    rules_forms,
    rules_in_file,
)

MAX_NOTE_CHARS = 4000  # a note says what a table is; a longer document belongs in a file
_UNIQUE = '{"type":"unique","columns":["id"]}'  # the rule a hint shows


class Annotate(DatasetHandler):
    """Keep a note with a lake table, which dataset show says; an empty note clears it.

    The note is the table's, whatever the version, and stays when the lake's alias changes or
    the table is dropped and restored."""

    name = "dataset.annotate"
    params_cls = AnnotateParams
    safety_tier = "S1"
    asks_first = "A note the table has now is replaced, and toft keeps no copy of it."
    history_keys = ("table", "updated_at")
    persons_words = ("note",)

    def on_handle(self, request: Request) -> Outcome:
        p: AnnotateParams = request.params
        note = _note(p.note)
        ask = Locating(self.context)
        found, artifact = _table(ask, p.table, "a note is every version's")
        now = _now()
        with DatasetCatalog.for_tenant(self.context.tenant) as cat:
            change = cat.set_note(key_of(found), note, now, was=p.was)
        if change is None:
            raise _changed_since(found.ref.name, "note", "NOTE_CHANGED")
        return Outcome(
            report={"table": found.ref.name, "note": note, "updated_at": now},
            warnings=_replaced(ask, found, change),
            artifacts=refs.touched(artifact),
        )


class Contract(DatasetHandler):
    """Set a lake table's contract: quality rules every write to the table must keep.

    The rules (inline, or a TOML file of [[rules]] tables in a scope, as dataset check takes
    them) replace the whole contract; `clear=True` removes it. Every write then checks the
    table as it would be after the write, and writes nothing when an error-level rule fails
    (CONTRACT_FAILED); a failed warn-level rule is a CONTRACT_WARNING. A write under way keeps
    the contract it began with, so a change waits for it, then is refused (TABLE_BUSY, naming
    the write's run). The rules are validated now, and a relationship rule's other table must
    be there. An `expect` rule with a condition that names no column (in quotes a name is a text)
    is refused, as it is the same for each row; `put_back=True` sets the rules of a contract that
    the table had, with such a one. A column the table does not have is not looked for: try the
    rules first, with `toft dataset check TABLE --rules ...`."""

    name = "dataset.contract"
    asks_first = (
        "The rules the table's contract has now are replaced, and toft keeps no copy of them."
    )
    params_cls = ContractParams
    safety_tier = "S1"
    history_keys = ("table", "rules", "replaced", "cleared", "changed")

    def on_handle(self, request: Request) -> Outcome:
        p: ContractParams = request.params
        ask = Locating(self.context)
        found, artifact = _table(ask, p.table, "a contract is every version's", write=True)
        rules = _cleared(p) if p.clear else self._rules(ask, p, found)
        # a missing other table is refused now, not at every write; each one's lake is kept
        # with the rules, as its alias may be another lake's one day
        others = relationship_targets(ask, rules or [], own=found.ref.name)
        lakes = {to: other.lake_id for to, other in others.items()}
        lakes[found.ref.name] = found.lake_id  # for a rule that names the table itself
        with locking.changing(found):  # no write goes on under the rules it replaces
            refs.require_table(found)  # a drop may have ended since
            with DatasetCatalog.for_tenant(self.context.tenant) as cat:
                key, now = key_of(found), _now()
                change = cat.set_rules(key, rules, now, lakes=lakes, replaces=p.replaces)
        if change is None:
            raise _changed_since(found.ref.name, "contract", "CONTRACT_REPLACED")
        return Outcome(
            report={
                "table": found.ref.name,
                "rules": 0 if rules is None else len(rules),
                "replaced": change.had_rules and rules is not None,
                "cleared": p.clear,
                "changed": change.changed,
                "id": change.contract_id,
            },
            warnings=_replaced(ask, found, change),
            artifacts=refs.touched(artifact),
        )

    @staticmethod
    def _rules(ask: refs.Locator, p: ContractParams, found: refs.Located) -> list[dict[str, Any]]:
        """The rules given, read and validated here: RULES_REQUIRED when there are none,
        RULES_TOO_LARGE past the size a rules file may have, as every write reads them."""
        table, old = found.ref.name, p.put_back
        rules = given_rules(
            p,
            command="contract",
            read=lambda scope, path: rules_in_file(
                ask, scope, path, command="contract", stored=old
            ),
            stored=old,
        )
        if rules is None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "RULES_REQUIRED",
                "dataset.contract needs the rules to keep, or clear=True to remove them",
                f"{rules_forms('contract', _UNIQUE, table)}; or remove the contract: toft "
                f"dataset contract {table} --clear.",
            )
        if not old:
            refuse_constant(rules, lambda: column_names(found))
            refuse_not_finite(rules)
        if len(json.dumps(rules).encode()) > MAX_RULES_BYTES:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "RULES_TOO_LARGE",
                f"the rules are over 1 MiB, the most {table}'s contract may hold",
                "Keep a long list of accepted values in a lake table of its own, and name it "
                "in a relationship rule.",
            )
        for place, rule in enumerate(rules, 1):
            if any(map(holds_unmistakable_credential, _texts(rule))):
                raise _holds_credential(f"rule {place} ({rule['type']})", "contract")
        return rules


def _cleared(p: ContractParams) -> None:
    """No rules, for `clear=True`, which takes none: INVALID_PARAMS when some are given."""
    if (p.rules, p.rules_scope, p.rules_file) != (None, None, None):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "pass rules or clear, not both",
            "New rules replace the whole contract already; clear=True (--clear) removes it and "
            "takes no rules.",
        )


class ContractRules(DatasetHandler):
    """Read a lake table's contract rules, for a write or a check (none when it has none)."""

    name = "dataset.contract_rules"
    params_cls = ContractRulesParams
    hidden = True
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        ref = refs.parse_table(request.params.table)
        catalog = DatasetCatalog.existing(self.context.tenant)
        entry = None
        if catalog is not None:
            with catalog:
                entry = catalog.entry(Key(request.params.lake_id, ref.table))
        if entry is not None and entry.unreadable is not None:  # no write goes on unchecked
            raise contract_unreadable(ref.name)
        if entry is None or entry.rules is None:
            return Outcome(report={"rules": [], "lakes": {}, "id": None}, metrics={"rules": 0})
        report = {"rules": entry.rules, "lakes": entry.lakes, "id": entry.contract_id}
        return Outcome(report=report, metrics={"rules": len(entry.rules)})


def _table(
    ask: refs.Locator, text: str, why: str, *, write: bool = False
) -> tuple[refs.Located, str | None]:
    """The table named `text`, which must be there (`write`: its path to write), and its
    artifact, which the call touches (`@last`)."""
    ref = refs.parse_table(text)
    refs.no_version(ref, why)
    found = refs.locate(ask, ref, write=write)
    refs.require_table(found)
    return found, refs.artifact_id(ask, ref)


def _replaced(ask: refs.Locator, found: refs.Located, change: Change) -> tuple[Issue, ...]:
    """DROPPED_ENTRY_REPLACED when the change took the place of a dropped table's note and
    contract, so restoring that table brings it back without them. Its restore is named only
    while its trash item is there."""
    tid = change.replaced_dropped
    if tid is None:
        return ()
    head = f"a dropped table named {found.ref.name} (trash id {tid}) had a note or contract, which "
    if any(str(item["trash_id"]) == tid for item in ask("storage.trash_list")["trash"]):
        said = "this one replaced: restoring it brings it back without them"
        hint = (
            f"If you restore it (toft dataset restore {tid}), set its contract and note again: "
            "toft dataset contract, toft dataset annotate."
        )
    else:
        said = "this one replaced; its trash item is gone, so that table cannot come back"
        hint = "Nothing to do: the note and contract are this table's own now."
    return (Issue("DROPPED_ENTRY_REPLACED", head + said, hint),)


def _changed_since(table: str, what: str, code: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        code,
        f"{table} has another {what} by now than the one you read: nothing was changed",
        f"Read it again (toft dataset show {table}), then change what is there now.",
    )


def _note(text: str) -> str | None:
    """The note to keep, trimmed; None, to clear it, when it is empty."""
    note = text.strip()
    if len(note) > MAX_NOTE_CHARS:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"the note is {len(note)} characters, over the {MAX_NOTE_CHARS} a note may have",
            "Say in a few lines what the table holds and where it comes from; keep a longer "
            "document in a file of a scope, and name it in the note.",
        )
    try:
        note.encode("utf-8")
    except UnicodeEncodeError:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "the note holds characters that are not text (a lone surrogate)",
            "Pass the note as plain text.",
        ) from None
    if holds_unmistakable_credential(note):
        raise _holds_credential("`note`", "note")
    return note or None


def _texts(value: Any) -> Iterator[str]:
    """Every text in a rule (one value, a list or a table of them), a table's keys too."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        yield from value
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _texts(item)


def _holds_credential(where: str, kept: str) -> HandlerError:
    """SECRET_IN_TEXT: what is kept and shown as given may hold no credential. Only text that
    is one beyond doubt is refused, as a note is a sentence and a rule may be SQL."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "SECRET_IN_TEXT",
        f"{where} holds a credential (a login, a token, a private key or a connection string), "
        f"and a table's {kept} is kept and shown as it is given",
        "Leave the credential out: keep it in the vault (toft vault add), and name its "
        "profile here if the text needs it.",
    )


def _now() -> str:
    return ages.own_stamp(ages.now())  # by it a repair tells an entry from the one it listed


HANDLERS: tuple[type[Handler], ...] = (Annotate, Contract, ContractRules)
