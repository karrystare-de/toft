"""What the parcel's operations share: which types a parcel can hold and who carries each, and how
a thing is shown."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from functools import cached_property
from itertools import groupby
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sizes import human_size
from toft.dispatch import Handler, HandlerContext
from toft.dispatch.carried import Carried


class ParcelHandler(Handler):
    module = "parcel"

    @cached_property
    def carried(self) -> Mapping[str, Carried]:
        return carried(self.context)


def carried(context: HandlerContext) -> Mapping[str, Carried]:
    """How each type is carried that one of the modules here carries."""
    return {
        type_: how for spec in context.dispatcher.modules() for type_, how in spec.carried.items()
    }


def calls[T](things: Iterable[T], operation: Callable[[T], str]) -> Iterator[tuple[str, list[T]]]:
    """The things in their order, in runs that one operation does in one call."""
    for name, some in groupby(things, operation):
        yield name, list(some)


def sized(bytes_: int) -> dict[str, Any]:
    return {"bytes": bytes_, "size": human_size(bytes_)}


def a_thing(type_: str) -> str:
    """A type in a sentence: a task, an initiative, a library file."""
    said = type_.replace("_", " ")
    return f"{'an' if said[0] in 'aeiou' else 'a'} {said}"


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)
