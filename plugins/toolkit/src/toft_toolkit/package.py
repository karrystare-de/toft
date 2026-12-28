"""The package behind the `kit` command, `toft_kit`, as the toolkit's own operations use it: it is
loaded when one needs it, and what it refuses is toft's error. And the base of those
operations."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.dispatch import Handler
from toft_toolkit.kits import MODULE, Kit, Kits, as_now

if TYPE_CHECKING:
    from toft.core.scoped_paths import ScopedPath

KIT_FIELD = {"positional": True, "complete": "kit"}
SEE_KITS = "The kits: toft toolkit list"


@contextmanager
def toft_kit() -> Iterator[Any]:
    """`toft_kit.api`; what it raises is toft's error, its hints with toft's commands."""
    try:
        from toft_kit import api
        from toft_kit.errors import KitError
    except ImportError:
        raise _missing() from None
    try:
        yield api
    except KitError as exc:
        raise _refusal(exc.exit_code, exc.code, exc.message, exc.hint) from None


def _missing() -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "TOOLKIT_MISSING",
        "the package that builds and reads bundles, toft-kit, is not installed",
        "Install it with main's other packages: uv sync --extra main",
    )


# what another program said is no text to keep: it may hold anything
_NOT_KEPT = {"COMMAND_FAILED": "a program that builds the bundle failed"}
_COMMANDS = (
    (re.compile(r"\bkit cache clean\b"), "toft toolkit cache --clean all"),
    (re.compile(r"\bkit (?=(?:list|show|bundle|verify|doctor)\b)"), "toft toolkit "),
    (re.compile(r"\btoft toolkit doctor\b"), "toft toolkit doctor --network"),
)


def _refusal(exit_code: int, code: str, message: str, hint: str) -> HandlerError:
    for command, own in _COMMANDS:
        hint = command.sub(own, hint)
    category = ErrorCategory.INVALID_INPUT if exit_code == 2 else ErrorCategory.EXTERNAL
    return HandlerError(category, code, _NOT_KEPT.get(code, message), hint)


def _not_a_folder(name: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "NOT_A_FOLDER",
        f"{MODULE}:{name} is a file, and the toolkit's folder belongs there",
        f"Move the file away: toft storage show {MODULE} says which folder it is in.",
    )


class CatalogHandler(Handler):
    """The base of the toolkit's own operations: the checkout's kits, and where they are."""

    module = MODULE
    safety_tier = "S0"
    kits: ClassVar[Kits]
    root: ClassVar[Path | None]

    def _kit(self, name: str) -> Kit:
        """UNKNOWN_KIT when none is called that, with the closest one's name."""
        kit = self.kits.by_name.get(name)
        if kit is None:
            near = did_you_mean(name, self.kits.by_name)
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "UNKNOWN_KIT",
                "no kit has the name given",
                f"{near} {SEE_KITS}".strip(),
            )
        if kit.problem is not None:
            raise kit.problem
        return as_now(kit)

    def _where(self) -> Path | None:
        """The folder `toft_kit` looks for the kits from."""
        return None if self.root is None else self.root / "toolkit"

    def _own_folder(self, name: str) -> ScopedPath:
        """Folder `name` of the toolkit's own scope, both made when missing. NOT_A_FOLDER when
        a file lies there."""
        folder = self.context.dispatch(
            "storage.path", scope=MODULE, relative=name, write=True
        ).value
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except FileExistsError:
            raise _not_a_folder(name) from None
        return folder

    def _is_there(self, name: str) -> bool:
        """Whether the toolkit's own scope and its folder `name` are made: a look makes neither.
        NOT_A_FOLDER when a file lies there."""
        seen = self.context.dispatch("storage.path", check=False, scope=MODULE, relative=name)
        if not seen.ok and seen.errors[0].code == "SCOPE_NOT_FOUND":
            return False
        folder = seen.raise_for_error().value
        if folder.is_file():
            raise _not_a_folder(name)
        return bool(folder.is_dir())
