"""A runtime's name and the scopes it lives in: `runtimes/NAME` for a runtime, and
`runtimes/store` for the tenant's one package store, side by side in the `runtimes/` folder
(the design, "Runtime scopes and the package store"). A runtime's name is its scope's last
segment, so storage's segment rule is its rule (`toft.core.names`)."""

from __future__ import annotations

import itertools
from collections.abc import Collection

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import SEGMENT_HINT, slug, validate_segment
from toft.dispatch import RUNTIMES_FOLDER

MODULE_NAME = "runtimes"
STORE_NAME = "store"
STORE = "/".join((RUNTIMES_FOLDER, STORE_NAME))  # the package store every runtime installs from
ARTIFACT_TYPE = "runtime"
WHAT = "the runtime's name"

NAME_RULE = (
    "NAME is the runtime's folder, runtimes/NAME, and is not 'store' (the package store's). "
    + SEGMENT_HINT
)


def usable(name: str) -> bool:
    """Whether `name` can name a runtime: a segment by storage's rule, and not `store`."""
    try:
        validate_segment(name, WHAT)
    except HandlerError:
        return False
    return name != STORE_NAME


def check_name(name: str, taken: Collection[str] = ()) -> str:
    """`name`, when it can name a runtime; INVALID_NAME otherwise, with a free name to try
    (none of `taken`). The message never repeats what was typed; the name to try follows the
    rule, so it holds nothing but its characters."""
    if usable(name):
        return name
    try:
        validate_segment(name, WHAT)
        message = f"{WHAT} is the package store's name"
    except HandlerError as exc:
        message = exc.message
    fix = free_name(slug(name), taken)
    try_it = f"Try {fix}: toft runtimes create {fix}" if fix else "E.g. toft runtimes create dev"
    raise HandlerError(
        ErrorCategory.INVALID_INPUT, "INVALID_NAME", message, f"{NAME_RULE} {try_it}."
    )


def free_name(base: str, taken: Collection[str]) -> str:
    """`base`, or `base-2`, `base-3`... : the first that can name a runtime and is not one of
    `taken`; "" for no `base`."""
    if not base:
        return ""
    names = (base if n == 1 else f"{base[: 99 - len(str(n))]}-{n}" for n in itertools.count(1))
    return next(n for n in names if usable(n) and n not in taken)


def scope_of(name: str) -> str:
    """Runtime `name`'s scope: `runtimes/NAME`."""
    return "/".join((RUNTIMES_FOLDER, name))
