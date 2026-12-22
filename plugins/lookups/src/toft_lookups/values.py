"""What a lookup may be called and hold. Its name follows the row name rule
(`toft.core.names`), with `personal:` before it for one of personal's, read from a tenant; at
personal itself the prefix names its own. Its value is JSON, at most 1 MiB of it (nested no
deeper than core's params allow, `toft.core.params.MAX_NESTING`), and holds no credential: no
key that names a secret or holds one, and no text that holds one. Ported from debox
dc3289409f21, `debox.registry.lookups` (`encode`, `check_name`)."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import validate_row_name
from toft.core.params import nested_too_deep, too_deep
from toft.core.personal import PREFIX, personal_part
from toft.core.redact import holds_credential, is_secret_name
from toft_lookups.params import SetParams

MAX_VALUE_BYTES = 1024 * 1024
LIST = "toft lookups list"
_SHOWN = 64  # a key or a place a refusal names is cut to this many characters
_JSON_TYPES = (
    "text, numbers (never NaN or infinity), true, false, null, lists, and mappings whose keys "
    "are text"
)
_VAULT = (
    "Keep the credential in the vault: toft vault add NAME --platform PLATFORM --secret - "
    "(typed hidden). Keep only plain values here: a URL or a host without its login."
)


@dataclass(frozen=True)
class LookupName:
    """A lookup's name as a call gives it: its name in its catalog, and whether it is one of
    personal's, read from a tenant (`personal`)."""

    name: str
    personal: bool = False

    @property
    def shown(self) -> str:
        """The name as the call's level names it: `personal:` before one of personal's."""
        return PREFIX + self.name if self.personal else self.name


def lookup_name(text: str, *, from_tenant: bool) -> LookupName:
    """The lookup `text` names; INVALID_NAME, whose hint states the rule, when the name (what
    follows `personal:`) breaks it. `from_tenant`: the call runs in a tenant, from which the
    prefix reaches personal."""
    part = personal_part(text)
    name = text if part is None else part
    validate_row_name(name, "the lookup's name")
    return LookupName(name, personal=part is not None and from_tenant)


def encode(value: Any) -> str:
    """`value` as the JSON text a lookup keeps. INVALID_VALUE when it is not JSON or is over
    1 MiB of it; SECRET_IN_SETTINGS when a key or a text
    in it holds a credential, or a key names a secret (naming the key, never a value)."""
    walked = _walk(value)
    text = _dumps(value)
    size = len(text.encode("utf-8"))
    if size > MAX_VALUE_BYTES:
        raise _invalid(
            f"the value is {size:,} bytes as JSON, and a lookup holds at most "
            f"{MAX_VALUE_BYTES:,} (1 MiB)",
            "Keep something that big as a file or a lake table, and its name here.",
        )
    if any(holds_credential(k) for k in walked.keys):  # so no refusal may name a key
        raise _secret("a key in it holds a credential")
    secrets = sorted({k for k in walked.keys if is_secret_name(k)})
    if secrets:
        named = ", ".join(f"`{_cut(k)}`" for k in secrets)
        raise _secret(f"{named} {'names one' if len(secrets) == 1 else 'name secrets'}")
    held = next((where for where, t in walked.texts if holds_credential(t)), None)
    if held is not None:
        at = f"the value at `{_cut(held)}`" if held else "the value"
        raise _secret(
            f"{at} holds a credential (a URL with a login, a connection string or a token)"
        )
    return text


def decode(text: str) -> Any:
    """JSON text given for a value (`json_value`) as the value; INVALID_VALUE, never quoting
    the text, when it is not JSON. Core's params check saw only text, so the value read is
    checked as it checks `data` (`nested_too_deep`): one nested deeper than its limit, or too
    deep for Python to read, is INVALID_PARAMS in its words."""

    def refuse(constant: str) -> Any:
        raise ValueError(constant)  # NaN, Infinity: not JSON, though Python reads them

    try:
        value = json.loads(text, parse_constant=refuse)
    except RecursionError:
        raise too_deep(SetParams, "data") from None
    except ValueError:
        raise _invalid(
            "the value is not JSON text",
            'Give JSON, e.g. --json-value \'{"704": "VND"}\' (in Python, pass the value '
            "itself); without --json-value the text is kept as it is.",
        ) from None
    if nested_too_deep(value):
        raise too_deep(SetParams, "data")
    return value


@dataclass
class _Walked:
    """What a value holds: each mapping key, and each text with where it is (`a.b[0]`; ""
    for the value itself)."""

    keys: list[str] = field(default_factory=list)
    texts: list[tuple[str, str]] = field(default_factory=list)


def _walk(value: Any) -> _Walked:
    """Every key and text in `value`, walked a level at a time, never by recursing.
    INVALID_VALUE for what JSON cannot hold, named by its type only. The top and the inside
    are one walk, so one rule."""
    found = _Walked()
    level: list[tuple[Any, str]] = [(value, "")]
    depth = 0
    while level:
        inner: list[tuple[Any, str]] = []
        for item, where in level:
            problem = _not_json(item, inside=depth > 0)
            if problem is not None:
                raise _invalid(
                    f"the value is not JSON: it {problem}", f"A lookup holds {_JSON_TYPES}."
                )
            if isinstance(item, str):
                found.texts.append((where, item))
            elif isinstance(item, Mapping):
                found.keys += item
                inner += [(v, f"{where}.{k}" if where else k) for k, v in item.items()]
            elif isinstance(item, list | tuple):
                inner += [(v, f"{where}[{i}]") for i, v in enumerate(item)]
        depth += 1
        level = inner
    return found


def _not_json(item: Any, *, inside: bool) -> str | None:
    """What JSON cannot hold in `item` itself, by its type, never its value (`is a date`, or
    `holds a date` for an item `inside` the value), or None."""
    if item is None or isinstance(item, str | bool | int | list | tuple):
        return None
    verb = "holds" if inside else "is"
    if isinstance(item, float):
        return (
            None if math.isfinite(item) else f"{verb} a number JSON cannot hold (NaN or infinity)"
        )
    if isinstance(item, Mapping):
        key = next((k for k in item if not isinstance(k, str)), None)
        return None if key is None else f"holds a mapping key that is no text ({_a(key)})"
    return f"{verb} {_a(item)}"


def _a(item: Any) -> str:
    """`a date`, `an int`: what `item` is, by its type's name."""
    kind = type(item).__name__
    return f"{'an' if kind[:1] in 'aeiou' else 'a'} {kind}"


def _secret(what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "SECRET_IN_SETTINGS",
        f"a lookup never holds a secret, and {what}",
        _VAULT,
    )


def _cut(text: str) -> str:
    return text if len(text) <= _SHOWN else text[: _SHOWN - 1] + "…"


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_VALUE", message, hint)


def _dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
