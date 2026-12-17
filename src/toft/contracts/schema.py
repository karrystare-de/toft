"""How every contract is read: typed fields, its schema version, and a refusal that never
echoes a value it read. Every contract's reader shares these, so they all follow one rule:
ignore a field you do not know, refuse a schema version you do not read."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError

_REGENERATE = "The document is damaged or was not written by toft; regenerate it."
_REQUIRED: Any = object()  # no default: the field must be there


def invalid_contract(where: str, what: str, hint: str = _REGENERATE) -> HandlerError:
    """`INVALID_CONTRACT` for `where` (`result.errors[0]`). `what` names a field, never its
    value: a document can hold anything, a secret too."""
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_CONTRACT", f"{where}: {what}", hint)


def field_of(
    data: Any,
    key: str,
    kind: type | tuple[type, ...],
    where: str,
    default: Any = _REQUIRED,
) -> Any:
    """`data[key]` once it is a `kind` (a bool is never taken for an int), or `default` when
    the key is missing. With no default, a missing key is refused."""
    if not isinstance(data, dict):
        raise invalid_contract(where, "expected an object")
    if key not in data:
        if default is _REQUIRED:
            raise invalid_contract(where, f"missing `{key}`")
        return default
    value = data[key]
    if not _is(value, kind):
        raise invalid_contract(where, f"`{key}` has the wrong type")
    return value


def items_of(values: Iterable[Any], kind: type | tuple[type, ...], key: str, where: str) -> None:
    """Refuse `values` (a list's items, or a dict's values) unless each one is a `kind`."""
    if not all(_is(v, kind) for v in values):
        raise invalid_contract(where, f"`{key}` holds an item of the wrong type")


def check_version(data: Any, expected: int, where: str, *, code: str, hint: str) -> None:
    """Refuse a document whose `schema_version` is not `expected`, with `code` (`UNSUPPORTED`)
    and `hint`, which says how to read it."""
    version = field_of(data, "schema_version", int, where)
    if version != expected:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            code,
            f"{where} schema version {version} is not supported (this toft reads {expected})",
            hint,
        )


def _is(value: Any, kind: type | tuple[type, ...]) -> bool:
    kinds = kind if isinstance(kind, tuple) else (kind,)
    return isinstance(value, kinds) and (bool in kinds or not isinstance(value, bool))
