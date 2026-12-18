"""A runtime's name and the scopes it lives in: `runtimes/NAME` for a runtime, and
`runtimes/store` for the tenant's one package store, side by side in the `runtimes/` folder
(the design, "Runtime scopes and the package store")."""

from __future__ import annotations

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import SEGMENT, is_reserved, slug
from toft.dispatch import RUNTIMES_FOLDER

MODULE_NAME = "runtimes"
STORE_NAME = "store"
STORE = "/".join((RUNTIMES_FOLDER, STORE_NAME))  # the package store every runtime installs from
ARTIFACT_TYPE = "runtime"

NAME_RULE = (
    "NAME is the runtime's folder, runtimes/NAME: up to 100 of a-z, 0-9, '_', '.' and '-', "
    "starting with a letter or digit, not ending in a dot; not 'store' (the package store's) "
    "and no Windows device name (con, nul, aux, com1...)"
)


def usable(name: str) -> bool:
    """Whether `name` can name a runtime: its scope's last segment, by storage's rule."""
    return (
        bool(SEGMENT.fullmatch(name))
        and not name.endswith(".")
        and not is_reserved(name)
        and name != STORE_NAME
    )


def check_name(name: str) -> str:
    """`name`, when it can name a runtime; INVALID_NAME otherwise, with a name to try. The
    message never repeats what was typed; the name to try follows the rule, so it holds
    nothing but its characters."""
    if usable(name):
        return name
    if name.strip().lower() == STORE_NAME:
        why = "is the package store's name"
    elif is_reserved(name):
        why = "is a Windows device name"
    else:
        why = "breaks the rule"
    fix = slug(name)
    try_it = (
        f"try {fix!r}: toft runtimes create {fix}"
        if fix != name and usable(fix)
        else "e.g. toft runtimes create dev"
    )
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_NAME",
        f"the runtime's name {why}",
        f"{NAME_RULE}; {try_it}",
    )


def scope_of(name: str) -> str:
    """Runtime `name`'s scope: `runtimes/NAME`."""
    return "/".join((RUNTIMES_FOLDER, name))


def shown(name: str) -> str:
    """`name` as a message may repeat it: quoted when it can name a runtime (so it holds
    nothing but the rule's characters), else as `that name`."""
    return repr(name) if usable(name) else "that name"
