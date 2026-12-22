"""What a kit says, as toft reports it.

A kit's result, its warnings and the message of its error may hold data (a column's name, a
row's number, a file's path), so they go in the call's report, which is shown and never kept:
with the paths of the call's temp scope as the names the files have in toft, the kit's own
flags as toft's, and each secret of the profile taken out. An error or a warning is kept in run
history, so it has only what is the same whatever happened: the code, and the meaning and the
fix that the kit's `ERRORS` table gives that code.
"""

from __future__ import annotations

import errno
import math
import re
from collections.abc import Iterable, Mapping
from pathlib import PurePath
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import redact
from toft.dispatch.files import disk_full
from toft_toolkit.kits import Kit
from toft_toolkit.params import PROFILE, Shape
from toft_toolkit.script import failure_code

# the report's own keys: a kit's result of one of these names is under `kit_<name>`
OWN_KEYS = frozenset({"files", "file_count", "effects", "classification", "dry_run", "said"})
WARNINGS = "warnings"
SAID = "What the kit said is in the report, under `said`."  # the end of an error's hint
MAX_DEPTH = 40  # of a result's lists and mappings, one in another; deeper is said, not shown
# the exit codes kits share (toolkit/utils/README.md), as an error's category
_CATEGORY = {
    2: ErrorCategory.INVALID_INPUT,
    3: ErrorCategory.PERMISSION,
    4: ErrorCategory.UNSUPPORTED,
}
# what the kits' shared block raises for a package (`need`), so no kit's table has it
_PACKAGE = {
    "DRIVER_MISSING": "a package it needs is not installed",
    "DRIVER_LOAD_FAILED": "a package it needs could not be loaded",
}
# a hint that only helps someone who runs the script: its command, or its .env and the keys there
_STANDALONE = re.compile(r"uv run|\.env\b|\.py\b|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b")


class Words:
    """The kit's texts as toft says them. `paths` are what a path the kit was given, or wrote,
    is called in toft."""

    def __init__(self, shape: Shape, secrets: Iterable[str]) -> None:
        self._shape = shape
        self._secrets = tuple(secrets)
        self._paths: dict[str, str] = {}

    def path(self, path: PurePath, label: str) -> None:
        """`path` is called `label` from here on, in each form a text may have it in."""
        for form in (str(path), path.as_posix(), repr(str(path))[1:-1]):
            self._paths.setdefault(form, label)

    def text(self, text: str) -> str:
        for form in sorted(self._paths, key=len, reverse=True):  # a file before its folder
            text = text.replace(form, self._paths[form])
        text = text.replace("\\", "/") if any(v in text for v in self._joined()) else text
        return redact(text, self._secrets) if self._secrets else text

    def _joined(self) -> list[str]:
        """A folder's name with a system's separator after it: a file in it we did not name."""
        return [f"{label}\\" for label in self._paths.values()]

    def message(self, text: str) -> str:
        """A sentence of the kit's for a person: `text`, its flags as toft spells them."""
        return self._shape.in_toft(self.text(text))

    def value(self, value: Any, depth: int = 0) -> Any:
        """A result as JSON holds it: a number that is none (NaN) and any other object as its
        text."""
        if value is None or isinstance(value, bool | int):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else str(value)
        if depth > MAX_DEPTH:
            return "..."
        if isinstance(value, Mapping):
            return {self.text(str(k)): self.value(v, depth + 1) for k, v in value.items()}
        if isinstance(value, list | tuple | set | frozenset):
            return [self.value(v, depth + 1) for v in value]
        return self.text(str(value))

    def report(self, found: Mapping[str, Any]) -> dict[str, Any]:
        """The kit's result as the call's report has it, its warnings with it."""
        out: dict[str, Any] = {}
        for key, value in found.items():
            name = str(key)
            if name == WARNINGS:
                continue
            out[f"kit_{name}" if name in OWN_KEYS else name] = self.value(value)
        if said := warnings_in(found):
            out[WARNINGS] = [self.message(w) for w in said]
        return out


def warnings_in(found: Mapping[str, Any]) -> list[str]:
    said = found.get(WARNINGS)
    return [str(w) for w in said] if isinstance(said, list | tuple) else []


def warned(kit: Kit, found: Mapping[str, Any]) -> tuple[Issue, ...]:
    """KIT_WARNINGS when the kit warned: how often, as what it said is in the report."""
    count = len(warnings_in(found))
    if not count:
        return ()
    return (
        Issue(
            "KIT_WARNINGS",
            f"kit {kit.name} gave {count} warning(s)",
            "They are in the report, under `warnings`.",
        ),
    )


def failure(shape: Shape, exc: Any, *, profile: bool) -> HandlerError:
    """The kit's own error (`UtilError`) as toft's: its code, and what the kit's table says of
    it. `profile` is whether the call named one."""
    code = failure_code(getattr(exc, "code", None))
    known = shape.script.failures.get(code)
    kit = shape.kit
    if known is not None:
        meaning, hint = known.meaning.rstrip("."), _hint(shape, known.hint, profile=profile)
    elif code in _PACKAGE:
        meaning, hint = _PACKAGE[code], f"{_install(kit)}. {SAID}"
    else:
        meaning, hint = "it stopped", _hint(shape, "", profile=profile)
    category = _CATEGORY.get(getattr(exc, "exit_code", 1), ErrorCategory.EXTERNAL)
    return HandlerError(category, code, f"kit {kit.name}: {meaning}", hint)


def _install(kit: Kit) -> str:
    """How a kit gets its packages back, where it runs."""
    if kit.runs_in == "main":
        return "Install main's packages again: uv sync --extra main"
    return "Build the runtime it ran in again: toft runtimes reset"


def _hint(shape: Shape, hint: str, *, profile: bool) -> str:
    kit = shape.kit
    if hint and _STANDALONE.search(hint) is None:
        return f"{shape.in_toft(hint).rstrip('.')}. {SAID}"
    see = f"See what it takes: toft toolkit {kit.name} --help."
    assert kit.marks is not None
    takes = any(name == PROFILE for name in shape.params_cls.__dataclass_fields__)
    if takes and not profile:
        see += (
            f" Its settings and its secret come from a profile: pass profile=NAME (toft vault "
            f"add NAME --platform {kit.marks.platform} makes one)."
        )
    return f"{see} {SAID}"


def stopped(kit: Kit, exc: BaseException, line: str) -> HandlerError:
    """What a kit raised that is no error of its own: DISK_FULL, or KIT_FAILED, naming the
    exception's type and the script's `line`, never its words."""
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return disk_full(f"the files of kit {kit.name}")
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "KIT_FAILED",
        f"kit {kit.name} stopped on an error of its own ({type(exc).__name__}{line})",
        f"To see all of it, run the kit standalone: {kit.standalone}",
    )
