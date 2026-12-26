"""How a facade call reports its result: `OperationError` when it failed, a Python warning
for each of its warnings otherwise."""

from __future__ import annotations

import sys
import warnings
from types import FrameType

from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory, HandlerError, Place


class OperationError(HandlerError):
    """A failed call, raised by a facade method: its code, message and hint, and `result`, the
    whole `ExecutionResult`. Its text ends with the hint, so a notebook's traceback shows how
    to fix it."""

    def __init__(
        self,
        category: ErrorCategory,
        code: str,
        message: str,
        hint: str | None = None,
        result: ExecutionResult | None = None,
        *,
        at: Place | None = None,
        param: str | None = None,
    ) -> None:
        super().__init__(category, code, message, hint, at=at, param=param)
        self.result = result

    @classmethod
    def from_result(cls, result: ExecutionResult) -> OperationError:
        """The error of a failed result (its first error)."""
        try:
            result.raise_for_error()
        except HandlerError as e:
            return cls(e.category, e.code, e.message, e.hint, result, at=e.at, param=e.param)
        raise ValueError(f"{result.operation} did not fail")

    def __str__(self) -> str:
        return super().__str__() + (f"\nhint: {self.hint}" if self.hint else "")


def raise_or_warn(result: ExecutionResult, *, stacklevel: int) -> ExecutionResult:
    """`result`, after raising OperationError when it failed and warning about each of its
    warnings. `stacklevel` counts from the caller of `raise_or_warn`, as for
    `warnings.warn`; from there on, a module's own face over a facade is no caller: Python
    shows a warning once for each line, and that line would be toft's for every call."""
    if not result.ok:
        raise OperationError.from_result(result)
    level = _caller(stacklevel) if result.warnings else 0
    for w in result.warnings:
        warnings.warn(
            f"{w.code}: {w.message}" + (f" (hint: {w.hint})" if w.hint else ""),
            stacklevel=level + 1,
        )
    return result


def _caller(stacklevel: int) -> int:
    """How many frames above the function that asks the call was made: `stacklevel`, and past
    toft's own. It is the outermost one when there are fewer: `atexit` calls with none above."""
    frame, level = sys._getframe(1), 0
    while frame.f_back is not None and (level < stacklevel or _is_toft(frame)):
        frame, level = frame.f_back, level + 1
    return level


def _is_toft(frame: FrameType) -> bool:
    """Whether its code is toft's, or a plugin's: a package `toft_...` with a `MODULE`, which a
    person's own `toft_report` has none of."""
    package = str(frame.f_globals.get("__name__", "")).partition(".")[0]
    plugin = package.startswith("toft_") and hasattr(sys.modules.get(package), "MODULE")
    return package == "toft" or plugin
