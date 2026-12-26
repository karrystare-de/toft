"""What the owner calls a thing they name in words, such as a document or a task: one line, kept
as its artifact's name. A title is the owner's own text, so no message here repeats one; only
`closest`, a hint, does, and its caller keeps that out of run history (`context.mark_secret`)."""

from __future__ import annotations

import unicodedata

from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.personal import PREFIX, own_part
from toft.core.search import folded

TITLE_MAX = 200  # an artifact's name is no longer


def checked_title(title: str, field: str, example: str) -> str:
    """The title without the blanks around it, in NFC. INVALID_PARAMS when it is not one line of
    1-200 characters that show, or starts as what names a thing otherwise does: personal's, or a
    shortcut. `example` is a command that gives a good one."""
    title = unicodedata.normalize("NFC", title).strip()
    if not 0 < len(title) <= TITLE_MAX or not title.isprintable():
        raise _invalid(
            f"`{field}` must be 1-{TITLE_MAX} characters on one line, each one that shows",
            f"Pass a short one: {example}",
        )
    if title.startswith((PREFIX, "@")):
        start = PREFIX if title.startswith(PREFIX) else "@"
        raise _invalid(
            f"`{field}` starts with {start}, which means something else where one is named",
            "Start the title with another character.",
        )
    return title


def closest(title: str, titles: list[str]) -> str:
    """Which of `titles`, all of one level, may be meant: one that holds what was typed, in any
    case and with or without its marks, else one a letter away from it; "" for none."""
    typed = folded(title)
    if not typed:
        return ""
    holding = sorted((t for t in titles if typed in folded(own_part(t))), key=len)
    if holding:
        return did_you_mean(holding[0], holding)
    start = PREFIX if titles and titles[0].startswith(PREFIX) else ""
    return did_you_mean(start + title, titles)


def of_title(error: HandlerError) -> HandlerError:
    """What artifacts refused, for the owner, who gave a title: it calls it a `name`."""
    if error.code != "SECRET_IN_TEXT":
        return error
    message = error.message.replace("`name`", "the title", 1)
    return HandlerError(error.category, error.code, message, error.hint)


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)
