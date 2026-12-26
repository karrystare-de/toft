"""The pipeline document: its canonical JSON and sha256, how it is read, what validating it
refuses, and the order its steps come back in."""

from __future__ import annotations

import datetime
import hashlib
import json
import math
import os
import subprocess
import sys
from collections.abc import Mapping
from typing import Any

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import MAX_NESTING
from toft_pipeline.document import MAX_DOCUMENT_BYTES, PipelineDocument, Step, stored_steps
from toft_pipeline.ops import register

from .fakes import FAKES

MARKER = "hunter2-Marker"  # a value typed in the wrong place: no message or hint may hold it


@pytest.fixture(autouse=True)
def fakes() -> None:
    for op in FAKES:
        register(op)


def read(id: str | None = None, **args: Any) -> Step:
    return Step(op="fake_read", id=id, args={"table": "sales.orders", **args})


def keep(expr: str, *inputs: str, id: str | None = None) -> Step:
    return Step(op="fake_keep", id=id, inputs=inputs, args={"expr": expr})


def pick(*columns: str, of: str, id: str | None = None) -> Step:
    return Step(op="fake_pick", id=id, inputs=(of,), args={"columns": columns})


def store(of: str, id: str | None = None, **args: Any) -> Step:
    return Step(op="fake_store", id=id, inputs=(of,), args={"table": "sales.big", **args})


def doc(*steps: Step, **fields: Any) -> PipelineDocument:
    return PipelineDocument(**{"name": "orders_daily", "steps": steps, **fields})


def refusal(call: Any, *args: Any) -> HandlerError:
    """The INVALID_PIPELINE `call` raises, which never holds the marker value."""
    with pytest.raises(HandlerError) as e:
        call(*args)
    error = e.value
    assert (error.code, error.category) == ("INVALID_PIPELINE", ErrorCategory.INVALID_INPUT)
    assert error.hint and MARKER not in error.message + error.hint
    return error


# -- its canonical JSON ---------------------------------------------------------------------

EXAMPLE = doc(
    read(),
    keep("amount >= 1.5 and id in :ids", "s1", id="big"),
    description="Đơn hàng mỗi ngày",
    vars={"since": "2026-03-01", "ids": [3, 1]},
)
EXAMPLE_JSON = (
    '{"description":"Đơn hàng mỗi ngày","name":"orders_daily","schema_version":1,"steps":['
    '{"args":{"table":"sales.orders"},"id":"s1","inputs":[],"op":"fake_read"},'
    '{"args":{"expr":"amount >= 1.5 and id in :ids"},"id":"big","inputs":["s1"],'
    '"op":"fake_keep"}],"vars":{"ids":[3,1],"since":"2026-03-01"}}'
)
# of EXAMPLE_JSON's UTF-8 bytes, from coreutils' sha256sum
EXAMPLE_SHA = "961df8485e18ccac3d29f3f0516512edbb472c469e31a35547f2491b5f2073e7"


def test_its_json_has_sorted_keys_no_spaces_and_its_text_as_it_is():
    assert EXAMPLE.to_json() == EXAMPLE_JSON
    assert EXAMPLE.sha256() == EXAMPLE_SHA


def test_reading_back_what_was_written_gives_an_equal_document_with_the_same_sha256():
    again = PipelineDocument.from_json(EXAMPLE.to_json())
    assert again == EXAMPLE and hash(again) == hash(EXAMPLE)
    assert again.sha256() == EXAMPLE_SHA
    assert PipelineDocument.from_dict(EXAMPLE.to_dict()) == EXAMPLE
    assert EXAMPLE.to_dict() == json.loads(EXAMPLE_JSON)
    again.validate()


def test_the_order_keys_were_given_in_changes_nothing():
    one = doc(read(headers={"b": 1, "a": 2}), vars={"y": 1, "x": 2})
    other = doc(read(headers={"a": 2, "b": 1}), vars={"x": 2, "y": 1})
    assert one == other and one.sha256() == other.sha256()


def test_it_may_name_the_runtime_it_runs_in_and_names_none_otherwise():
    named = doc(read(), runtime="erp-legacy")
    named.validate()
    assert json.loads(named.to_json())["runtime"] == "erp-legacy"
    assert PipelineDocument.from_json(named.to_json()).runtime == "erp-legacy"
    assert "runtime" not in json.loads(EXAMPLE_JSON)


def test_1_and_1_0_and_true_are_three_values_so_three_documents():
    docs = [doc(read(), vars={"n": n}) for n in (1, 1.0, True)]
    assert [d.to_json().split('"vars":')[1] for d in docs] == [
        '{"n":1}}',
        '{"n":1.0}}',
        '{"n":true}}',
    ]
    assert len({d.sha256() for d in docs}) == 3 and len(set(docs)) == 3


