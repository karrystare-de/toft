"""toft.dispatch.wire: params and reports as the JSON values that cross to a runtime. It
turns what it knows into JSON (sets, paths, configs) and refuses the rest with the contracts'
own NOT_JSON, so a planned answer and the ticket that carries it refuse alike."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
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
