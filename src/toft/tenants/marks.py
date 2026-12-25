"""What tells a tenant from the others at a glance: its number, which it keeps for good (Alt and
the number opens it in the console), and its colour, which its owner can change. Both are given as
the tenant is made (`TenantCatalog.add`), and are columns of its row.

**A backup of the tenant has a copy of both** beside its settings (`copied`), so that a level put
back in another TOFT_HOME is the one its owner knows. A restore takes nothing from another tenant
for it (`put_back`): a number or colour that another one has by then stays with that one."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PERSONAL
from toft.core.tenant import (
    TENANT_VARIABLE,
    TenantCatalog,
    TenantColour,
    TenantRecord,
    locked_out,
    locked_tenant,
)
from toft.tenants.service import Report, find, opened, reachable, report_of

MARKS = NUMBER, COLOUR = "number", "colour"  # in a copy, beside the settings: none is named so
_A_NUMBER = re.compile(r"[2-9]|[1-9][0-9]{1,5}")  # 1 is personal's


def set_colour(home: Path, name: str, colour: TenantColour, swap_with: str | None = None) -> Report:
    """Give tenant `name` the colour. A tenant that has it, an archived one too, gets the one
    `name` had, in the same transaction: so no more tenants are alike than before. When several
    have it (there are more tenants than colours), that is the first active one, or `swap_with`."""
    reachable(name)
    if name == PERSONAL:
        raise _personal_has_its_colour()
    with opened(home, name) as catalog, catalog.changing():
        was = find(catalog, name)
        have = [r for r in catalog.records() if r.colour is colour and r.name != name]
        other = None
        if was.colour is not colour:
            other = _to_swap_with(name, colour, have, swap_with)
            catalog.set_colour(name, colour)
            if other is not None and was.colour is not None:
                catalog.set_colour(other, was.colour)
        return {
            **report_of(home, find(catalog, name)),
            "was": was.colour and was.colour.value,
            "swapped_with": other,
            "changed": was.colour is not colour,
        }


def _to_swap_with(
    name: str, colour: TenantColour, have: list[TenantRecord], named: str | None
) -> str | None:
    """Which of the tenants that `have` the colour `name` swaps with; None when nobody has it.
    A process that `TOFT_TENANT` holds to `name` changes no other tenant."""
    if have and (locked := locked_tenant()):
        raise locked_out(
            locked,
            f"Another tenant has {colour}, and the two would swap: unset {TENANT_VARIABLE} to do "
            "that, or pick another colour.",
        )
    if named is not None:
        if named not in [r.name for r in have]:
            raise _not_there(colour, [r.name for r in have], name)
        return named
    first = sorted(have, key=lambda r: (r.archived, r.number))
    return first[0].name if first else None


# -- a copy for a backup, and back -----------------------------------------------------------------


def copied(record: TenantRecord) -> dict[str, list[str]]:
    """The tenant's number and colour, each as a list of texts, as a setting is; none of personal's,
    which are the same everywhere."""
    if record.colour is None:
        return {}
    return {NUMBER: [str(record.number)], COLOUR: [record.colour.value]}


def read_copy(held: Mapping[str, Sequence[str]]) -> tuple[int | None, TenantColour | None]:
    """The number and colour in a copy, None each when it has none (an older toft made it);
    ValueError for what is neither."""
    (number,), (colour,) = held.get(NUMBER, [None]), held.get(COLOUR, [None])
    if number is not None and not _A_NUMBER.fullmatch(number):
        raise ValueError("no number of a tenant")
    return number and int(number), colour and TenantColour(colour)


def put_back(
    catalog: TenantCatalog,
    name: str,
    number: int | None,
    colour: TenantColour | None,
    *,
    dry_run: bool,
) -> tuple[Issue, ...]:
    """Give tenant `name` the number and colour of its backup, each unless another tenant has it:
    what was kept instead. With `dry_run`, only say so."""
    if name == PERSONAL:
        return ()
    kept: list[Issue] = []
    mine, others = find(catalog, name), [r for r in catalog.records() if r.name != name]
    if number is not None and number != mine.number:
        if number in [r.number for r in others]:
            kept.append(_number_kept(name, mine.number, number))
        elif not dry_run:
            catalog.set_number(name, number)
    if colour is not None and mine.colour is not None and colour is not mine.colour:
        if colour in [r.colour for r in others]:
            kept.append(_colour_kept(name, mine.colour, colour))
        elif not dry_run:
            catalog.set_colour(name, colour)
    return tuple(kept)


def _number_kept(name: str, mine: int, its: int) -> Issue:
    return Issue(
        "NUMBER_KEPT",
        f"{name} keeps its number {mine}: another tenant has {its}, which it had in the backup",
        "A number is a tenant's for good, so toft takes it from none. In the console Ctrl+K "
        "finds every level by its name.",
    )


def _colour_kept(name: str, mine: TenantColour, its: TenantColour) -> Issue:
    return Issue(
        "COLOUR_KEPT",
        f"{name} stays {mine}: another tenant has {its}, which it had in the backup",
        f"To swap the two: toft tenant set-colour {name} {its}",
    )


def _personal_has_its_colour() -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "PERSONAL_HAS_ITS_COLOUR",
        f"{PERSONAL} keeps its own colour",
        f"No tenant can have that one, so {PERSONAL} is never taken for a tenant. Change an "
        "employer tenant's colour instead (toft tenant list shows them).",
    )


def _not_there(colour: TenantColour, have: list[str], name: str) -> HandlerError:
    """COLOUR_NOT_THERE. `swap_with` may be anything that was typed, so it is not repeated."""
    who = f"These have it: {', '.join(have)}. " if have else "No other tenant has it. "
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "COLOUR_NOT_THERE",
        f"the tenant to swap with does not have {colour}",
        f"{who}Leave the tenant out and toft picks it: toft tenant set-colour {name} {colour}",
    )
