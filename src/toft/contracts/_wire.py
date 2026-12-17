"""How a runtime contract turns into bytes and back: compact JSON of its `to_dict()`, in
ASCII, read through `schema.py`'s rules. Main and a runtime send these over a pipe; tests use
the bytes alone, with no process.

The bytes are ASCII so any text crosses, a lone surrogate too (a Linux file name with bytes
that are not UTF-8): encoding one as UTF-8 would fail with an error that quotes the whole
contract, secrets included. Neither side writes or reads anything JSON cannot carry (a NaN,
infinity, a datetime), and no refusal quotes the contract."""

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
        never its value."""
        data = self.to_dict()
        try:
            found = _unwritable(data)
        except RecursionError:
            found = "nested too deeply"
        else:
            if found is None:
                text = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
                return text.encode("ascii")
            found = f"holds {found}, which JSON cannot carry"
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NOT_JSON",
            f"{self.WHERE}: {found}",
            "Give it only JSON values: text, finite numbers, true, false, null, lists and "
            "objects with text keys.",
        )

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
