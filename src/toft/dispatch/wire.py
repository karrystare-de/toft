"""What crosses between main and a runtime as JSON values: a planned call's params and the
reports main answers with.

`to_json` and `fields_to_json` turn params, option blocks and reports into JSON values
(tuples and sets as lists, paths as text, a nested config as its fields), so a call planned in
main has the same key in the runtime (`planner.call_of`), and an answer is what the runtime
will read. Anything else is NOT_JSON, naming its type, never its value: a report can hold a
secret.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from pathlib import PurePath
from typing import Any

from toft.core.config import Config
from toft.core.errors import ErrorCategory, HandlerError

FOLDER_WRITE = "storage.write_file"  # the one operation a `path_under` grant can allow


def to_json(value: Any, what: str = "a value") -> Any:
    """`value` with JSON types only: mappings with text keys, lists (from tuples, and sorted
    from sets, so the same call always has the same key), paths as text and a config as its
    fields. Anything else is NOT_JSON naming its type; `what` says where it was found."""
    if value is None or isinstance(value, str | bool | int):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        raise _not_json(what, "a float that is not finite")
    if isinstance(value, Config):
        return fields_to_json(value, what)
    if isinstance(value, Mapping):
        return {_key(key, what): to_json(item, what) for key, item in value.items()}
    if isinstance(value, set | frozenset):
        return sorted((to_json(item, what) for item in value), key=repr)
    if isinstance(value, list | tuple):
        return [to_json(item, what) for item in value]
    if isinstance(value, PurePath):
        return str(value)
    raise _not_json(what, f"a {type(value).__name__}")


def fields_to_json(obj: Any, what: str = "a value") -> dict[str, Any]:
    """Every field of a dataclass instance (Params, a Config), defaults too, as JSON values."""
    return {f.name: to_json(getattr(obj, f.name), what) for f in dataclasses.fields(obj)}


def _key(key: Any, what: str) -> str:
    if isinstance(key, str):
        return key
    raise _not_json(what, f"a key that is not text ({type(key).__name__})")


def _not_json(what: str, found: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_JSON",
        f"{what} holds {found}, which JSON cannot carry",
        "What crosses to a runtime holds JSON values only: text, finite numbers, true, false, "
        "null, lists and objects with text keys (paths become text). Turn dates, decimals and "
        "bytes into text first.",
    )
