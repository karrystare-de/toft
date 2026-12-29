"""The step that tests rows: `check`, with the rules of `toft.core.rules`, as `dataset.check` and
a lake table's contract have them.

Light: no driver."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from toft.core.dsl import to_sql
from toft.core.params import Params
from toft.core.rules import BOUND_KEYS, RuleType, load_rules
from toft_pipeline._common import bad_args, expression_at
from toft_pipeline.ops import Check, Columns, Op, OpKind, register
from toft_pipeline.steps.shared import finds, hint_of, refuse_constant_conditions

_SAMPLE_ROWS = 20  # of the rows that break a rule, as many as dataset.check shows by default


@dataclass(frozen=True, kw_only=True)
class CheckArgs(Params):
    """Test the rows against rules. A rule of level error that rows break stops the run before
    any later step, and one of level warn is a warning. The rows go on as they are."""

    rules: tuple[dict[str, Any], ...] = field(
        metadata={
            "help": 'The rules, as dataset check has them: [{"type": "not_null", "column": "id"}, '
            '{"type": "range", "column": "qty", "min": 0, "level": "warn"}]. No relationship '
            "rule, as a step sees no other table.",
            "bound_keys": BOUND_KEYS,  # a pipeline's text says each rule's kind, never its values
        }
    )

    def __post_init__(self) -> None:
        for n, rule in enumerate(load_rules(list(self.rules)), 1):
            if rule["type"] == RuleType.RELATIONSHIP:
                raise bad_args(
                    f"rule {n} ({rule['type']}) reads another table, and a step sees its input "
                    "alone",
                    'Keep the rows with no match with a `join` step, how="anti", or check the '
                    "table once it is in a lake: toft.dataset.check(table=..., rules=[...]).",
                )


def _checked(args: CheckArgs, inputs: tuple[Columns, ...]) -> Columns:
    """The input's columns, once each rule that names columns names some of them, in whatever
    case, as DuckDB finds them, and no `expect` rule is the same for each row. A `sql` rule is
    DuckDB's to read."""
    (known,) = inputs
    for n, rule in enumerate(args.rules, 1):
        where = f"rule {n} ({rule['type']})"
        if rule["type"] == RuleType.EXPECT:
            refuse_constant_conditions(where, rule["expr"], known, whole=True)
        if known is None:
            continue
        named = rule.get("columns", [rule["column"]] if "column" in rule else [])
        for name in named if isinstance(named, list) else ():
            if not finds(name, known):
                raise bad_args(f"{where} names a column its input has not", hint_of(name, known))
        if rule["type"] == RuleType.EXPECT:
            with expression_at(where):
                to_sql(rule["expr"], known)
    return known


register(
    Op(
        "check",
        OpKind.CHECK,
        CheckArgs,
        columns=_checked,
        check=lambda args: Check(load_rules(list(args.rules)), _SAMPLE_ROWS),
    )
)