@pytest.mark.parametrize(
    "value",
    [0.1, 1e300, 5e-324, 1.7976931348623157e308, -0.0, 1e22, 2**53 + 1, 10**38 - 1, -(10**38) + 1],
)
def test_a_number_comes_back_as_it_was(value):
    again = PipelineDocument.from_json(doc(read(), vars={"n": value}).to_json()).vars["n"]
    assert type(again) is type(value) and again == value
    assert math.copysign(1, again) == math.copysign(1, value)


@pytest.mark.parametrize("text", ["\u00e9", "e\u0301", "\u2028", "\x00", "\U0001f600", 'a"\\/b'])
def test_text_is_kept_as_it_is_never_normalized(text):
    """A composed é and an e with its accent beside it look the same, but a value of the data
    may be either: each is its own text, so its own document."""
    written = doc(read(), vars={"t": text}).to_json()
    assert PipelineDocument.from_json(written).vars["t"] == text
    assert written.encode("utf-8").decode("utf-8") == written


def test_two_ways_to_write_one_letter_are_two_documents():
    composed, apart = (doc(read(), vars={"t": t}) for t in ("\u00e9", "e\u0301"))
    assert composed.sha256() != apart.sha256()


@pytest.mark.parametrize(
    ("value", "why"),
    [
        (math.nan, "not finite"),
        (math.inf, "not finite"),
        (-math.inf, "not finite"),
        (10**38, "38 digits"),
        (-(10**5000), "38 digits"),
        ("\ud800", "surrogate"),
        ({"\udfff": 1}, "surrogate"),
        ({1: "a"}, "a key that is not text"),
        (datetime.date(2026, 3, 1), "a date"),
        ({"a", "b"}, "a set"),
        (b"x", "a bytes"),
    ],
    ids=lambda v: v if isinstance(v, str) and v.isascii() else type(v).__name__,
)
def test_what_json_cannot_give_back_as_it_was_is_refused(value, why):
    for place in (lambda: read(headers={"x": [value]}), lambda: doc(read(), vars={"x": value})):
        assert why in refusal(place).message


def test_a_document_never_changes_after_it_is_made():
    given = {"table": "sales.orders", "headers": {"a": [1]}}
    vars = {"ids": [1]}
    made = doc(Step(op="fake_read", args=given), vars=vars)
    before = made.sha256()
    given["headers"]["a"].append(2)
    vars["ids"].append(2)
    assert made.sha256() == before
    with pytest.raises(TypeError):
        made.steps[0].args["table"] = "x"
    with pytest.raises(AttributeError):
        made.name = "x"


def test_a_document_s_repr_holds_no_arg_or_variable():
    shown = repr(doc(read(table=MARKER), vars={"x": MARKER}))
    assert MARKER not in shown and "fake_read" in shown


