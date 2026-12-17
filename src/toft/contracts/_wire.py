"""How a runtime contract turns into bytes and back: compact UTF-8 JSON of its `to_dict()`,
read through `schema.py`'s rules. Main and a runtime send these over a pipe; tests use the
bytes alone, with no process."""

from __future__ import annotations

import json
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, ClassVar, Self

from toft.contracts.schema import field_of, invalid_contract


def listed(data: Any, key: str, where: str) -> list[tuple[str, Any]]:
    """The items of list `key` (none when it is missing), each with where it is, such as
    `ticket.answers[0]`, for reading it as a contract of its own."""
    items = field_of(data, key, list, where, [])
    return [(f"{where}.{key}[{i}]", item) for i, item in enumerate(items)]


def read_only(data: Mapping[str, Any]) -> Mapping[str, Any]:
    """A read-only copy of `data`: changing the caller's dict later changes nothing here."""
    return MappingProxyType(dict(data))


def plain(value: Any) -> Any:
    """`value` with every mapping a dict and every tuple a list, as JSON holds them."""
    if isinstance(value, Mapping):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [plain(v) for v in value]
    return value


def canonical(value: Any) -> str:
    """`value` as JSON with sorted keys: the same data gives the same text in any order."""
    return json.dumps(plain(value), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class WireContract:
    """A runtime contract: `to_bytes()` and `from_bytes()` over its `to_dict()` and
    `from_dict()`. `WHERE` names it in a refusal (`ticket`, `batch request`)."""

    WHERE: ClassVar[str]

    def to_dict(self) -> dict[str, Any]:
        raise NotImplementedError

    @classmethod
    def from_dict(cls, data: Any) -> Self:
        raise NotImplementedError

    def to_bytes(self) -> bytes:
        text = json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))
        return text.encode("utf-8")

    @classmethod
    def from_bytes(cls, raw: bytes) -> Self:
        """Read the contract from `raw`. Bytes that are not UTF-8 JSON, or not a JSON object,
        are `INVALID_CONTRACT`; the refusal never quotes them."""
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:  # a UnicodeDecodeError too
            data = _NOT_JSON  # refused below, outside the handler: the error quotes the bytes
        if data is _NOT_JSON:
            raise invalid_contract(cls.WHERE, "not UTF-8 JSON")
        return cls.from_dict(data)


_NOT_JSON: Any = object()
