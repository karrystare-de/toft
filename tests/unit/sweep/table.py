"""Every operation against every rule of "Quality of life": `python -m tests.unit.sweep.table`
prints it as Markdown, and `--gaps` only its numbers.

A cell names the test that holds the rule for that operation, or says why there is nothing to
hold. Each is read from what the test itself goes by, so that no cell says more than is tested."""

from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Callable

from toft.core.errors import HandlerError
from toft.core.params import FieldInfo, describe
from toft.dispatch import OperationInfo, may_delete
from toft.session import operations

from ..test_asks_first import NEEDS_NO_QUESTION, NO_QUESTION_FOR, NO_QUESTION_IN_A_TERMINAL
from .calls import VALUES
from .test_dry_runs import DRY, MAKES_ONE, NO_CHANGE, NO_DRY_RUN
from .test_names import NAMES, NO_SHORTCUT, NOT_CLOSE, NOTHING_TO_OFFER
from .test_params import BARE, NOT_COMPLETED, may_change

TESTED = "tested"
DRY_NAMES = {o.name for o in DRY}
CHANGES = may_change()
COMPLETED = {o.name for o, _ in NAMES}


def refusal(o: OperationInfo) -> str:
    return TESTED  # test_params.py: each param unknown, missing, one letter off and of a wrong type


def close_names(o: OperationInfo) -> str:
    named = [f for f in describe(o.params_cls) if f.complete]
    if not named:
        return "no param names a thing"
    if o.needs_terminal:
        return "it opens an editor: its module's own test"
    why = [NOT_CLOSE[key] for f in named if (key := f"{o.name}.{f.name}") in NOT_CLOSE]
    return TESTED if len(why) < len(named) else "; ".join(dict.fromkeys(why))


def defaults(o: OperationInfo) -> str:
    return TESTED  # test_params.py: no default loses a thing, and a bare call is told of (`BARE`)


def asks(o: OperationInfo) -> str:
    if o.value_required:
        return "it takes rows, from Python alone: refused with how (test_answers.py)"
    if any(f.required for f in describe(o.params_cls)):
        return TESTED
    return BARE.get(o.name, "it needs nothing")


def answers(o: OperationInfo) -> str:
    return (
        TESTED if o.name not in VALUES else "it takes rows, from Python alone: its module's tests"
    )


def completes(o: OperationInfo) -> str:
    fields = describe(o.params_cls)
    if o.name in COMPLETED:
        keys = [f"{o.name}.{f.name}" for f in fields if f.complete]
        why = [NOTHING_TO_OFFER[key] for key in keys if key in NOTHING_TO_OFFER]
        return TESTED if len(why) < len(keys) else "; ".join(why)
    if o.needs_terminal and any(f.complete for f in fields):
        return "it opens an editor: its kind of name is tested with the others"
    why = [NOT_COMPLETED[key] for f in fields if (key := f"{o.name}.{f.name}") in NOT_COMPLETED]
    return "; ".join(dict.fromkeys(why)) or "no param names a thing"


def shortcut(o: OperationInfo) -> str:
    kinds = [f.complete for f in describe(o.params_cls) if f.complete]
    if not kinds:
        return "no param names a thing"
    why = [NO_SHORTCUT[kind] for kind in kinds if kind in NO_SHORTCUT]
    return TESTED if len(why) < len(kinds) else "; ".join(dict.fromkeys(why))


def notebook(o: OperationInfo) -> str:
    """Whether a cell of a real kernel shows its answer and gives it to Arrow (test_kernel.py)."""
    if o.needs_terminal:
        return "it opens an editor in the terminal: a cell refuses it, and says so"  # there too
    return TESTED if o.needs_tenant else "a command without a tenant: no session has it"


def dry_run(o: OperationInfo) -> str:
    if o.name in DRY_NAMES:
        return TESTED
    if why := NO_DRY_RUN.get(o.name) or NO_CHANGE.get(o.name):
        return why
    if o.name not in CHANGES:
        return "it changes nothing"  # test_reads_only.py
    if any(f.name == "repair" for f in describe(o.params_cls)):
        return "without `repair` it lists what that would mend, and changes nothing"
    if any(f.name == "to" for f in describe(o.params_cls)) and o.safety_tier == "S0":
        return "it reads rows; the table that `to` names is written once they are all read"
    return MAKES_ONE if o.safety_tier != "S0" else "it only reads"


def asks_first(o: OperationInfo) -> str:
    """Whether a terminal asks before it, or why only the console does."""
    if may_delete(o):
        return TESTED  # test_deleting.py
    if o.name in NO_QUESTION_IN_A_TERMINAL:
        return NO_QUESTION_IN_A_TERMINAL[o.name]
    why = [
        NO_QUESTION_FOR.get((f"{o.name}.{f.name}", value)) or NO_QUESTION_FOR[f.name, value]
        for f in describe(o.params_cls)
        for value, _ in f.asks_first
    ]
    if why:
        return "; ".join(dict.fromkeys(why))
    return NEEDS_NO_QUESTION[o.name] if o.name in CHANGES else "it changes nothing"


RULES: dict[str, Callable[[OperationInfo], str]] = {
    "1 refusal": refusal,
    "1 close names": close_names,
    "2 defaults": defaults,
    "2 asks": asks,
    "3 --json": answers,
    "4 completion": completes,
    "4 @last": shortcut,
    "5 notebook": notebook,
    "6 dry run": dry_run,
    "6 asks first": asks_first,
    "7 exit code": answers,
    "8 no secret": answers,
}
KIT = "a kit, which plugins/toolkit/tests run: its params are in its script"
UNREADY = "a kit that is not ready to be called: refused, with how to run it (test_params.py)"
CHILD = "only a module calls it"
HIDDEN = "no person types it: the console's or a module's"


def kit_params(o: OperationInfo) -> list[FieldInfo] | None:
    """The params of a kit, or None for one that is not ready to be called."""
    try:
        return describe(o.params_cls)
    except HandlerError:
        return None


def row(o: OperationInfo) -> dict[str, str]:
    if o.child_only:
        return dict.fromkeys(RULES, CHILD)
    if o.late:
        ready = kit_params(o) is not None
        return dict.fromkeys(RULES, KIT if ready else UNREADY) | {"1 refusal": TESTED}
    if o.hidden:
        return dict.fromkeys(RULES, HIDDEN) | {"1 refusal": TESTED}
    return {rule: cell(o) for rule, cell in RULES.items()}


def table() -> dict[str, dict[str, str]]:
    return {o.name: row(o) for o in sorted(operations(), key=lambda o: o.name)}


def main(words: list[str]) -> int:
    made = table()
    if "--gaps" not in words:
        print(f"| operation | {' | '.join(RULES)} |\n|{'---|' * (len(RULES) + 1)}")
        for name, cells in made.items():
            print(f"| `{name}` | {' | '.join(cells.values())} |")
        print()
    shown = {n: c for n, c in made.items() if not {CHILD, KIT, UNREADY, HIDDEN} & {*c.values()}}
    print(f"{len(made)} operations, {len(shown)} that a person runs and main knows the params of")
    for rule in RULES:
        cells = Counter(c[rule] for c in shown.values())
        print(f"- {rule}: {cells[TESTED]} tested, {len(shown) - cells[TESTED]} with a reason")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
