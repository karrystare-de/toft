"""Shared name rules: a scope segment (and so a runtime's name) follows one, a tenant's name
(and so an environment's) the other, which takes no dot. Both refuse a Windows reserved name.
A scope's name is some segments with `/` between them (`validate_scope_name`).
A catalog row's name (a lookup's) follows the segment's pattern alone, as it is no file
(`validate_row_name`). A file or folder name follows Windows' rule (`name_problem`,
`WINDOWS_NAME_RULE`)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable

from toft.core.errors import ErrorCategory, HandlerError

SEGMENT_RULE = "^[a-z0-9][a-z0-9_.-]{0,99}$"
SEGMENT = re.compile(SEGMENT_RULE)
SCOPE_DEPTH = 8  # segments in a scope's name
TENANT_NAME_RULE = "^[a-z0-9][a-z0-9_-]{0,99}$"
TENANT_NAME = re.compile(TENANT_NAME_RULE)
# A catalog row's name (a lookup's) is no file: the segment's pattern, with none of Windows'
# file rules, so `aux.codes` and `x.` are names.
ROW_NAME_RULE = SEGMENT_RULE
ROW_NAME = re.compile(ROW_NAME_RULE)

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
KEBAB_MAX = 60  # characters of a name made of a title: it is typed, and stands in paths
MAX_NAME_BYTES = 255  # file systems limit a name's bytes, not its characters
# what no file or folder name may hold: what Windows forbids, both separators, control
# characters, and a lone surrogate (no file system's text)
FORBIDDEN = re.compile(r'[\\/<>:"|?*\x00-\x1f\x7f\ud800-\udfff]')
# Windows' rule for a file or folder name, in the one wording every hint gives it
WINDOWS_NAME_RULE = (
    'no / \\ < > : " | ? * or control characters, no dot or space at the end, none of '
    f"{RESERVED_TEXT} (in any case, with any extension), and at most {MAX_NAME_BYTES} bytes"
)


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
ROW_NAME_HINT = (
    f"Names match {ROW_NAME_RULE} (lower-case letters, digits, `_`, `.` and `-`, starting "
    "with a letter or digit, at most 100 characters)."
)


def is_reserved(segment: str) -> bool:
    """Whether Windows refuses `segment` as a name: a device name before its first dot
    (spaces before the dot are dropped, so `con .txt` is `con`), in any case."""
    return segment.split(".", 1)[0].rstrip().lower() in WINDOWS_RESERVED


def same_name_key(path: str) -> str:
    """What two names (or paths) share when Windows or macOS may hold them as one: the same
    but for case, or for an accent written as one character or as a letter and a combining
    mark (Unicode's forms). Composed again after the fold, which can take a name apart."""
    folded = unicodedata.normalize("NFC", path).casefold()
    return unicodedata.normalize("NFC", folded)


def name_problem(name: str) -> str | None:
    """Why `name` cannot be a file or folder name as it is on every platform (Windows would
    refuse it, or change it: a trailing dot or space is dropped), or None when it can. The
    reason never holds the name: what was typed may be anything."""
    if name in ("", ".", ".."):
        return "is empty" if not name else "is `.` or `..`"
    if FORBIDDEN.search(name):
        return "holds a character no file name may hold"
    if name[-1] in ". ":
        return "ends in a dot or a space, which Windows drops"
    if is_reserved(name):
        return "is a Windows reserved name"
    if len(name.encode("utf-8")) > MAX_NAME_BYTES:
        return f"is longer than {MAX_NAME_BYTES} bytes"
    return None


def validate_segment(segment: str, what: str = "scope segment") -> str:
    """`segment` when it follows the segment rule; else INVALID_NAME, whose hint states the
    rule. Neither message nor hint holds the segment or a name made from it: what was typed
    may be anything."""
    why = _segment_problem(segment)
    if why is None:
        return segment
    raise _invalid(what, why, SEGMENT_HINT)


def is_segment(segment: object) -> bool:
    """Whether `segment` follows the segment rule (what `validate_segment` takes), for a
    name read from disk, which may be anything."""
    return _segment_problem(segment) is None


def validate_scope_name(name: object) -> str:
    """`name` when it is a scope's name: at most SCOPE_DEPTH segments with `/` between them, each
    following the segment rule. INVALID_NAME otherwise, never repeating the name: it may be
    anything, a path included (`..`, `C:\\x`, `\\\\host\\share`)."""
    if not isinstance(name, str):
        validate_segment(name, "scope name")  # type: ignore[arg-type]
        raise AssertionError("validate_segment refuses what is not text")
    parts = name.split("/")
    if len(parts) > SCOPE_DEPTH:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_NAME",
            f"the scope name is {len(parts)} segments deep",
            f"Scope names are at most {SCOPE_DEPTH} '/'-separated segments: pick a shallower one.",
        )
    for part in parts:
        validate_segment(part, "a segment of the scope name")
    return name


