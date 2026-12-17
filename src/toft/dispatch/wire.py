"""What crosses between main and a runtime as JSON values: a planned call's params and the
reports main answers with.

`to_json` and `fields_to_json` turn params, option blocks and reports into JSON values
(tuples and sets as lists, paths as text, an outside path as the text it was given, a nested
config as its fields), so a call planned in main has the same key in the runtime
(`planner.call_of`), and an answer is what the runtime will read. Anything else is refused as
the contracts refuse it when written (`toft.contracts.refuse_not_json`): NOT_JSON, naming its
type, never its value, since a report can hold a secret. `fields_from_json` goes back: the
params a ticket or an effect carries in the shapes the params class declares.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from pathlib import PurePath
from typing import Any

from toft.contracts import not_json, refuse_not_json
from toft.core.config import Config, as_declared, field_types
from toft.core.scoped_paths import OutsidePath


def to_json(value: Any, what: str = "a value") -> Any:
    """`value` with JSON types only: mappings, lists (from tuples, and sorted from sets, so the
    same call always has the same key), paths as text and a config as its fields. What JSON
    still cannot carry is NOT_JSON naming its type; `what` says where it was found."""
    try:
        converted = _json_types(value)
    except RecursionError:
        raise not_json(what, None) from None
    refuse_not_json(converted, what)
    return converted


def fields_to_json(obj: Any, what: str = "a value") -> dict[str, Any]:
    """Every field of a dataclass instance (Params, a Config), defaults too, as JSON values."""
    return {f.name: to_json(getattr(obj, f.name), what) for f in dataclasses.fields(obj)}


def fields_from_json(cls: type, data: Mapping[str, Any]) -> dict[str, Any]:
    """`data`, the JSON values `fields_to_json` gave for params or a config of class `cls`,
    in the shapes its fields declare: lists as tuples, objects as nested configs, text as an
    outside path (which the Dispatcher binds again before the handler runs). A key `cls` lacks,
    or a value that fits no shape, passes through as it is, for `parse` to refuse."""
    hints = field_types(cls)
    return {
        key: as_declared(to_json(value), hints[key], configs=True) if key in hints else value
        for key, value in data.items()
    }


def _json_types(value: Any) -> Any:
    """`value` with the types toft turns into JSON turned; anything else as it is, for
    `refuse_not_json` to refuse."""
    if isinstance(value, OutsidePath):
        return value.given  # as the caller gave it: the runtime binds it again
    if isinstance(value, Config):
        return {f.name: _json_types(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {key: _json_types(item) for key, item in value.items()}
    if isinstance(value, set | frozenset):
        return sorted((_json_types(item) for item in value), key=repr)
    if isinstance(value, list | tuple):
        return [_json_types(item) for item in value]
    if isinstance(value, PurePath):
        return str(value)
    return value