def test_the_same_document_and_order_under_every_hash_seed():
    script = (
        "from toft_pipeline.document import PipelineDocument, Step\n"
        "steps = [Step(id=i, op='x', inputs=n, args={i: 1, 'a': 2}) for i, n in "
        "[('d', 'bc'), ('b', 'a'), ('c', 'a'), ('a', ''), ('e', '')] for n in [tuple(n)]]\n"
        "doc = PipelineDocument(name='x', steps=steps, vars={'v': 1, 'u': 2})\n"
        "print(doc.sha256(), [s.id for s in doc.order()])\n"
    )
    said = {
        subprocess.run(
            [sys.executable, "-c", script],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in ("1", "2")
    }
    assert len(said) == 1 and "['a', 'b', 'c', 'd', 'e']" in said.pop()


# -- its step ids ---------------------------------------------------------------------------


def test_a_step_nobody_named_is_called_by_its_place():
    made = doc(read(), keep("a > 1", "s1"), store("s2"))
    assert [s.id for s in made.steps] == ["s1", "s2", "s3"]


def test_the_owner_s_ids_stay_and_a_made_one_is_never_taken_twice():
    made = doc(read("orders"), read(), read("s3"), read(), read("s5"), read())
    assert [s.id for s in made.steps] == ["orders", "s2", "s3", "s4", "s5", "s6"]
    clash = doc(read("s2"), read(), read(), read("s4"))
    assert [s.id for s in clash.steps] == ["s2", "s3", "s5", "s4"]


def test_steps_read_without_an_id_are_named_too():
    data = {"schema_version": 1, "name": "x", "steps": [{"op": "fake_read"}, {"op": "fake_stack"}]}
    assert [s.id for s in PipelineDocument.from_dict(data).steps] == ["s1", "s2"]


# -- reading it -----------------------------------------------------------------------------


def with_field(**fields: Any) -> dict[str, Any]:
    return {**EXAMPLE.to_dict(), **fields}


@pytest.mark.parametrize(("version", "whose"), [(2, "newer"), (0, "older")])
def test_another_schema_version_is_refused_naming_the_one_this_toft_reads(version, whose):
    with pytest.raises(HandlerError) as e:
        PipelineDocument.from_dict(with_field(schema_version=version))
    error = e.value
    assert (error.code, error.category) == (
        "UNSUPPORTED_SCHEMA_VERSION",
        ErrorCategory.UNSUPPORTED,
    )
    assert "this toft reads 1" in error.message and whose in error.hint.lower()


@pytest.mark.parametrize("version", ["1", 1.0, True, None])
def test_a_schema_version_that_is_no_whole_number_is_refused(version):
    assert (
        "schema_version"
        in refusal(PipelineDocument.from_dict, with_field(schema_version=version)).message
    )


def test_a_field_this_toft_does_not_know_is_ignored():
    """As every versioned contract reads: a newer toft may have added it (AGENTS.md)."""
    data = with_field(added_later=[1])
    data["steps"][0]["note"] = "x"
    assert PipelineDocument.from_dict(data) == EXAMPLE


# -- a document given to be saved --------------------------------------------------------------


def given(step: dict[str, Any] | None = None, **fields: Any) -> dict[str, Any]:
    """A document as a caller writes one, before it is read."""
    steps = [{"op": "fake_read", "args": {"table": "a.t"}}, *([step] if step else [])]
    return {"schema_version": 1, "name": "orders", "steps": steps, **fields}


def strict(data: Any) -> PipelineDocument:
    return PipelineDocument.from_dict(data, strict=True)


def test_a_document_given_to_be_saved_may_leave_out_what_has_a_default():
    document = strict(given({"op": "fake_keep", "inputs": ["s1"], "args": {"expr": "a > 1"}}))
    first = Step(op="fake_read", args={"table": "a.t"})
    assert document == doc(first, keep("a > 1", "s1"), name="orders")


@pytest.mark.parametrize(
    ("data", "place", "close"),
    [
        (given({"op": "fake_stack", "inputs": ["s1"], "arg": {"x": MARKER}}), "step 2", "args"),
        (given({"op": "fake_stack", "input": ["s1"]}), "step 2", "inputs"),
        (given(descripton=MARKER), "", "description"),
        (given(var={"since": MARKER}), "", "vars"),
    ],
)
def test_a_field_it_does_not_know_is_refused_when_saved_naming_the_close_one(data, place, close):
    """Ignored, it would be written back without what the caller meant it to hold."""
    error = refusal(strict, data)
    assert f"Did you mean `{close}`?" in error.hint
    assert error.message.startswith(place) and "`" in error.message
    PipelineDocument.from_dict(data)  # reading ignores it, as every contract does


def test_a_field_that_may_be_a_value_is_named_by_its_place():
    error = refusal(strict, given(**{f"{MARKER} = 1": 1}))
    assert "field 4" in error.message  # schema_version, name, steps, then this one
    assert "schema_version, name" in error.hint
    error = refusal(strict, given({"op": "fake_stack", "inputs": ["s1"], 7: 1}))
    assert "step 2: field 3" in error.message


def test_a_newer_schema_version_is_said_before_the_fields_it_brought():
    with pytest.raises(HandlerError) as e:
        strict({**given(labels=["x"]), "schema_version": 2})
    assert e.value.code == "UNSUPPORTED_SCHEMA_VERSION"


@pytest.mark.parametrize("missing", ["schema_version", "name", "steps"])
def test_a_document_without_a_field_it_needs_is_refused(missing):
    data = with_field()
    del data[missing]
    assert f"`{missing}`" in refusal(PipelineDocument.from_dict, data).message


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", 5),
        ("description", 5),
        ("runtime", 5),
        ("vars", [MARKER]),
        ("vars", None),
        ("steps", {"s1": MARKER}),
    ],
)
def test_a_field_of_another_type_is_refused_by_its_name(field, value):
    assert f"`{field}`" in refusal(PipelineDocument.from_dict, with_field(**{field: value})).message


@pytest.mark.parametrize(
    ("step", "why"),
    [
        (MARKER, "object"),
        ({"id": "a"}, "`op`"),
        ({"op": 5}, "`op`"),
        ({"op": "fake_read", "id": 5}, "`id`"),
        ({"op": "fake_read", "inputs": MARKER}, "`inputs`"),
        ({"op": "fake_read", "inputs": [5]}, "`inputs`"),
        ({"op": "fake_read", "args": [MARKER]}, "`args`"),
        ({"op": "fake_read", "args": {"table": math.nan}}, "not finite"),
    ],
)
def test_a_step_of_another_shape_is_refused_by_its_place(step, why):
    data = with_field(steps=[{"op": "fake_read"}, step])
    error = refusal(PipelineDocument.from_dict, data)
    assert why in error.message and "step 2" in error.message and "step 2" in error.hint


