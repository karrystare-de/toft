"""What every runtime contract's bytes are: ASCII JSON that carries any text, refusing what JSON
cannot carry when written and anything that is not JSON when read, never quoting either."""

from __future__ import annotations

import dataclasses
import hashlib
import math
import sys
from datetime import UTC, datetime
from typing import Any, ClassVar

import pytest

from toft.contracts import (
    Answer,
    BatchMessage,
    BatchRequest,
    Call,
    DeferredGrant,
    Effect,
    ErrorCategory,
    ExecutionResult,
    RuntimeResult,
    Status,
    Ticket,
    canonical,
)
from toft.contracts._wire import WireContract
from toft.contracts.schema import field_of

SECRET = "SECRET-MARKER"
RUN_ID = "01JFZ8Q4V6W7X8Y9Z0ABCDEFGH"
WIRE_CONTRACTS = [Ticket, Call, Answer, DeferredGrant, RuntimeResult, Effect]
WIRE_CONTRACTS += [BatchRequest, BatchMessage]


def a_ticket(**params: object) -> Ticket:
    return Ticket(
        ticket_id="01JFZ8Q4V6W7X8Y9Z0TICKET00",
        toft_version="0.1.0",
        tenant="acme",
        run_id=RUN_ID,
        operation="echo.say",
        params={"token": SECRET, **params},
        answers=(Answer(Call("echo", "vault.secret", {}), {"password": SECRET}),),
        temp="tenants/acme/temp/x",
        planned_at=datetime(2020, 1, 1, tzinfo=UTC),
    )


def test_any_text_crosses_as_ascii_and_comes_back_unchanged():
    # a lone surrogate is what a Linux file name with undecodable bytes reads as
    names = {"accented": "café", "cjk": "表", "emoji": "\U0001f600", "lone": "caf\udce9.csv"}
    ticket = a_ticket(**names)

    raw = ticket.to_bytes()

    assert raw.isascii()
    assert Ticket.from_bytes(raw) == ticket


@pytest.mark.parametrize(
    "bad",
    [math.nan, math.inf, -math.inf, datetime(2020, 1, 1), b"bytes", {"a", "b"}, {1: "x"}],
    ids=["nan", "infinity", "-infinity", "datetime", "bytes", "set", "int key"],
)
def test_a_value_json_cannot_carry_is_refused_when_written(bad, refusal):
    ticket = a_ticket(bad=bad)

    error = refusal(ticket.to_bytes)

    assert (error.code, error.category) == ("NOT_JSON", ErrorCategory.INVALID_INPUT)
    assert error.message.startswith("ticket: holds ")
    assert error.message.endswith(", which JSON cannot carry")
    assert error.hint


@pytest.mark.parametrize(
    ("bad", "said"),
    [
        (math.nan, "a number that is not finite"),
        (datetime(2020, 1, 1), "a datetime"),
        ({1: "x"}, "a key that is not text (int)"),
    ],
)
def test_the_refusal_names_what_json_cannot_carry_by_its_type(bad, said, refusal):
    error = refusal(a_ticket(bad=[{"deep": bad}]).to_bytes)

    assert error.message == f"ticket: holds {said}, which JSON cannot carry"


def test_an_outcome_report_json_cannot_carry_is_refused_too(refusal):
    outcome = ExecutionResult(
        run_id=RUN_ID, operation="echo.say", status=Status.SUCCESS, report={"at": math.inf}
    )
    result = RuntimeResult(ticket_id="t", outcome=outcome)

    error = refusal(result.to_bytes)

    assert (error.code, error.message) == (
        "NOT_JSON",
        "runtime result: holds a number that is not finite, which JSON cannot carry",
    )


@pytest.mark.parametrize("cls", WIRE_CONTRACTS)
@pytest.mark.parametrize(
    "raw",
    [
        b'{"rows": NaN}',
        b'{"rows": Infinity}',
        b'{"rows": -Infinity}',
        b'{"rows": 1e999}',  # too big for a float: reads as infinity
        b'{"rows": 1, "x": "' + SECRET.encode() + b'", "y": NaN}',
    ],
    ids=["nan", "infinity", "-infinity", "overflow", "nan after a secret"],
)
def test_a_number_that_is_not_finite_is_not_json_when_read(cls, raw, refusal):
    error = refusal(lambda: cls.from_bytes(raw))

    assert (error.code, error.message) == ("INVALID_CONTRACT", f"{cls.WHERE}: not UTF-8 JSON")


@pytest.mark.parametrize("cls", WIRE_CONTRACTS)
def test_bytes_nested_too_deeply_are_an_invalid_contract(cls, refusal):
    raw = b"[" * 100_000 + b'"' + SECRET.encode() + b'"' + b"]" * 100_000

    error = refusal(lambda: cls.from_bytes(raw))

    assert (error.code, error.message) == ("INVALID_CONTRACT", f"{cls.WHERE}: nested too deeply")


def test_params_nested_too_deeply_are_an_invalid_contract(refusal):
    deep = b"[" * 100_000 + b"]" * 100_000
    raw = b'{"module": "m", "operation": "m.o", "params": {"x": ' + deep + b"}}"

    error = refusal(lambda: Call.from_bytes(raw))

    assert (error.code, error.message) == ("INVALID_CONTRACT", "call: nested too deeply")


