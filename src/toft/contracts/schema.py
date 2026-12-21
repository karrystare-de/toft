"""How every contract is read and kept: typed fields, known values, its schema version, a
refusal that never echoes a value it read, and values frozen so they never change. Every
contract uses these, so they all follow one rule: ignore a field you do not know, refuse a
schema version you do not read."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Literal, overload

from toft.core.config import matches_type
from toft.core.errors import ErrorCategory, HandlerError

_REQUIRED: Any = object()  # no default: the field must be there

# The contracts toft never stores, by name: the messages main and a runtime exchange for one
# job. Each runtime contract adds itself when it is defined (`WireContract`).
_NEVER_STORED: set[str] = set()
# the runtime's name is not known where a contract is read: the reset asks for it
_REBUILD = (
    "rebuild the runtime with `toft runtimes reset`, naming the runtime the call ran in "
    "(toft runtimes list), then run the call again."
)


def never_stored(contract: str) -> None:
    """Say toft never stores `contract`. No backup holds a good copy of one, and one that is
    damaged or of another version means main and the runtime run different tofts, so its
    refusals, and those of anything read inside it, say to rebuild the runtime."""
    _NEVER_STORED.add(contract)


def _contract(where: str) -> str:
    """The contract `where` is in: `result` for `result.errors[0]`."""
    return where.split(".", 1)[0].split("[", 1)[0]


def invalid_contract(where: str, what: str, hint: str | None = None) -> HandlerError:
    """`INVALID_CONTRACT` for `where` (`result.errors[0]`). `what` names a field, never its
    value: a contract can hold anything, a secret too."""
    if not hint:
        contract = _contract(where)
        if contract in _NEVER_STORED:
            fix = f"main and the runtime may run different tofts, so {_REBUILD}"
        else:
            fix = "run the call again for a new one, or restore the catalog it came from "
            fix += "(toft backup restore NAME)."
        hint = f"This {contract} is not as toft wrote it: {fix}"
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_CONTRACT", f"{where}: {what}", hint)


_NOT_JSON_HINT = (
    "Give it only JSON values: text, finite numbers, true, false, null, lists and objects "
    "with text keys. Turn dates, decimals and bytes into text first."
)


class NestedTooDeeply(HandlerError):
    """NOT_JSON for a value nested too deeply to keep or write. A contract made with one
    raises it (`frozen`), so reading one can tell it apart and refuse the bytes instead."""

    def __init__(self, where: str) -> None:
        super().__init__(
            ErrorCategory.INVALID_INPUT, "NOT_JSON", f"{where}: nested too deeply", _NOT_JSON_HINT
        )


def not_json(where: str, found: str | None) -> HandlerError:
    """NOT_JSON for `where` (a contract's name, or what a value is): `found` names what JSON
    cannot carry by its type, never its value; None means it is nested too deeply."""
    if found is None:
        return NestedTooDeeply(where)
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_JSON",
        f"{where}: holds {found}, which JSON cannot carry",
        _NOT_JSON_HINT,
    )


def frozen(value: Any, where: str) -> Any:
    """`value` copied so that nothing can change it: every mapping read-only, every list or
    tuple a tuple, all the way down. A contract keeps its JSON values this way, so a caller
    changing its own dicts and lists later changes nothing in the contract, and a value
    given as a tuple equals the same value read back from JSON. A value nested too deeply to
    copy is NOT_JSON (`NestedTooDeeply`, `where` naming the contract), as writing it is."""
    try:
        return _frozen(value)
    except RecursionError:
        raise NestedTooDeeply(where) from None


def _frozen(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _frozen(item) for key, item in value.items()})
    if isinstance(value, list | tuple):
        return tuple([_frozen(item) for item in value])  # a list, not a generator: no frame each
    return value


def field_of(data: Any, key: str, kind: Any, where: str, default: Any = _REQUIRED) -> Any:
    """`data[key]` once it matches `kind`, a type or an annotation such as `str | None` or
    `dict[str, int | float]` (a bool is never taken for an int), or `default` when the key is
    missing. With no default, a missing key is refused."""
    if not isinstance(data, dict):
        raise invalid_contract(where, "expected an object")
    if key not in data:
        if default is _REQUIRED:
            raise invalid_contract(where, f"missing `{key}`")
        return default
    value = data[key]
    if not matches_type(value, kind):
        raise invalid_contract(where, f"`{key}` has the wrong type")
    return value


def located_items(data: Any, key: str, where: str) -> list[tuple[str, Any]]:
    """The items of list `key` (none when it is missing), each after where it is, such as
    `("ticket.answers[0]", {...})`, to read each as a contract of its own."""
    items = field_of(data, key, list, where, [])
    return [(f"{where}.{key}[{i}]", item) for i, item in enumerate(items)]


@overload
def enum_of[E: StrEnum](data: Any, key: str, enum: type[E], where: str) -> E: ...
@overload
def enum_of[E: StrEnum](
    data: Any, key: str, enum: type[E], where: str, *, optional: Literal[True]
) -> E | None: ...
def enum_of[E: StrEnum](
    data: Any, key: str, enum: type[E], where: str, *, optional: bool = False
) -> E | None:
    """`data[key]` as a member of `enum`. An `optional` field may be missing or null (None).
    A value the enum does not know is refused: a newer toft may know more values."""
    if optional:
        raw = field_of(data, key, str | None, where, None)
    else:
        raw = field_of(data, key, str, where)
    if raw is None:
        return None
    try:
        return enum(raw)
    except ValueError:
        pass  # refused below, outside the handler: the ValueError quotes the value
    contract = _contract(where)
    if contract in _NEVER_STORED:
        advice = None  # upgrading toft would not help: main and the runtime must match
    else:
        advice = f"A newer toft may have written this {contract}: upgrade toft, then read it again."
    raise invalid_contract(where, f"`{key}` holds a value this toft does not know", advice)


def refuse_other_version(
    data: Any, expected: int, where: str, *, code: str = "UNSUPPORTED_SCHEMA_VERSION"
) -> None:
    """Refuse a contract whose `schema_version` is not `expected` with `code`, whose hint names
    the version this toft reads. A runtime contract passes its own code (`TICKET_VERSION`),
    and its hint says to rebuild the runtime: main and the runtime run different tofts."""
    version = field_of(data, "schema_version", int, where)
    if version == expected:
        return
    if _contract(where) in _NEVER_STORED:
        advice = f"Main and the runtime run different tofts: {_REBUILD}"
    elif version > expected:
        advice = f"A newer toft wrote this {where}: upgrade toft to read it."
    else:
        advice = f"An older toft wrote this {where}: read it with that toft."
    raise HandlerError(
        ErrorCategory.UNSUPPORTED,
        code,
        f"{where} schema version {version} is not supported (this toft reads {expected})",
        f"This toft reads {where} schema version {expected}. {advice}",
    )