def test_a_document_that_is_no_object_is_refused():
    refusal(PipelineDocument.from_dict, [MARKER])
    refusal(PipelineDocument.from_json, f'["{MARKER}"]')


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("", "not JSON"),
        (f'{{"name": "{MARKER}"', "not JSON"),
        (f'{{"{MARKER}": 1, "{MARKER}": 2}}', "twice"),
        ('{"n": NaN}', "not finite"),
        ('{"n": -Infinity}', "not finite"),
        ('{"n": 1e999}', "not finite"),
        ('{"n": 1' + "0" * 5000 + "}", "38 digits"),
        ('{"n": 0.12345678901234567890}', "more digits"),
        ('{"n": 1e-999}', "more digits"),
        ('{"n": 1e-99999999999999999999999}', "more digits"),
        ("[" * 100_000, "deep"),
    ],
    ids=lambda v: v[:20],
)
def test_text_that_would_not_come_back_as_it_was_is_refused(text, why):
    error = refusal(PipelineDocument.from_json, text)
    assert why in error.message
    assert error.__context__ is None  # a JSONDecodeError holds the whole text


@pytest.mark.parametrize(("text", "value"), [("1.10", 1.1), ("1e3", 1000.0), ("-0.0", -0.0)])
def test_a_number_written_another_way_is_the_same_number(text, value):
    written = f'{{"schema_version": 1, "name": "x", "steps": [], "vars": {{"n": {text}}}}}'
    assert PipelineDocument.from_json(written) == doc(name="x", vars={"n": value})


# -- validating it --------------------------------------------------------------------------


def invalid(*steps: Step, **fields: Any) -> HandlerError:
    return refusal(doc(*steps, **fields).validate)


def names_step(error: HandlerError, *steps: str) -> bool:
    return all(f"`{s}`" in error.message and f"`{s}`" in error.hint for s in steps)


def test_a_pipeline_of_every_shape_of_step_is_accepted():
    doc(
        read("orders"),
        read("customers"),
        Step(op="fake_pair", id="both", inputs=("orders", "customers"), args={"on": "id"}),
        Step(op="fake_add", inputs=("both",), args={"columns": {"name": "trim(name)"}}),
        Step(op="fake_stack", inputs=("s4", "orders", "orders")),
        store("s5", mode="merge", keys=["id"], options={"note": None}),
    ).validate()


def test_a_cycle_is_refused_naming_its_steps():
    error = invalid(
        keep("a > 1", "c", id="a"),
        keep("a > 1", "a", id="b"),
        keep("a > 1", "b", id="c"),
        store("c"),
    )
    assert "`a` -> `b` -> `c` -> `a`" in error.message and names_step(error, "a")


def test_a_step_that_takes_its_own_output_is_refused():
    assert names_step(invalid(keep("a > 1", "s1")), "s1")


def test_an_input_that_is_no_step_is_refused_with_the_close_id():
    error = invalid(read("orders"), keep("a > 1", "order", id="big"))
    assert names_step(error, "big") and "`order`" in error.message
    assert "Did you mean `orders`?" in error.hint


def test_an_input_that_is_no_id_is_not_repeated():
    error = invalid(read(), keep("a > 1", MARKER))
    assert names_step(error, "s2") and "input 1" in error.message


def test_a_duplicate_id_is_refused_naming_both_places():
    error = invalid(read("a"), read("b"), read("a"))
    assert names_step(error, "a") and "1 and 3" in error.message


@pytest.mark.parametrize(
    "id", ["", "S1", "1s", "_s", "a-b", "a b", "s1\n", "ｓ1", "a" * 42, MARKER]
)
def test_an_id_that_breaks_the_rule_is_refused_by_its_place(id):
    error = invalid(read(), read(id))
    assert "step 2" in error.message and "step 2" in error.hint
    assert "[a-z][a-z0-9_]{0,40}" in error.hint


@pytest.mark.parametrize("id", ["nul", "con", "com1"])
def test_an_id_windows_keeps_for_a_device_is_refused(id):
    """Each step's rows go to a file called after it, on every system."""
    assert "Windows" in invalid(read(id)).message


def test_the_longest_id_is_accepted():
    doc(read("a" * 41)).validate()


def test_an_unknown_op_is_refused_with_the_close_one():
    error = invalid(read(), Step(op="fake_kep", inputs=("s1",)))
    assert names_step(error, "s2") and "Did you mean `fake_keep`?" in error.hint
    assert "fake_store" in error.hint  # and every op there is


def test_an_op_that_is_no_name_is_not_repeated():
    assert names_step(invalid(Step(op=MARKER)), "s1")


@pytest.mark.parametrize(
    ("step", "takes"),
    [
        (Step(op="fake_read", id="x", inputs=("s1",), args={"table": "t"}), "no input"),
        (Step(op="fake_keep", id="x", args={"expr": "a > 1"}), "1 input,"),
        (Step(op="fake_pair", id="x", inputs=("s1",), args={"on": "id"}), "2 inputs"),
        (Step(op="fake_stack", id="x"), "1 or more inputs"),
    ],
)
def test_a_step_with_another_number_of_inputs_than_its_op_takes_is_refused(step, takes):
    error = invalid(read(), step)
    assert names_step(error, "x") and takes in error.message