def test_writing_a_contract_nested_too_deeply_is_refused(refusal):
    deep: list[object] = []
    for _ in range(100_000):
        deep = [deep]
    outcome = ExecutionResult(
        run_id=RUN_ID, operation="echo.say", status=Status.SUCCESS, report={"deep": deep}
    )

    error = refusal(RuntimeResult(ticket_id="t", outcome=outcome).to_bytes)

    assert (error.code, error.message) == ("NOT_JSON", "runtime result: nested too deeply")


OK = ExecutionResult(run_id=RUN_ID, operation="echo.say", status=Status.SUCCESS)


def nested(levels: int) -> list[object]:
    deep: list[object] = []
    for _ in range(levels):
        deep = [deep]
    return deep


@pytest.mark.parametrize(
    ("make", "where"),
    [
        (lambda deep: Call("m", "m.o", {"deep": deep}), "call"),
        (lambda deep: Answer(Call("m", "m.o", {}), {"deep": deep}), "answer"),
        (lambda deep: a_ticket(deep=deep), "ticket"),
        (lambda deep: RuntimeResult(ticket_id="t", outcome=OK, child_runs=({"d": deep},)), None),
    ],
    ids=["call params", "answer report", "ticket params", "child runs"],
)
def test_making_a_contract_nested_too_deeply_is_refused_as_writing_it_is(make, where, refusal):
    error = refusal(lambda: make(nested(100_000)))

    where = where or RuntimeResult.WHERE
    assert (error.code, error.message) == ("NOT_JSON", f"{where}: nested too deeply")
    assert error.__cause__ is None and error.__suppress_context__


def test_bytes_json_reads_but_too_deep_to_keep_are_an_invalid_contract(refusal):
    """JSON's reader nests as deep as C allows; keeping the value nests Python frames, which
    stop sooner. A read refused there is still an invalid contract, not a write's NOT_JSON."""
    raw = b'{"module": "m", "operation": "m.o", "params": {"x": ' + b"[" * 400
    raw += b"]" * 400 + b"}}"
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(300)  # Python frames only: JSON's reader still reads 400 deep
    try:
        error = refusal(lambda: Call.from_bytes(raw))
    finally:
        sys.setrecursionlimit(limit)

    assert (error.code, error.message) == ("INVALID_CONTRACT", "call: nested too deeply")


def every_runtime_contract() -> set[type[WireContract]]:
    found: set[type[WireContract]] = set()
    todo = [WireContract]
    while todo:
        for sub in todo.pop().__subclasses__():
            found.add(sub)
            todo.append(sub)
    return found


def test_every_runtime_contract_says_to_rebuild_the_runtime_when_it_is_damaged(refusal):
    """None is ever stored, so no backup holds a good copy: the runtime must match main."""
    kinds = every_runtime_contract()
    assert set(WIRE_CONTRACTS) <= kinds  # every exported one, and any defined later

    for cls in kinds:
        error = refusal(lambda cls=cls: cls.from_bytes(b"[1]"))
        assert error.message == f"{cls.WHERE}: expected an object"
        assert error.hint == (
            f"This {cls.WHERE} is not as toft wrote it: main and the runtime may run different "
            "tofts, so rebuild the runtime with `toft runtimes reset`, naming the runtime the "
            "call ran in (toft runtimes list), then run the call again."
        )


def test_a_new_runtime_contract_is_never_stored_without_saying_so(refusal):
    @dataclasses.dataclass(frozen=True)
    class Lease(WireContract):
        WHERE: ClassVar[str] = "lease"

        holder: str

        def to_dict(self) -> dict[str, Any]:
            return {"holder": self.holder}

        @classmethod
        def from_dict(cls, data: Any, where: str = WHERE) -> Lease:
            return cls(field_of(data, "holder", str, where))

    assert Lease.from_bytes(Lease("main").to_bytes()) == Lease("main")
    hint = refusal(lambda: Lease.from_bytes(b'{"holder": 1}')).hint
    assert hint is not None and "`toft runtimes reset`, naming the runtime" in hint


def test_a_runtime_contract_must_name_itself_and_read_and_write_itself():
    with pytest.raises(TypeError, match="WHERE"):

        class Nameless(WireContract):  # no WHERE: its refusals could not say what it is
            pass

    class Unwritable(WireContract):
        WHERE: ClassVar[str] = "unwritable"

        @classmethod
        def from_dict(cls, data: Any, where: str = WHERE) -> Unwritable:
            return cls()

    with pytest.raises(TypeError, match="to_dict"):
        Unwritable()


def test_canonical_json_never_changes():
    """Stored hashes are of it (a saved pipeline's revision is one), so this text and its
    sha256, taken from coreutils' sha256sum, stay as they are in every version."""
    value = {
        "list": [{"y": 2, "x": 1}],
        "a": {"é": 'Đơn "hàng"\n\\/', "z": "", "b": (1, 1.0, True, None, -0.0, 1e22, 0.1)},
        "A": [],
    }
    text = canonical(value)
    assert text == (
        '{"A":[],"a":{"b":[1,1.0,true,null,-0.0,1e+22,0.1],"z":"","é":"Đơn \\"hàng\\"\\n\\\\/"},'
        '"list":[{"x":1,"y":2}]}'
    )
    assert (
        hashlib.sha256(text.encode("utf-8")).hexdigest()
        == "ee4a7e08a732acb8340a988f9483b4700ca9f95bae2897f53aaad4af1a3f44d2"
    )
