"""Shared name rules: a scope segment, and so a runtime's name, follows them."""

from __future__ import annotations

import re

from toft.core.errors import ErrorCategory, HandlerError

SEGMENT_RULE = "^[a-z0-9][a-z0-9_.-]{0,99}$"
SEGMENT = re.compile(SEGMENT_RULE)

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
SEGMENT_HINT = (
    f"Names match {SEGMENT_RULE} (lower-case letters, digits, `_`, `.` and `-`, starting with a "
    "letter or digit, at most 100 characters), don't end in a dot, and are not a Windows "
    f"reserved name: {RESERVED_TEXT}, in any case and with any extension."
)


def is_reserved(segment: str) -> bool:
    """Whether Windows refuses `segment` as a name: a device name before its first dot
    (spaces before the dot are dropped, so `con .txt` is `con`), in any case."""
    return segment.split(".", 1)[0].rstrip().lower() in WINDOWS_RESERVED


def validate_segment(segment: str, what: str = "scope segment") -> str:
    """`segment` when it follows the rule; else INVALID_NAME, with the rule and a name to try
    in the hint. A trailing dot passes the pattern, but Windows drops it, so the name on
    disk would be another one."""
    if is_reserved(segment):
        why = "is a Windows reserved name"
    elif not SEGMENT.fullmatch(segment):
        why = "breaks the name rule"
    elif segment.endswith("."):
        why = "ends in a dot, which Windows drops"
    else:
        return segment
    fix = slug(segment)
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_NAME",
        f"{what} {segment!r} {why}",
        hint=SEGMENT_HINT + (f" Try `{fix}`." if fix else ""),
    )


def slug(segment: str) -> str:
    """The closest segment to `segment` that follows the rule, or "" when nothing is left."""
    s = re.sub(r"[^a-z0-9_.-]", "", re.sub(r"\s+", "-", segment.strip().lower()))
    s = s.lstrip("_.-")[:100].rstrip(".")
    if s and is_reserved(s):  # con -> con-1, con.txt -> con-1.txt
        head, dot, rest = s.partition(".")
        s = f"{head}-1{dot}{rest}"[:100].rstrip(".")
    return s