@pytest.mark.parametrize(
    ("args", "message", "hint"),
    [
        ({"expr": "a > 1", "epxr": "a"}, "`epxr`", "Did you mean `expr`?"),
        ({}, "`expr`", "`expr`"),
        ({"expr": 5}, "`expr`", "`expr`"),
        ({"expr": "a > 1", MARKER: 1}, "arg 2", "expr"),
    ],
)
def test_args_an_op_does_not_take_are_refused_by_their_names(args, message, hint):
    error = invalid(read(), Step(op="fake_keep", inputs=("s1",), args=args))
    assert names_step(error, "s2") and message in error.message and hint in error.hint


def test_an_arg_s_value_is_never_repeated():
    invalid(read(rows=MARKER))
    invalid(
        read(),
        read("b"),
        Step(op="fake_pair", inputs=("s1", "b"), args={"on": "id", "how": MARKER}),
    )


def test_an_op_s_own_rule_across_its_args_is_the_step_s_refusal():
    error = invalid(read(), store("s1", mode="merge"))
    assert names_step(error, "s2") and "keys=['id']" in error.hint


def test_a_write_step_that_merges_needs_keys_its_input_has():
    def write(**args: Any) -> Step:
        return Step(op="write", inputs=("s2",), args={"table": "sales.big", **args})

    steps = read(), pick("id", "day", of="s1")
    doc(*steps, write(mode="merge", keys=["id", "DAY"])).validate()
    error = invalid(*steps, write(mode="merge"))
    assert names_step(error, "s3") and "`keys`" in error.message
    for mode in ("append", "overwrite"):
        error = invalid(*steps, write(mode=mode, keys=["id"]))
        assert names_step(error, "s3") and "`keys`" in error.message and "merge" in error.hint
    error = invalid(*steps, write(mode="merge", keys=["id", "dya"]))
    assert names_step(error, "s3") and "column 2 of `keys`" in error.message
    assert "Did you mean `day`?" in error.hint and "day, id" in error.hint
    # columns nobody knows yet are the write's to look for, once it runs
    doc(
        read(), Step(op="write", inputs=("s1",), args=write(mode="merge", keys=["x"]).args)
    ).validate()


def test_a_pipeline_with_no_steps_is_refused():
    assert "step" in invalid().hint


def test_a_runtime_s_name_follows_the_runtimes_rule():
    assert "`runtime`" in invalid(read(), runtime=MARKER + "/x").message


# -- its expressions and variables ----------------------------------------------------------


def test_an_expression_that_is_not_the_language_s_is_refused():
    error = invalid(read(), keep("read_csv('x')", "s1"))
    assert names_step(error, "s2") and "`expr`" in error.message
    assert "The functions are" in error.hint


def test_an_expression_is_read_against_the_columns_known_before_it():
    error = invalid(
        read(), pick("id", "amount", of="s1"), keep("id > 1", "s2"), keep("amuont > 1", "s3")
    )
    assert names_step(error, "s4") and "amuont" in error.message and "amount" in error.hint


def test_an_op_may_refuse_a_column_its_input_is_known_not_to_have():
    error = invalid(read(), pick("id", of="s1"), pick("amount", of="s2"))
    assert names_step(error, "s3") and "`amount`" in error.message and "id" in error.hint


def test_columns_known_only_when_it_runs_are_not_guessed():
    doc(read(), keep("anything > 1", "s1")).validate()
    doc(
        pick("a", of="s2", id="p"),
        read(),
        Step(op="fake_pair", inputs=("p", "s2"), args={"on": "a", "expr": "b > 1"}),
    ).validate()


def test_each_expression_of_an_arg_that_holds_several_is_read():
    def add(columns: Mapping[str, str], where: list[str]) -> Step:
        return Step(
            op="fake_add", id="x", inputs=("s2",), args={"columns": columns, "where": where}
        )

    first = (read(), pick("a", of="s1"))
    doc(*first, add({"b": "upper(a)"}, ["a > 1"]), keep("b == 'X'", "x")).validate()
    assert "`columns`" in invalid(*first, add({"b": "upper(a)", "c": "oops(a)"}, [])).message
    assert "`c`" in invalid(*first, add({"b": "upper(a)", "c": "oops(a)"}, [])).message
    assert "entry 2" in invalid(*first, add({"b": "a", MARKER: "oops(a)"}, [])).message
    assert "entry 2" in invalid(*first, add({"b": "a"}, ["a > 1", "oops(a)"])).message


