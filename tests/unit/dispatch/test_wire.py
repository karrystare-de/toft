"""toft.dispatch.wire: params and reports as the JSON values that cross to a runtime. It
turns what it knows into JSON (sets, paths, configs) and refuses the rest with the contracts'
own NOT_JSON, so a planned answer and the ticket that carries it refuse alike."""

from __future__ import annotations

import datetime as dt
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any

import pytest

from toft.contracts import Call, ExecutionResult, RuntimeResult, Status
from toft.core.config import Config
from toft.core.errors import HandlerError
from toft.core.params import Params, parse
from toft.core.scoped_paths import OutsidePath
from toft.dispatch.wire import fields_from_json, fields_to_json, to_json


@dataclass(frozen=True, kw_only=True)
class Shelf(Config):
    where: PurePosixPath = PurePosixPath("/lake")
    tags: frozenset[str] = frozenset({"b", "a"})


def test_to_json_turns_sets_paths_tuples_and_configs_into_json_values():
    value = {
        "kinds": {"b", "a"},
        "at": PureWindowsPath("C:/lake"),
        "pair": (1, (2.5, None)),
        "shelf": Shelf(),
        "ok": [True, "x"],
    }
    assert to_json(value, "the report of x.y") == {
        "kinds": ["a", "b"],  # sorted: the same call always has the same key
        "at": "C:\\lake",
        "pair": [1, [2.5, None]],
        "shelf": {"where": "/lake", "tags": ["a", "b"]},
        "ok": [True, "x"],
    }
    assert fields_to_json(Shelf(), "a config") == {"where": "/lake", "tags": ["a", "b"]}


@dataclass(frozen=True, kw_only=True)
class Given(Params):
    vars: Mapping[str, Any] = field(default_factory=dict, metadata={"bound": True})
    other: Mapping[str, Any] = field(default_factory=dict)


VALUES = [
    dt.date(2026, 3, 1),
    dt.time(23, 59, 59, 999999),
    dt.time(1, 2, tzinfo=dt.UTC),
    dt.datetime(2026, 3, 1, 12, 30, 0, 1),
    dt.datetime(2026, 3, 1, 12, 30, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30))),
    Decimal("12345678901234567890.1234567890"),
    Decimal("NaN"),
    Decimal("1E+3"),
    math.inf,
    -math.inf,
    2**80,
    1.5,
    True,
    None,
    "date",
    "",
]


@pytest.mark.parametrize("value", [*VALUES, VALUES], ids=lambda v: type(v).__name__)
def test_a_bound_value_crosses_as_what_it_is(value):
    sent = json.loads(json.dumps(fields_to_json(Given(vars={"a": value})), allow_nan=False))
    if isinstance(value, list):
        sent["vars"]["a"] = tuple(sent["vars"]["a"])  # as a ticket that was read holds it
    back = parse(Given, fields_from_json(Given, sent)).vars["a"]
    assert repr(back) == repr(value)  # NaN is not itself, and True is 1


def test_a_date_in_any_other_field_does_not_cross_and_is_not_named():
    with pytest.raises(HandlerError) as caught:
        fields_to_json(Given(other={"a": dt.date(2026, 3, 1)}), "the call's params")
    assert caught.value.code == "NOT_JSON" and "2026" not in caught.value.message
    assert fields_from_json(Given, {"other": {"a": {"date": "2026-03-01"}}}) == {
        "other": {"a": {"date": "2026-03-01"}}
    }


def test_what_only_looks_like_a_typed_value_stays_as_it_is():
    for odd in ({"date": "soon"}, {"decimal": "x"}, {"date": 1}, {"date": "2026-03-01", "b": 1}):
        assert fields_from_json(Given, {"vars": {"a": odd}}) == {"vars": {"a": odd}}


def deep(levels: int) -> list[object]:
    value: list[object] = []
    for _ in range(levels):
        value = [value]
    return value


@pytest.mark.parametrize(
    "bad",
    [{"a": math.nan}, {"a": -math.inf}, {1: "a"}, {"a": b"x"}, {"a": {"b": deep(5000)}}],
    ids=["nan", "-infinity", "int key", "bytes", "nested too deeply"],
)
def test_to_json_refuses_what_json_cannot_carry_as_a_contract_does(bad):
    outcome = ExecutionResult(run_id="R1", operation="x.y", status=Status.SUCCESS, report=bad)
    with pytest.raises(HandlerError) as planned:
        to_json(bad, "runtime result")
    with pytest.raises(HandlerError) as written:
        RuntimeResult(ticket_id="t", outcome=outcome).to_bytes()
    got, want = planned.value, written.value
    assert (got.code, got.category, got.message, got.hint) == (
        want.code,
        want.category,
        want.message,
        want.hint,
    )
    assert got.code == "NOT_JSON"
    assert got.__cause__ is None and got.__suppress_context__  # no RecursionError behind it


# -- back from JSON, and an outside path as it was given ------------------------------------


@dataclass(frozen=True, kw_only=True)
class Rack(Config):
    rows: int = 1
    tags: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Shelves(Params):
    rack: Rack | None = None
    names: tuple[str, ...] = ()
    source: OutsidePath | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def test_an_outside_path_crosses_as_the_text_it_was_given(tmp_path):
    given = str(tmp_path / "in.csv")
    bound = OutsidePath(given).bound(tmp_path / "home", "acme", "source")
    assert to_json({"source": bound}) == {"source": given}
    assert fields_to_json(Shelves(source=OutsidePath(given)))["source"] == given


def test_fields_from_json_gives_back_the_shapes_the_params_declare(tmp_path):
    """What a ticket or an effect carries (JSON values, read-only once in a contract) comes
    back as the params' own shapes: a nested config, a tuple, an outside path to bind again.
    A key the params lack passes through, for `parse` to refuse."""
    params = Shelves(
        rack=Rack(rows=2, tags=("b", "a")),
        names=("a", "b"),
        source=OutsidePath(str(tmp_path / "in.csv")),
        extra={"k": [1, 2]},
    )
    sent = Call("m", "m.op", fields_to_json(params))  # frozen, as in a ticket
    back = fields_from_json(Shelves, {**sent.params, "nope": 1})
    assert back["rack"] == Rack(rows=2, tags=("b", "a"))
    assert back["names"] == ("a", "b") and back["extra"] == {"k": [1, 2]}
    assert isinstance(back["source"], OutsidePath) and back["source"].given == params.source.given
    assert back["nope"] == 1
    parsed = parse(Shelves, {k: v for k, v in back.items() if k != "nope"})
    assert fields_to_json(parsed) == dict(fields_to_json(params))
