"""A text that is sent as it is typed: how an operation tells a late one, or one made from a text
that is gone by now, from the one to keep. A document's draft and a query's go by it.

Whoever writes says what its text was made from (`base`, the `edit` it last saw) and, when it sends
several, which of its own texts this is: `writer`, a name it gives itself, and `number`, higher
each time. The place the text is kept in has an `edit`, higher with each change, and who wrote it
last (`Place`):

- a text of the writer that wrote last, with a higher number, `follows` its own older one, whatever
  its `base`: a page needs no answer to the last text before it sends the next;
- one with a number no higher than its writer's last is `late`, and is dropped: a newer one of the
  same writer is there;
- any other is made from a text it has not seen the end of, unless `base` is the place's `edit`. It
  takes no other text's place: the operation refuses it (DRAFT_STALE), and the writer shows both.

`goes_over` says whether a text that is not late may take the place of the one there is. What an
operation adds is its own: a text that is the same, or a place that is empty, stops nothing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from toft.core.descriptions import looks_secret
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params

NUMBER_MAX = 2**63 - 1  # where SQLite's numbers end


class Sent(Protocol):
    """A text as its writer sends it."""

    @property
    def writer(self) -> str | None: ...
    @property
    def number(self) -> int | None: ...
    @property
    def base(self) -> int | None: ...


class Place(Protocol):
    """Where such a text is kept: whose the current one is."""

    @property
    def edit(self) -> int: ...
    @property
    def writer(self) -> str | None: ...
    @property
    def number(self) -> int | None: ...


def follows(new: Sent, place: Place) -> bool:
    """Whether its writer wrote the current text too."""
    return new.writer is not None and new.writer == place.writer


def is_late(new: Sent, place: Place) -> bool:
    """Whether its writer wrote a later text already."""
    if not follows(new, place):
        return False
    assert new.number is not None and place.number is not None  # a writer counts its texts
    return new.number <= place.number


def goes_over(new: Sent, place: Place) -> bool:
    """Whether its writer knows the current text: he wrote it, or made the new one from it."""
    return follows(new, place) or new.base == place.edit


@dataclass(frozen=True, kw_only=True)
class Writing(Params):
    """What a text that is written says of where it comes from (see the module)."""

    base: int | None = field(
        default=None,
        metadata={
            "help": "The `edit` the text was made from, as the answer to the last one gave it: a "
            "text that was written since then is not replaced (DRAFT_STALE)."
        },
    )
    writer: str | None = field(
        default=None,
        metadata={"help": "A name the page or program that writes gives itself, new each time."},
    )
    number: int | None = field(
        default=None,
        metadata={
            "help": "Which of its writer's texts this is, each one higher than the last: one "
            "that comes late changes nothing."
        },
    )

    def __post_init__(self) -> None:
        if (self.writer is None) != (self.number is None):
            raise _invalid(
                "`writer` and `number` go together",
                "Pass both, or neither: number counts the writer's own texts.",
            )
        if self.writer is not None and (
            not 0 < len(self.writer) <= 100 or looks_secret(self.writer)  # it is kept in the clear
        ):
            raise _invalid(
                "`writer` must be 1-100 characters that hold no password or token",
                "Pass a random id, a UUID say.",
            )
        if self.number is not None and not 0 <= self.number <= NUMBER_MAX:
            raise _invalid(
                f"`number` must be 0 to {NUMBER_MAX}",
                "Count the writer's own texts: 1, 2, 3.",
            )


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)