def test_a_variable_is_a_list_or_one_value():
    given = {"since": "2026-03-01", "ids": [1, 2], "later": None}
    doc(read(), keep("d >= :since and id in :ids and x == :later", "s1"), vars=given).validate()
    assert "ids" in invalid(read(), keep("id == :ids", "s1"), vars=given).message
    assert "since" in invalid(read(), keep("d in :since", "s1"), vars=given).message


def test_an_unknown_variable_is_refused_with_the_close_one():
    error = invalid(read(), keep("d >= :sinse", "s1"), vars={"since": "2026-03-01"})
    assert names_step(error, "s2") and "`sinse`" in error.message
    assert "Did you mean `since`?" in error.hint


@pytest.mark.parametrize("vars", [{}, {"since": "2026-03-01"}])
@pytest.mark.parametrize("expr", ["id in :ids", "a > 1 and id == :ids"])
def test_an_unknown_variable_s_hint_says_to_add_it(vars, expr):
    error = invalid(read(), keep(expr, "s1"), vars=vars)
    assert names_step(error, "s2") and "`ids`" in error.message
    assert "Add `ids` to `vars`" in error.hint and "null" in error.hint
    assert "write the value itself" not in error.hint


@pytest.mark.parametrize("name", ["", "1x", "a-b", "_x", "x\n", "é", "x" * 65, MARKER + "!"])
def test_a_variable_s_name_follows_the_language_s_rule(name):
    error = invalid(read(), vars={"ok": 1, name: 1})
    assert "variable 2" in error.message


def test_two_variables_that_differ_only_in_case_are_refused():
    assert "`Since`" in invalid(read(), vars={"since": 1, "Since": 2}).message


@pytest.mark.parametrize("value", [{"a": 1}, [[1]], [{"a": 1}]])
def test_a_variable_holds_no_mapping_and_no_list_of_lists(value):
    assert "`x`" in invalid(read(), vars={"x": value}).message


# -- what it never holds --------------------------------------------------------------------

BANNED = ["allow_classification", "password", "dsn", "connection"]


@pytest.mark.parametrize("name", BANNED)
@pytest.mark.parametrize("spelled", [str.lower, str.upper, str.title])
def test_no_arg_and_no_field_of_an_option_block_has_a_banned_name(name, spelled):
    key = spelled(name)
    for step in (read(id="x", **{key: MARKER}), read(id="x", csv={"delimiter": ";", key: MARKER})):
        error = invalid(step)
        assert names_step(error, "x") and f"`{name}`" in error.message


@pytest.mark.parametrize("name", BANNED)
def test_a_banned_name_is_free_where_the_owner_names_things(name):
    """A column, a header, a bind, a variable or a value: none of them is an arg."""
    doc(
        read(headers={name.title(): None}, binds={name: 1}, csv={"types": {name: "varchar"}}),
        pick(name, "id", of="s1"),
        Step(op="fake_add", inputs=("s2",), args={"columns": {name: "id"}}),
        keep(f"{name} == 'x'", "s3"),
        store("s4", options={"rename": {name: "other"}, "map": [{name: 1}]}),
        vars={name: None, "x": name},
    ).validate()


CREDENTIAL_TEXTS = [
    f"https://user:{MARKER}@host/x",
    f"Server=db;User Id=sa;Password={MARKER}",
    f"host=db1 user=scott password={MARKER}",
    "gh" + "p_" + "a1B2" * 9,
    "s" + "k-" + "Ab1" * 12,
    "AK" + "IA" + "IOSFODNN7" + "EXAMPLE",
    "eyJ" + "hbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxIn0." + "c2lnbmF0dXJlLXNpZ25hdHVyZQ",
    "Authorization: Bearer " + "q7ZtK2mV9xRb4LwP8sNc" * 2,
    "-----BEGIN PRIVATE KEY-----",
]


@pytest.mark.parametrize("text", CREDENTIAL_TEXTS, ids=lambda t: t[:12])
def test_a_credential_typed_as_a_value_is_refused_wherever_it_is(text):
    for step in (
        store("s1", options={"a": [text]}),
        store("s1", options={text: 1}),
        store("s1", table=text),
        keep(f"url == '{text}'", "s1"),
    ):
        error = invalid(read(), step)
        assert names_step(error, "s2") and "credential" in error.message
        assert text not in error.message + error.hint
    assert "`x`" in invalid(read(), vars={"x": text}).message
    assert "`x`" in invalid(read(), vars={"x": [text]}).message
    assert "`description`" in invalid(read(), description=text).message
    assert "`name`" in invalid(read(), name=text).message


@pytest.mark.parametrize(
    "text",
    [
        "select * from a join d b on a.account_key = b.account_key",
        "select * from a where account_key = :k",
        "select * from a where token = :t and pass = 1 /* second pass: dedupe */",
        "raw/orders@2026-03.csv",
        "https://api.example.com/users/@me/orders",
        "Basic Subscription",
        "Basic cleaning of orders",
        "First pass: trims the names",
    ],
)
def test_text_that_only_looks_like_a_credential_is_accepted(text):
    doc(
        read(table=text, binds={"account_key": 1001}),
        store("s1", options={"lookup": {text: "basic", "pass": 1, "token": "text"}}),
        name=text,
        description=text,
        vars={"x": text, "account_key": 1001},
    ).validate()


