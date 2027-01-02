"""The one way from a call at one level into another: promote's copies reach personal through it,
and the global view asks every level how much it holds.

A tenant is sealed: a Dispatcher runs for one level, and a handler's child calls run on it. The
tenants module alone works across levels, and `HandlerContext.at_level` is how: operations run in a
session of the other level's own (`TenantGateway`, which the session gives its Dispatcher), open
for as long as the handler's `with`. Each operation meets every refusal of that level and is
recorded in its history as a call of the owner's, with nothing of where it came from; in the
caller's history it is a child of the call that made it. A dry run there is in neither. The gateway
opens no catalog, and knows no operation by name.

Asking how much a level holds (`tally`) is a way of its own, and narrower: only from no level, the
tenant commands' own; it names no operation, as every module's tally is asked and nothing else; and
nothing there is written, its history included.

And so is asking whether another level has a thing (`elsewhere`), which a parcel that is taken in
needs, as no thing goes from one tenant into another (the design, "Parcels"). Whoever asks gives the
ids, and learns which of them are in some other level: never in which, nor what they are."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory, HandlerError

if TYPE_CHECKING:
    from toft.dispatch.tally import Told

GATEWAY_MODULE = "tenant"  # the tenants module: the one that works across levels


# runs an operation at the other level: its name, its value and its params. A failure is in the
# result
type RunThere = Callable[[str, Any, Mapping[str, Any]], ExecutionResult]


@dataclass(frozen=True)
class Elsewhere:
    """Which of the ids asked for some other level has, and how many levels could not say."""

    ids: frozenset[str]
    unread: int


class TenantGateway(Protocol):
    """What runs operations at another level."""

    def open(self, level: str, *, dry_run: bool = False) -> AbstractContextManager[RunThere]:
        """A session of `level`'s own, for the length of the `with`; with `dry_run` one that keeps
        no history. Raises when the level this gateway was given at may not reach `level`."""
        ...

    def tally(self, level: str, params: Mapping[str, Any]) -> list[Told]:
        """What each module tells of `level` (`ModuleSpec.tally`), with `TallyParams` of these. A
        level that can't be read at all raises, one module's failure is in its result."""
        ...

    def elsewhere(self, ids: Sequence[str]) -> Elsewhere:
        """Which of these ids a level has that is not the one this gateway was given at."""
        ...


def gateway_owned(module: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "GATEWAY_OWNED",
        f"module {module!r} cannot run an operation at another level",
        "Only a call of the tenants module reaches another level (toft tenant promote); dispatch "
        "at your own with self.context.dispatch(operation, ...).",
    )


def no_dry_run(operation: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INTERNAL,
        "NO_DRY_RUN",
        f"{operation} has no dry run, so it can't only be asked",
        "Give its params a `dry_run`, which refuses what the call refuses and keeps nothing.",
    )


def no_gateway() -> HandlerError:
    return HandlerError(
        ErrorCategory.INTERNAL,
        "NO_GATEWAY",
        "nothing here opens another level",
        "Run it in a session: the console's, toft.init()'s, or a toft command's.",
    )
