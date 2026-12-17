"""Shared name rules: a scope segment (and so a runtime's name) follows one, a tenant's name
(and so an environment's) the other, which takes no dot. Both refuse a Windows reserved name."""

from __future__ import annotations

import re

from toft.core.errors import ErrorCategory, HandlerError

SEGMENT_RULE = "^[a-z0-9][a-z0-9_.-]{0,99}$"
SEGMENT = re.compile(SEGMENT_RULE)
TENANT_NAME_RULE = "^[a-z0-9][a-z0-9_-]{0,99}$"
TENANT_NAME = re.compile(TENANT_NAME_RULE)

# Device names Windows refuses as file or folder names, in any case and with any extension
# (the one list every name rule uses). COM and LPT take 0-9 and the superscripts 1-3
# (Windows reads those as digits).
_PORTS = (*"0123456789", "¹", "²", "³")
WINDOWS_RESERVED = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        "conin$",
        "conout$",
        "clock$",
        *(f"com{i}" for i in _PORTS),
        *(f"lpt{i}" for i in _PORTS),
    }
)
# what a hint says the list is
RESERVED_TEXT = "con, prn, aux, nul, com0-9, com¹-³, lpt0-9, lpt¹-³, conin$, conout$ and clock$"


def _hint(rule: str, characters: str, dot: str = "") -> str:
    """What a name rule's refusal says: the pattern, in words, and the reserved names."""
    return (
        f"Names match {rule} ({characters}, starting with a letter or digit, at most 100 "
        f"characters){dot}, and are not a Windows reserved name: {RESERVED_TEXT}, in any case "
        "and with any extension."
    )


SEGMENT_HINT = _hint(
    SEGMENT_RULE, "lower-case letters, digits, `_`, `.` and `-`", ", don't end in a dot"
)
TENANT_NAME_HINT = _hint(TENANT_NAME_RULE, "lower-case letters, digits, `_` and `-`")


def is_reserved(segment: str) -> bool:
    """Whether Windows refuses `segment` as a name: a device name before its first dot
    (spaces before the dot are dropped, so `con .txt` is `con`), in any case."""
    return segment.split(".", 1)[0].rstrip().lower() in WINDOWS_RESERVED


def validate_segment(segment: str, what: str = "scope segment") -> str:
    """`segment` when it follows the segment rule; else INVALID_NAME, whose hint states the
    rule. Neither message nor hint holds the segment or a name made from it: what was typed
    may be anything. A trailing dot passes the pattern, but Windows drops it, so the name on
    disk would be another one."""
    why = _broken(segment, SEGMENT)
    if why is None and segment.endswith("."):
        why = "ends in a dot, which Windows drops"
    if why is None:
        return segment
    raise _invalid(what, why, SEGMENT_HINT)


def validate_tenant_name(name: str, what: str = "tenant name") -> str:
    """`name` when it follows the tenant name rule; else INVALID_NAME, whose hint states the
    rule. An environment's name follows it too. As for a segment, the name is not repeated."""
    why = _broken(name, TENANT_NAME)
    if why is None:
        return name
    raise _invalid(what, why, TENANT_NAME_HINT)


def _broken(name: object, pattern: re.Pattern[str]) -> str | None:
    """Why `name` breaks a rule of this shape (`pattern`, and no reserved name), or None."""
    if not isinstance(name, str):
        return "is not text"
    if is_reserved(name):
        return "is a Windows reserved name"
    if not pattern.fullmatch(name):
        return "breaks the name rule"
    return None


def _invalid(what: str, why: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_NAME", f"{what} {why}", hint)


def slug(segment: str) -> str:
    """The closest segment to `segment` that follows the rule, or "" when nothing is left."""
    s = re.sub(r"[^a-z0-9_.-]", "", re.sub(r"\s+", "-", segment.strip().lower()))
    s = s.lstrip("_.-")[:100].rstrip(".")
    if s and is_reserved(s):  # con -> con-1, con.txt -> con-1.txt
        head, dot, rest = s.partition(".")
        s = f"{head}-1{dot}{rest}"[:100].rstrip(".")
    return s
