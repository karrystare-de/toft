"""OPS, the table of the ops a pipeline's steps may name, and what each op declares."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import pytest

from toft.core.config import Config
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft_pipeline.ops import OPS, Op, OpKind, register

from .fakes import kept_ops


@dataclass(frozen=True, kw_only=True)
class KeepArgs(Params):
    """Keep the rows `expr` is true for."""

    expr: str


KEEP = Op("fake_keep", OpKind.SQL, KeepArgs, expressions=("expr",))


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


def test_an_op_a_test_registers_is_gone_when_the_test_ends(request):
    before = dict(OPS)
    with kept_ops():
        register(KEEP)
    assert before == OPS
    assert "ops_put_back" in request.fixturenames  # which runs every test inside kept_ops


def test_the_kinds_are_the_six_a_step_may_be():
    assert [str(k) for k in OpKind] == ["source", "sql", "python", "check", "write", "slice"]


@pytest.mark.parametrize("kind", ["sql", "source", "nonsense", None, 1])
def test_a_kind_is_an_op_kind_never_its_text(kind):
    """`source` as text would pass for no source step where a kind is told by `is`."""
    error = refused(replace(KEEP, kind=kind))
    assert error.code == "INVALID_OP" and "`fake_keep`" in error.message
    assert "OpKind" in error.hint and "fake_keep" not in OPS


def test_an_expression_arg_is_one_the_op_has():
    """A name spelt wrong would leave its expressions unread until the pipeline runs."""
    error = refused(replace(KEEP, expressions=("exrp",)))
    assert error.code == "INVALID_OP" and "`exrp`" in error.message
    assert "Did you mean `expr`?" in error.hint
    assert refused(replace(KEEP, expressions="expr")).code == "INVALID_OP"
    calls = refused(replace(KEEP, calls=("exrp",)))
    assert calls.code == "INVALID_OP" and "which its `calls` names" in calls.message


def test_the_arg_that_holds_sql_is_one_the_op_has():
    register(replace(KEEP, sql="expr"))
    assert OPS["fake_keep"].sql == "expr"
    error = refused(replace(KEEP, name="fake_other", sql="exrp"))
    assert error.code == "INVALID_OP" and "`exrp`" in error.message
    assert "Did you mean `expr`?" in error.hint
    error = refused(replace(KEEP, name="fake_other", runtime_arg="exrp"))
    assert error.code == "INVALID_OP" and "which its `runtime_arg` names" in error.message


def never(*_given):
    raise AssertionError("a refused op's function was called")


@pytest.mark.parametrize(
    ("kind", "way"),
    [(kind, "select") for kind in OpKind if kind not in (OpKind.SQL, OpKind.SLICE)]
    + [(kind, "batches") for kind in OpKind if kind is not OpKind.PYTHON]
    + [(kind, "check") for kind in OpKind if kind is not OpKind.CHECK]
    + [(kind, "call") for kind in OpKind if kind not in (OpKind.SOURCE, OpKind.WRITE)]
    + [(kind, "makes") for kind in OpKind if kind is not OpKind.SLICE],
)
def test_an_op_says_how_its_own_kind_runs(kind, way):
    """The runner looks at the kind's own function, so another's would never be called."""
    error = refused(replace(KEEP, kind=kind, expressions=(), **{way: never}))
    assert error.code == "INVALID_OP" and f"`{way}`" in error.message
    ways = ("select", "batches", "check", "call", "makes")
    assert all(f"`{name}`" in error.hint for name in ways)


def test_a_slice_says_what_it_keeps_under_which_name():
    """Its rows are not in the chain, so nothing would read them."""
    error = refused(replace(KEEP, kind=OpKind.SLICE, expressions=()))
    assert error.code == "INVALID_OP" and "`makes`" in error.hint


@pytest.mark.parametrize("kind", [OpKind.SQL, OpKind.SOURCE])
def test_only_a_slice_reads_a_lake_table_in_place_of_an_input(kind):
    error = refused(replace(KEEP, kind=kind, select=None, expressions=(), lake="columns"))
    assert error.code == "INVALID_OP" and "`lake`" in error.message


@pytest.mark.parametrize("name", ["", "Keep", "keep it", "2keep", "keep\n", "k" * 42])
def test_an_op_name_follows_the_name_rule(name):
    error = refused(replace(KEEP, name=name))
    assert error.code == "INVALID_OP" and "[a-z][a-z0-9_]{0,40}" in error.hint
    assert name not in OPS


@pytest.mark.parametrize("name", ["save", "document", "id", "load", "lambda"])
def test_an_op_name_is_none_a_pipeline_or_python_has(name):
    """An op is a method of a pipeline and of `toft.pipeline`, where these are something else."""
    error = refused(replace(KEEP, name=name))
    assert error.code == "INVALID_OP" and "save" in error.hint and name not in OPS


@dataclass(frozen=True, kw_only=True)
class NamedArgs(Params):
    """An arg that takes the step's own name."""

    id: str


def test_no_arg_is_called_as_the_step_s_id():
    error = refused(Op("fake_named", OpKind.SQL, NamedArgs))
    assert error.code == "INVALID_OP" and "`id`" in error.message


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


@dataclass(frozen=True, kw_only=True)
class LoginOptions(Config):
    Connection: str = ""


@dataclass(frozen=True, kw_only=True)
class BlockArgs(Params):
    login: LoginOptions | dict[str, Any] = field(default_factory=LoginOptions)


@pytest.mark.parametrize(
    ("args", "named"),
    [
        (LoginArgs, "password"),
        (LooseArgs, "allow_classification"),
        (BlockArgs, "Connection"),
    ],
)
def test_an_op_that_declares_an_arg_no_document_may_hold_is_refused(args, named):
    error = refused(Op("fake_login", OpKind.WRITE, args))
    assert error.code == "INVALID_OP" and f"`{named}`" in error.message
    assert "fake_login" not in OPS


class Plain:
    expr: str


def test_an_op_s_args_are_a_params_class():
    assert refused(Op("fake_plain", OpKind.SQL, Plain)).code == "INVALID_OP"