def is_scope_name(name: object) -> bool:
    """Whether `validate_scope_name` takes `name`, for one read from a file, which may be
    anything."""
    try:
        validate_scope_name(name)
    except HandlerError:
        return False
    return True


def _segment_problem(segment: object) -> str | None:
    """Why `segment` breaks the segment rule, or None. A trailing dot passes the pattern, but
    Windows drops it, so the name on disk would be another one."""
    why = _broken(segment, SEGMENT)
    if why is None and isinstance(segment, str) and segment.endswith("."):
        why = "ends in a dot, which Windows drops"
    return why


def is_tenant_name(name: str) -> bool:
    """Whether `name` follows the tenant name rule, one that Windows keeps for itself apart."""
    return _broken(name, TENANT_NAME) is None


def validate_tenant_name(name: str, what: str = "tenant name") -> str:
    """`name` when it follows the tenant name rule; else INVALID_NAME, whose hint states the
    rule. An environment's name follows it too. As for a segment, the name is not repeated."""
    why = _broken(name, TENANT_NAME)
    if why is None:
        return name
    raise _invalid(what, why, TENANT_NAME_HINT)


def validate_row_name(name: str, what: str) -> str:
    """`name` when it follows the row name rule, a catalog row's (a lookup's): the pattern
    alone, since the name is no file; else INVALID_NAME, whose hint states the rule. As for a
    segment, the name is not repeated."""
    if not isinstance(name, str):
        raise _invalid(what, "is not text", ROW_NAME_HINT)
    if not ROW_NAME.fullmatch(name):
        raise _invalid(what, "breaks the name rule", ROW_NAME_HINT)
    return name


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
    """The closest segment to `segment` that follows the rule, or "" when nothing is left. A
    letter with an accent becomes that letter."""
    plain = unicodedata.normalize("NFKD", segment).strip().lower()
    s = re.sub(r"[^a-z0-9_.-]", "", re.sub(r"\s+", "-", plain))
    s = s.lstrip("_.-")[:100].rstrip(".")
    if s and is_reserved(s):  # con -> con-1, con.txt -> con-1.txt
        head, dot, rest = s.partition(".")
        s = f"{head}-1{dot}{rest}"[:100].rstrip(".")
    return s


def kebab(text: str) -> str:
    """A name for what `text` is the title of, in kebab case: `Orders extract, by SCN` ->
    `orders-extract-by-scn`. It is a segment that follows the rule, of 60 characters at most, or
    "" when no letter or digit is left."""
    plain = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    words = re.findall(r"[a-z0-9]+", "".join(c for c in plain if not unicodedata.combining(c)))
    name = "-".join(words)[:KEBAB_MAX].rstrip("-")
    return f"{name}-1" if name and is_reserved(name) else name


def tenant_slug(name: str) -> str:
    """The closest tenant name to `name` that follows its rule, or "": a segment's, with no dot."""
    return slug(name.replace(".", " ").strip())


def free_names(
    base: str,
    taken: Callable[[str], bool],
    n: int = 3,
    *,
    between: str = "-",
    longest: int | None = None,
) -> list[str]:
    """Up to `n` free names `base-2`, `base-3`, ..., none of more than `longest` characters: the
    base is cut for it."""
    found: list[str] = []
    for i in range(2, 1000):
        if len(found) == n:
            break
        end = f"{between}{i}"
        cut = base if longest is None else base[: longest - len(end)]
        if not taken(candidate := cut + end):
            found.append(candidate)
    return found