@pytest.mark.parametrize(
    "expr",
    [
        "token != ''",
        "token == 'abc'",
        "token == :t",
        "pwd == 1",
        "signature == other",
        "account_key == '1001'",
        "secretary == 'Anna'",
        "plan == 'Basic Subscription'",
        "upper(token) in ('A', 'B')",
    ],
)
def test_an_expression_may_compare_a_column_named_after_a_secret(expr):
    doc(read(), keep(expr, "s1"), vars={"t": None}).validate()


@pytest.mark.parametrize(
    "name",
    [
        "password",
        "db_passwd",
        "PWD",
        "client_secret",
        "secret_key",
        "api_token",
        "apiKey",
        "API_KEY",
    ],
)
def test_a_variable_named_after_a_secret_holds_no_text(name):
    for value in (MARKER, ["", MARKER]):
        error = invalid(read(), vars={name: value})
        assert f"`{name}`" in error.message and "null" in error.hint
    for value in (None, "", 5, True, [1, 2]):
        doc(read(), vars={name: value}).validate()


@pytest.mark.parametrize(
    "name", ["account_key", "pass", "signature", "secretary", "tokens", "token_type", "connection"]
)
def test_a_variable_of_any_other_name_holds_text(name):
    doc(read(), vars={name: "Anna"}).validate()


@pytest.mark.parametrize("key", ["Authorization", "Cookie", "X-Api-Key", "x-auth-token"])
def test_a_source_s_mapping_holds_no_secret_header(key):
    for headers in ({"Accept": "text/csv", key: MARKER}, {"more": [{key.lower(): MARKER}]}):
        error = invalid(read(headers=headers))
        assert names_step(error, "s1") and "`headers`" in error.message
    doc(read(headers={key: None}), store("s1", options={key: "text"})).validate()


def test_a_source_s_other_headers_and_binds_are_accepted():
    doc(
        read(
            headers={"Connection": "keep-alive", "Accept": "text/csv", "X-Pass": "2"},
            binds={"account_key": "1001", "token": 5, "pass": "first"},
            csv={"types": {"token": "varchar"}},  # an option block's: a column of the file
        )
    ).validate()


# -- its order ------------------------------------------------------------------------------


def ids(document: PipelineDocument) -> list[str]:
    return [s.id for s in document.order()]


def test_steps_in_a_working_order_stay_in_it():
    made = doc(read("b"), read("a"), keep("x > 1", "a", id="d"), keep("x > 1", "b", id="c"))
    assert ids(made) == ["b", "a", "d", "c"]


def test_a_step_waits_for_its_inputs_and_the_document_s_order_settles_the_rest():
    made = doc(
        store("both", id="out"),
        Step(op="fake_pair", id="both", inputs=("right", "left"), args={"on": "id"}),
        read("left"),
        read("alone"),
        read("right"),
    )
    assert ids(made) == ["left", "alone", "right", "both", "out"]


def test_a_step_that_takes_one_input_twice_comes_after_it():
    made = doc(Step(op="fake_pair", inputs=("a", "a"), args={"on": "id"}), read("a"))
    assert ids(made) == ["a", "s1"]


def test_a_cycle_has_no_order():
    refusal(doc(keep("a > 1", "b", id="a"), keep("a > 1", "a", id="b")).order)


def test_what_shows_the_steps_has_them_as_they_run_and_as_they_are_when_they_can_t():
    mixed = doc(keep("x > 1", "a", id="b"), read("a"))
    assert [s.id for s in mixed.shown_order()] == ["a", "b"]
    assert mixed.graph() == ["a: fake_read", "b: fake_keep <- a"]
    cycle = doc(keep("a > 1", "b", id="a"), keep("a > 1", "a", id="b"))
    assert cycle.graph() == ["a: fake_keep <- b", "b: fake_keep <- a"]


# -- hostile sizes --------------------------------------------------------------------------

MANY = 5_000  # past Python's 1,000 frames, so anything that recursed per step would fail


def test_a_chain_of_many_steps_is_validated_and_ordered_without_recursing():
    chain = [read(), pick("a", of="s1"), *(keep("a > 1", f"s{n - 1}") for n in range(3, MANY))]
    made = doc(*chain)
    made.validate()
    assert ids(made) == [f"s{n}" for n in range(1, MANY)]
    listed_backwards = doc(*reversed(made.steps))
    assert ids(listed_backwards) == ids(made)
    assert PipelineDocument.from_json(made.to_json()) == made


