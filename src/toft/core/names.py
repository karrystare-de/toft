"""Shared name rules: a scope segment, and so a runtime's name, follows them; a file or
folder name follows Windows' rule (`name_problem`, `WINDOWS_NAME_RULE`)."""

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
MAX_NAME_BYTES = 255  # file systems limit a name's bytes, not its characters
# what no file or folder name may hold: what Windows forbids, both separators, control
# characters, and a lone surrogate (no file system's text)
_FORBIDDEN = re.compile(r'[\\/<>:"|?*\x00-\x1f\x7f\ud800-\udfff]')
# Windows' rule for a file or folder name, in the one wording every hint gives it
WINDOWS_NAME_RULE = (
    'no / \\ < > : " | ? * or control characters, no dot or space at the end, none of '
    f"{RESERVED_TEXT} (in any case, with any extension), and at most {MAX_NAME_BYTES} bytes"
)
SEGMENT_HINT = (
    f"Names match {SEGMENT_RULE} (lower-case letters, digits, `_`, `.` and `-`, starting with a "
    "letter or digit, at most 100 characters), don't end in a dot, and are not a Windows "
    f"reserved name: {RESERVED_TEXT}, in any case and with any extension."
)


def is_reserved(segment: str) -> bool:
    """Whether Windows refuses `segment` as a name: a device name before its first dot
    (spaces before the dot are dropped, so `con .txt` is `con`), in any case."""
    return segment.split(".", 1)[0].rstrip().lower() in WINDOWS_RESERVED


def name_problem(name: str) -> str | None:
    """Why `name` cannot be a file or folder name as it is on every platform (Windows would
    refuse it, or change it: a trailing dot or space is dropped), or None when it can. The
    reason never holds the name: what was typed may be anything."""
    if name in ("", ".", ".."):
        return "is empty" if not name else "is `.` or `..`"
    if _FORBIDDEN.search(name):
        return "holds a character no file name may hold"
    if name[-1] in ". ":
        return "ends in a dot or a space, which Windows drops"
    if is_reserved(name):
        return "is a Windows reserved name"
    if len(name.encode("utf-8")) > MAX_NAME_BYTES:
        return f"is longer than {MAX_NAME_BYTES} bytes"
    return None


def validate_segment(segment: str, what: str = "scope segment") -> str:
    """`segment` when it follows the rule; else INVALID_NAME, whose hint states the rule.
    Neither message nor hint holds the segment or a name made from it: what was typed may be
    anything. A trailing dot passes the pattern, but Windows drops it, so the name on disk
    would be another one."""
    if is_reserved(segment):
        why = "is a Windows reserved name"
    elif not SEGMENT.fullmatch(segment):
        why = "breaks the name rule"
    elif segment.endswith("."):
        why = "ends in a dot, which Windows drops"
    else:
        return segment
    raise HandlerError(
        ErrorCategory.INVALID_INPUT, "INVALID_NAME", f"{what} {why}", hint=SEGMENT_HINT
    )


def slug(segment: str) -> str:
    """The closest segment to `segment` that follows the rule, or "" when nothing is left."""
    s = re.sub(r"[^a-z0-9_.-]", "", re.sub(r"\s+", "-", segment.strip().lower()))
    s = s.lstrip("_.-")[:100].rstrip(".")
    if s and is_reserved(s):  # con -> con-1, con.txt -> con-1.txt
        head, dot, rest = s.partition(".")
        s = f"{head}-1{dot}{rest}"[:100].rstrip(".")
    return s
