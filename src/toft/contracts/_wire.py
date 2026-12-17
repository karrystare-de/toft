"""How a runtime contract turns into bytes and back: compact JSON of its `to_dict()`, in
ASCII, read through `schema.py`'s rules. Main and a runtime send these over a pipe; tests use
the bytes alone, with no process.

The bytes are ASCII so any text crosses, a lone surrogate too (a Linux file name with bytes
that are not UTF-8): encoding one as UTF-8 would fail with an error that quotes the whole
contract, secrets included. Neither side writes or reads anything JSON cannot carry (a NaN,
infinity, a datetime), and no refusal quotes the contract. `refuse_not_json` is that one
refusal for writing; the planner's answers use it too (`toft.dispatch.wire.to_json`)."""

from __future__ import annotations

import json
import math
from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, ClassVar, NoReturn, Self

from toft.contracts.schema import invalid_contract, never_stored
from toft.core.errors import ErrorCategory, HandlerError


def json_value(value: Any) -> Any:
    """`value` as JSON holds it: every mapping a dict, every tuple a list, all the way down."""
    if isinstance(value, Mapping):
        return {key: json_value(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [json_value(item) for item in value]
    return value


def not_json(where: str, found: str | None) -> HandlerError:
    """NOT_JSON for `where` (a contract's name, or what a value is): `found` names what JSON
    cannot carry by its type, never its value; None means it is nested too deeply."""
    problem = "nested too deeply" if found is None else f"holds {found}, which JSON cannot carry"
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_JSON",
        f"{where}: {problem}",
        "Give it only JSON values: text, finite numbers, true, false, null, lists and objects "
        "with text keys. Turn dates, decimals and bytes into text first.",
    )


def refuse_not_json(value: Any, where: str) -> None:
    """Refuse `value` with NOT_JSON when JSON cannot carry it as it is: a value of another type
    (a NaN or infinity, a tuple's bytes, a datetime), a key that is not text, or nesting too
    deep. The refusal names a type, never a value."""
    try:
        found = _unwritable(value)
    except RecursionError:
        raise not_json(where, None) from None
    if found is not None:
        raise not_json(where, found) from None


def canonical(value: Any) -> str:
    """`value` as JSON with sorted keys: the same data gives the same text in any order."""
    return json.dumps(json_value(value), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class WireContract(ABC):
    """A runtime contract: a message main and a runtime exchange for one job, never stored.
    `to_bytes()` and `from_bytes()` work over its `to_dict()` and `from_dict()`, which it must
    define. `WHERE` names it in a refusal (`ticket`, `batch request`); defining one marks that
    name never stored, so its refusals say to rebuild the runtime."""

    WHERE: ClassVar[str]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if not isinstance(cls.__dict__.get("WHERE"), str):
            raise TypeError(f"{cls.__name__} needs WHERE, the name its refusals give it")
        never_stored(cls.WHERE)

    @abstractmethod
    def to_dict(self) -> dict[str, Any]:
        """The contract as JSON values."""

    @classmethod
    @abstractmethod
    def from_dict(cls, data: Any, where: str) -> Self:
        """Read the contract from JSON values; `where` names it in a refusal."""

    def to_bytes(self) -> bytes:
        """The contract as ASCII JSON. A value JSON cannot carry is `NOT_JSON`, naming its type,
        never its value (`refuse_not_json`)."""
        data = self.to_dict()
        refuse_not_json(data, self.WHERE)
        text = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        return text.encode("ascii")

    @classmethod
    def from_bytes(cls, raw: bytes) -> Self:
        """Read the contract from `raw`. Bytes that are not UTF-8 JSON (a NaN or infinity is
        not), not a JSON object, or nested too deeply are `INVALID_CONTRACT`; the refusal never
        quotes them."""
        problem = "not UTF-8 JSON"
        try:
            data = json.loads(raw.decode("utf-8"), parse_constant=_refuse, parse_float=_finite)
        except ValueError:  # a UnicodeDecodeError too
            pass  # refused below, outside the handler: the error quotes the bytes
        except RecursionError:
            problem = "nested too deeply"
        else:
            try:
                return cls.from_dict(data, cls.WHERE)
            except RecursionError:
                problem = "nested too deeply"
        raise invalid_contract(cls.WHERE, problem)


def _refuse(constant: str) -> NoReturn:
    """`NaN`, `Infinity` and `-Infinity`, which Python reads but JSON does not have."""
    raise ValueError("not JSON")


def _finite(text: str) -> float:
    """A float, refusing one too big to be anything but infinity (`1e999`)."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("not finite")
    return value


def _unwritable(value: Any) -> str | None:
    """What in `value` JSON cannot carry, by its type (never the value), or None."""
    if value is None or isinstance(value, str | bool | int):
        return None
    if isinstance(value, float):
        return None if math.isfinite(value) else "a number that is not finite"
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                return f"a key that is not text ({type(key).__name__})"
            if (found := _unwritable(item)) is not None:
                return found
        return None
    if isinstance(value, list | tuple):
        return next((found for found in map(_unwritable, value) if found is not None), None)
    return f"a {type(value).__name__}"
