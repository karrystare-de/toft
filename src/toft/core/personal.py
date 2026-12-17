"""The personal level's name, and the rule a session keeps for it: a tenant session reads
personal and never changes it (`personal_read_only`)."""

from __future__ import annotations

from toft.core.errors import ErrorCategory, HandlerError

PERSONAL = "personal"  # the owner's own level, kept like a tenant under this reserved name


def personal_read_only(name: str, operation: str) -> HandlerError:
    """PERSONAL_READ_ONLY: a tenant session reads personal (`name`) and never changes it;
    `operation` could."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "PERSONAL_READ_ONLY",
        f"{name} is read-only from a tenant session; {operation} could change it",
        f'Change it in a personal session, toft.init(tenant="{PERSONAL}") in a new kernel or '
        "process, or promote what you wrote (code, a query, a document) from this tenant.",
    )
