"""What a lookup may be called and hold. Its name follows the segment rule
(`toft.core.names`), with `personal:` before it for one of personal's, read from a tenant; at
personal itself the prefix names its own. Its value is JSON, at most 1 MiB of it, and holds no
key that names a secret. Ported from debox dc3289409f21, `debox.registry.lookups` (`encode`,
`check_name`)."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import validate_segment
from toft.core.personal import PERSONAL
from toft.core.redact import is_secret_name
from toft.core.sizes import human_size

PREFIX = f"{PERSONAL}:"
MAX_VALUE_BYTES = 1024 * 1024
LIST = "toft lookups list"
_KEY_SHOWN = 64  # a key a refusal names is cut to this many characters
_JSON_TYPES = (
    "text, numbers (never NaN or infinity), true, false, null, lists, and mappings whose keys "
    "are text"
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
    personal = text.startswith(PREFIX)
    name = text[len(PREFIX) :] if personal else text
    validate_segment(name, "the lookup's name")
    return LookupName(name, personal=personal and from_tenant)


def encode(value: Any) -> str:
    """`value` as the JSON text a lookup keeps; INVALID_VALUE when it is not JSON or is over
    1 MiB of it, and SECRET_IN_SETTINGS when a mapping in it has a key that names a secret
    (naming the key, never a value)."""
    try:
        problem = _not_json(value)
        text = None if problem else _dumps(value)
    except RecursionError:
        problem, text = "lists or mappings nested too deep", None
    if text is None:
        raise _invalid(
            f"the value is not JSON: it holds {problem}", f"A lookup holds {_JSON_TYPES}."
        )
    size = len(text.encode("utf-8"))
    if size > MAX_VALUE_BYTES:
        raise _invalid(
            f"the value is {human_size(size)} as JSON, and a lookup holds at most "
            f"{human_size(MAX_VALUE_BYTES)}",
            "Keep something that big as a file or a lake table, and its name here.",
        )
    secrets = sorted(set(_secret_keys(value)))
    if secrets:
        named = ", ".join(f"`{_cut(k)}`" for k in secrets)
        names = "names one" if len(secrets) == 1 else "name secrets"
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SECRET_IN_SETTINGS",
            f"a lookup never holds a secret, and {named} {names}",
            "Keep the credential in the vault: toft vault add NAME --platform PLATFORM --secret "
            "- (typed hidden). Keep only plain values here.",
        )
    return text


def decode(text: str) -> Any:
    """JSON text given for a value (`json_value`) as the value; INVALID_VALUE, never quoting
    the text, when it is not JSON."""

    def refuse(constant: str) -> Any:
        raise ValueError(constant)  # NaN, Infinity: not JSON, though Python reads them

    try:
        return json.loads(text, parse_constant=refuse)
    except (ValueError, RecursionError):
        raise _invalid(
            "the value is not JSON text",
            'Give JSON, e.g. --json-value \'{"704": "VND"}\' (in Python, pass the value '
            "itself); without --json-value the text is kept as it is.",
        ) from None


def _not_json(value: Any) -> str | None:
    """What in `value` JSON cannot hold (its type, never the value), or None."""
    if value is None or isinstance(value, str | bool | int):
        return None
    if isinstance(value, float):
        return None if math.isfinite(value) else "a number JSON cannot hold (NaN or infinity)"
    if isinstance(value, list | tuple):
        return next((p for v in value if (p := _not_json(v))), None)
    if isinstance(value, Mapping):
        key = next((k for k in value if not isinstance(k, str)), None)
        if key is not None:
            return f"a mapping key that is no text (a {type(key).__name__})"
        return next((p for v in value.values() if (p := _not_json(v))), None)
    return f"a {type(value).__name__}"


def _secret_keys(value: Any) -> Iterator[str]:
    """Each key, at any depth, that names a secret (`toft.core.redact.is_secret_name`)."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if is_secret_name(key):
                yield key
            yield from _secret_keys(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _secret_keys(item)


def _cut(key: str) -> str:
    return key if len(key) <= _KEY_SHOWN else key[: _KEY_SHOWN - 1] + "…"


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_VALUE", message, hint)


def _dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
