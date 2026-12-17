"""Issue: one warning or error in a result."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from toft.contracts.schema import field_of, invalid_contract
from toft.core.errors import ErrorCategory, HandlerError


@dataclass(frozen=True)
class Issue:
    """A warning or an error. An error made from a `HandlerError` carries its category and
    hint; a warning may leave both out."""

    code: str
    message: str
    hint: str | None = None
    category: ErrorCategory | None = None

    def __post_init__(self) -> None:
        if self.category is not None:
            object.__setattr__(self, "category", ErrorCategory(self.category))

    @classmethod
    def from_error(cls, error: HandlerError) -> Issue:
        return cls(error.code, error.message, error.hint, error.category)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.hint is not None:
            out["hint"] = self.hint
        if self.category is not None:
            out["category"] = self.category.value
        return out

    @classmethod
    def from_dict(cls, data: Any, where: str = "issue") -> Issue:
        """Read an issue, ignoring fields it does not know; `where` names it in a refusal."""
        raw = field_of(data, "category", (str, type(None)), where, None)
        try:
            category = None if raw is None else ErrorCategory(raw)
        except ValueError:
            raise invalid_contract(
                where, "unknown category", f"Use one of: {', '.join(ErrorCategory)}."
            ) from None
        return cls(
            code=field_of(data, "code", str, where),
            message=field_of(data, "message", str, where),
            hint=field_of(data, "hint", (str, type(None)), where, None),
            category=category,
        )
