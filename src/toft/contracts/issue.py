"""Issue: one warning or error in a result."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any

from toft.contracts.schema import enum_of, field_of
from toft.core.errors import ErrorCategory, HandlerError, Place


@dataclass(frozen=True)
class Issue:
    """A warning or an error. An error made from a `HandlerError` carries its category and
    hint; a warning may leave both out. `at` is the place in the call's own text (its SQL) that
    it is about, and `param` the name of the call's param that it is about."""

    code: str
    message: str
    hint: str | None = None
    category: ErrorCategory | None = None
    at: Place | None = None
    param: str | None = None

    def __post_init__(self) -> None:
        if self.category is not None:
            object.__setattr__(self, "category", ErrorCategory(self.category))

    @classmethod
    def from_error(cls, error: HandlerError) -> Issue:
        return cls(error.code, error.message, error.hint, error.category, error.at, error.param)

    def to_error(self) -> HandlerError:
        """The error it was made from, to raise it again."""
        category = self.category or ErrorCategory.INTERNAL
        return HandlerError(
            category, self.code, self.message, self.hint, at=self.at, param=self.param
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.hint is not None:
            out["hint"] = self.hint
        if self.category is not None:
            out["category"] = self.category.value
        if self.at is not None:
            out["at"] = asdict(self.at)
        if self.param is not None:
            out["param"] = self.param
        return out

    @classmethod
    def from_dict(cls, data: Any, where: str = "issue") -> Issue:
        """Read an issue, ignoring fields it does not know; `where` names it in a refusal."""
        at = field_of(data, "at", dict | None, where, None)
        return cls(
            code=field_of(data, "code", str, where),
            message=field_of(data, "message", str, where),
            hint=field_of(data, "hint", str | None, where, None),
            category=enum_of(data, "category", ErrorCategory, where, optional=True),
            at=None
            if at is None
            else Place(*(field_of(at, f.name, int, where) for f in fields(Place))),
            param=field_of(data, "param", str | None, where, None),
        )