def test_a_long_cycle_is_refused_in_a_short_message():
    error = invalid(*(keep("a > 1", f"s{n % MANY + 1}") for n in range(1, MANY + 1)))
    assert f"{MANY:,} steps" in error.message and len(error.message + error.hint) < 1000


def test_a_refusal_stays_short_whatever_it_names():
    """Run history keeps each message and hint."""
    columns = [f"column_{n}" for n in range(20_000)]
    error = invalid(read(), pick(*columns, of="s1"), keep("x" * 500_000 + " > 1", "s2"))
    assert names_step(error, "s3")
    assert len(error.message) <= 2000 and len(error.hint) <= 2000


def test_a_step_with_many_inputs_is_validated():
    doc(read(), Step(op="fake_stack", inputs=("s1",) * 100_000)).validate()


def nested(levels: int) -> Any:
    value: Any = 1
    for _ in range(levels):
        value = [value]
    return value


def test_args_nest_as_deep_as_a_param_may_with_the_document_around_them():
    """A document is itself a param (`pipeline.save`), so what it takes is what fits there:
    the document, its steps, the step and its args are four levels."""
    document = doc(read(headers=nested_mapping(MAX_NESTING - 3)))
    document.validate()
    assert PipelineDocument.from_json(document.to_json()) == document
    assert "deep" in refusal(lambda: read(headers=nested_mapping(MAX_NESTING - 2))).message
    assert "deep" in refusal(lambda: read(headers={"a": nested(100_000)})).message
    assert "deep" in refusal(lambda: doc(read(), vars={"a": nested(100_000)})).message
    around: list[Any] = []
    around.append(around)
    assert "deep" in refusal(lambda: read(headers={"a": around})).message


def nested_mapping(levels: int) -> dict[str, Any]:
    """A `headers` value that makes its step's args nest `levels` mappings."""
    value: dict[str, Any] = {}
    for _ in range(levels - 2):
        value = {"a": value}
    return value


def test_a_document_over_the_limit_is_refused_before_it_is_read():
    big = "x" * (MAX_DOCUMENT_BYTES + 1)
    assert "4 MiB" in refusal(PipelineDocument.from_json, big).message
    assert "4 MiB" in invalid(read(), vars={"x": big}).message


def test_the_sha256_is_of_the_utf_8_bytes():
    assert EXAMPLE.sha256() == hashlib.sha256(EXAMPLE.to_json().encode("utf-8")).hexdigest()


# -- the steps of what is stored --------------------------------------------------------------


def test_the_steps_of_a_stored_text_are_those_its_document_has():
    given = {
        "schema_version": 1,
        "name": "p",
        "steps": [
            {"op": "lake", "args": {"table": "sales.orders"}},
            {
                "op": "group_by",
                "args": {"keys": ["day"], "agg": {"n": "count(*)"}},
                "inputs": ["s1"],
            },
            {"op": "write", "args": {"table": "sales.a", "mode": "merge", "keys": ["day"]}},
        ],
    }
    document = PipelineDocument.from_dict(given)
    steps = stored_steps(document.to_json())
    assert steps == document.steps
    assert [step.read for step in steps] == [step.read for step in document.steps]
    assert [(step.id, step.inputs) for step in steps] == [("s1", ()), ("s2", ("s1",)), ("s3", ())]


@pytest.mark.parametrize(
    "text",
    [
        "x",
        "[]",
        '{"name":"p","steps":[]}',
        '{"name":"p","schema_version":1}',
        '{"name":"p","schema_version":2,"steps":[]}',
        '{"name":"p","schema_version":true,"steps":[]}',
        '{"name":"p","schema_version":1,"steps":{}}',
        '{"name":"p","schema_version":1,"steps":[3]}',
        '{"name":"p","schema_version":1,"steps":[{"id":"s1","inputs":[],"args":{}}]}',
        '{"name":"p","schema_version":1,"steps":[{"id":"s1","op":3,"inputs":[],"args":{}}]}',
        '{"name":"p","schema_version":1,"steps":[{"id":"s1","op":"lake","inputs":[2],"args":{}}]}',
        '{"name":"p","schema_version":1,"steps":[{"id":"s1","op":"lake","inputs":[],"args":[]}]}',
        '{"name":"p","schema_version":1,"steps":[{"id":7,"op":"lake","inputs":[],"args":{}}]}',
    ],
)
def test_a_stored_text_that_is_no_document_is_refused_as_loading_it_is(text):
    with pytest.raises(HandlerError) as loaded:
        PipelineDocument.from_json(text)
    with pytest.raises(HandlerError) as stored:
        stored_steps(text)
    assert (stored.value.code, stored.value.message) == (loaded.value.code, loaded.value.message)


def test_a_step_that_a_hand_left_an_id_out_of_is_named_by_its_place():
    text = '{"name":"p","schema_version":1,"steps":[{"op":"lake","args":{"table":"sales.a"}}]}'
    assert [step.id for step in stored_steps(text)] == ["s1"]
