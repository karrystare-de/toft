"""OPS, the table of the ops a pipeline's steps may name, and what each op declares."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft_pipeline.ops import OPS, Op, OpKind, register


@dataclass(frozen=True, kw_only=True)
class KeepArgs(Params):
    """Keep the rows `expr` is true for."""

    expr: str = field(metadata={"expression": True})


KEEP = Op("fake_keep", OpKind.SQL, KeepArgs)


def refused(op: Op) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        register(op)
    assert e.value.category is ErrorCategory.INTERNAL and e.value.hint
    return e.value


def test_an_op_adds_itself_to_the_table_by_registering():
    assert "fake_keep" not in OPS
    assert register(KEEP) is KEEP
    assert OPS["fake_keep"] is KEEP
    assert (KEEP.name, KEEP.kind, KEEP.args) == ("fake_keep", "sql", KeepArgs)
    assert (KEEP.min_inputs, KEEP.max_inputs) == (1, 1)  # one input unless it says otherwise


def test_a_name_registered_twice_is_refused_and_the_first_op_stays():
    register(KEEP)
    again = refused(replace(KEEP, kind=OpKind.PYTHON))
    assert again.code == "OP_EXISTS" and "fake_keep" in again.message
    assert OPS["fake_keep"] is KEEP


@pytest.mark.parametrize("test", ["one", "the next"])
def test_an_op_a_test_registers_is_gone_in_the_next_test(test):
    register(KEEP)  # OP_EXISTS in the second, had the first left it there


def test_the_kinds_are_the_six_a_step_may_be():
    assert [str(k) for k in OpKind] == ["source", "sql", "python", "check", "write", "slice"]


@pytest.mark.parametrize("name", ["", "Keep", "keep it", "2keep", "keep\n", "k" * 42])
def test_an_op_name_follows_the_name_rule(name):
    error = refused(replace(KEEP, name=name))
    assert error.code == "INVALID_OP" and "[a-z][a-z0-9_]{0,40}" in error.hint
    assert name not in OPS


@pytest.mark.parametrize(("least", "most"), [(-1, 1), (2, 1)])
def test_an_op_takes_a_number_of_inputs_there_can_be(least, most):
    assert refused(replace(KEEP, min_inputs=least, max_inputs=most)).code == "INVALID_OP"


@dataclass(frozen=True, kw_only=True)
class LoginArgs(Params):
    table: str
    password: str


@dataclass(frozen=True, kw_only=True)
class LooseArgs(Params):
    table: str
    allow_classification: Mapping[str, Any] = field(default_factory=dict)


@pytest.mark.parametrize(
    ("args", "named"), [(LoginArgs, "password"), (LooseArgs, "allow_classification")]
)
def test_an_op_that_declares_an_arg_no_document_may_hold_is_refused(args, named):
    error = refused(Op("fake_login", OpKind.WRITE, args))
    assert error.code == "INVALID_OP" and f"`{named}`" in error.message
    assert "fake_login" not in OPS


class Plain:
    expr: str


def test_an_op_s_args_are_a_params_class():
    assert refused(Op("fake_plain", OpKind.SQL, Plain)).code == "INVALID_OP"
