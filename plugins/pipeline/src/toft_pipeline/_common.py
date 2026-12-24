"""What the document and its validation share: how one is refused, which names a refusal may
repeat, and the walk over what a value holds."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from toft.core.dsl import VARIABLE_NAME, ExpressionError
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import holds_unmistakable_credential
from toft_pipeline.ops import NAME

WHERE = "pipeline document"
MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
_SAID_CHARS = 2000  # the most a message or a hint says: run history keeps both


def refused(what: str, hint: str, who: str = "") -> HandlerError:
    """INVALID_PIPELINE. `who` names the step that is wrong, in the message and the hint."""
    if who:
        what, hint = f"{who}: {what}", f"In {who}: {hint}"
    said, fix = (t if len(t) <= _SAID_CHARS else t[: _SAID_CHARS - 1] + "…" for t in (what, hint))
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PIPELINE", said, fix)


def bad_args(what: str, hint: str) -> HandlerError:
    """INVALID_PARAMS: a call, or a step's args, that its op does not take. A pipeline that is saved
    with a step like it is INVALID_PIPELINE, by the step's name (`refused`)."""
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", what, hint)


def too_big() -> HandlerError:
    return refused(
        f"the {WHERE} is over {MAX_DOCUMENT_BYTES // 1024**2} MiB as JSON",
        "Keep data in a lake table or a file, and name that in a step.",
    )


def views(count: int) -> list[str]:
    """What the `count` inputs of a step are called in its SQL by their place, wherever they are:
    `input` when there is one, else `input_1`, `input_2` and so on."""
    return ["input"] if count == 1 else [f"input_{n}" for n in range(1, count + 1)]


NOT_UNICODE = "holds text that is not Unicode (a lone surrogate)"
WRITE_AGAIN = (
    "Write the text again: a character in it was cut in half, or a file's name was read as the "
    "wrong encoding."
)


def is_text(text: str) -> bool:
    """Whether every character of it is one: half of a pair is in no file and no DuckDB."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def is_name(text: str) -> bool:
    """Whether `text` may be said in a message: a name by the rule, and no token's shape."""
    return NAME.fullmatch(text) is not None and not holds_unmistakable_credential(text)


MAX_VARIABLE_CHARS = 64
VARIABLE_RULE = (
    "A variable's name is letters a-z in either case, digits and _, starts with a letter and has "
    f"at most {MAX_VARIABLE_CHARS} characters."
)


def is_variable_name(name: str) -> bool:
    """Whether an expression can name a variable so, and a message may say it."""
    return (
        VARIABLE_NAME.fullmatch(name) is not None
        and len(name) <= MAX_VARIABLE_CHARS
        and not holds_unmistakable_credential(name)
    )


def place_of(arg: str, n: int, key: str | None) -> str:
    """Where the `n`th entry of the arg `arg` is, for a message: by its key when that is a name,
    `` `columns`, `total` ``, else by its place, as a value may have been typed there."""
    return f"`{arg}`, {f'`{key}`' if key is not None and is_name(key) else f'entry {n}'}"


@contextmanager
def expression_at(place: str) -> Iterator[None]:
    """The refusal of an expression inside begins with where it stands (`place_of`)."""
    try:
        yield
    except ExpressionError as exc:
        raise ExpressionError(f"{place}: {exc.message}", exc.hint or "") from None


def entries(value: Any) -> Iterable[tuple[str | None, Any]]:
    """A mapping's keys with their items, or a list's items, each with None."""
    return value.items() if isinstance(value, Mapping) else ((None, item) for item in value)


def all_unicode(value: Any) -> bool:
    """Whether every text that `value`, a list or a mapping, holds at any depth is one (`is_text`),
    keys too."""
    return all(is_text(t) for pair in inside(value) for t in pair if isinstance(t, str))


def inside(value: Any) -> Iterator[tuple[str | None, Any]]:
    """Everything `value` holds at any depth, in the order written, as `entries` gives it."""
    levels = [iter(entries(value))]
    while levels:
        for key, item in levels[-1]:
            yield key, item
            if isinstance(item, Mapping | list | tuple):
                levels.append(iter(entries(item)))
                break
        else:
            levels.pop()
