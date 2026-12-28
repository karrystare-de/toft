"""What tells a tenant from the others at a glance: its number, which it keeps for good (Alt and
the number opens it in the console), and its colour, which its owner can change. Both are given as
the tenant is made (`TenantCatalog.add`), and are columns of its row.

**A backup of the tenant says both** in its manifest (`copied`), so that a level put back in
another TOFT_HOME is the one its owner knows. They are no settings: an older toft that restores the
backup would take them for such. A restore takes nothing from another tenant for it (`put_back`): a
number or colour that another one has by then stays with that one."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PERSONAL
from toft.core.tenant import (
    PERSONAL_NUMBER,
    TENANT_VARIABLE,
    TenantCatalog,
    TenantColour,
    TenantRecord,
    locked_out,
    locked_tenant,
    tenant_not_found,
)
from toft.tenants.service import Report, find, opened, reachable, report_of

NUMBERS = range(PERSONAL_NUMBER + 1, 1_000_000)  # what a backup may say that a tenant's is
LAST_KEY = 9  # Alt and the number opens a level in the console, as long as it is one digit


def set_colour(
    home: Path, name: str, colour: TenantColour, *, swap_with: str | None, dry_run: bool
) -> Report:
    """Give tenant `name` the colour, or with `dry_run` only say what that would change. A tenant
    that has it, an archived one too, gets the one `name` had, in the same transaction: so no more
    tenants are alike than before. When several have it (there are more tenants than colours),
    that is the first active one, or `swap_with`."""
    reachable(name)
    if name == PERSONAL:
        raise _personal_has_its_colour()
    with (
        opened(home, name) as catalog,
        catalog.transaction() if dry_run else catalog.changing(),
    ):
        was = find(catalog, name)
        records = catalog.records()
        have = [r for r in records if r.colour == colour and r.name != name]
        names = [r.name for r in records]
        # held to one tenant, it says nothing of which others there are
        if swap_with is not None and swap_with not in names and not locked_tenant():
            raise tenant_not_found(swap_with, names)
        other = None if was.colour == colour else _to_swap_with(name, colour, have, swap_with)
        if was.colour != colour and not dry_run:
            catalog.set_colour(name, colour)
            if other is not None and was.colour is not None:
                catalog.set_colour(other, was.colour)
    return {
        **report_of(home, dataclasses.replace(was, colour=colour.value)),
        "was": was.colour,
        "swapped_with": other,
        "changed": was.colour != colour,
        "dry_run": dry_run,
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
            raise _not_there(colour, bool(have), name)
        return named
    first = sorted(have, key=lambda r: (r.archived, r.number))
    return first[0].name if first else None


# -- a copy for a backup, and back -----------------------------------------------------------------


def copied(record: TenantRecord) -> Report:
    """The tenant's number and colour; none of personal's, which are the same everywhere."""
    if record.name == PERSONAL:
        return {"number": None, "colour": None}
    return {"number": record.number, "colour": record.colour}


def put_back(
    catalog: TenantCatalog, name: str, number: int | None, colour: str | None, *, dry_run: bool
) -> tuple[Issue, ...]:
    """Give tenant `name` the number and colour of its backup, each unless another tenant has it
    or no tenant can: what changes, and what stays its own instead. None: the backup has none, as
    an older toft made it. With `dry_run`, only say so."""
    if name == PERSONAL:
        return ()
    said: list[Issue] = []
    mine, others = find(catalog, name), [r for r in catalog.records() if r.name != name]
    if number is not None and number != mine.number:
        if number not in NUMBERS:
            said.append(
                _number_kept(name, mine.number, "what the backup has is no tenant's number")
            )
        elif number in [r.number for r in others]:
            said.append(_number_kept(name, mine.number, _anothers(number)))
        else:
            said.append(_number_changes(name, mine.number, number, dry_run))
            if not dry_run:
                catalog.set_number(name, number)
    if colour is not None and colour != mine.colour:
        if colour not in list(TenantColour):
            why, fix = "this toft does not know the backup's", "A newer toft may have made it"
            said.append(_colour_kept(name, mine.colour, why, f"{fix}. To pick one", "COLOUR"))
        elif colour in [r.colour for r in others]:
            said.append(
                _colour_kept(name, mine.colour, _anothers(colour), "To swap the two", colour)
            )
        else:
            said.append(_colour_changes(name, mine.colour, colour, dry_run))
            if not dry_run:
                catalog.set_colour(name, colour)
    return tuple(said)


def _anothers(mark: int | str) -> str:
    return f"another tenant has {mark}, which it had in the backup"


def _number_changes(name: str, was: int, now: int, dry_run: bool) -> Issue:
    key = f"Alt+{now} opens it" if now <= LAST_KEY else "no key opens it, and Ctrl+K finds it"
    return Issue(
        "NUMBER_CHANGED",
        f"{name} {'would have' if dry_run else 'has'} the number {now} again that it had in the "
        f"backup, in place of {was}",
        f"In the console {key} from then on.",
    )


def _colour_changes(name: str, was: str | None, now: str, dry_run: bool) -> Issue:
    return Issue(
        "COLOUR_CHANGED",
        f"{name} {'would be' if dry_run else 'is'} {now} again as in the backup, in place of {was}",
        f"To have {was} back after it: toft tenant set-colour {name} {was}",
    )


def _number_kept(name: str, mine: int, why: str) -> Issue:
    return Issue(
        "NUMBER_KEPT",
        f"{name} keeps its number {mine}: {why}",
        "A number is a tenant's for good, so toft takes it from none. In the console Ctrl+K "
        "finds every level by its name.",
    )


def _colour_kept(name: str, mine: str | None, why: str, fix: str, wanted: str) -> Issue:
    return Issue(
        "COLOUR_KEPT",
        f"{name} stays {mine}: {why}",
        f"{fix}: toft tenant set-colour {name} {wanted}",
    )


def _personal_has_its_colour() -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "PERSONAL_HAS_ITS_COLOUR",
        f"{PERSONAL} keeps its own colour",
        f"No tenant can have that one, so {PERSONAL} is never taken for a tenant. Change an "
        "employer tenant's colour instead (toft tenant list shows them).",
    )


def _not_there(colour: TenantColour, somebody: bool, name: str) -> HandlerError:
    """COLOUR_NOT_THERE. Its text stands in `name`'s history, so it names nobody who has the
    colour; nor whom it was asked to swap with, which may be anything that was typed."""
    who = "toft tenant list shows who has it" if somebody else "No other tenant has it"
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "COLOUR_NOT_THERE",
        f"the tenant to swap with does not have {colour}",
        f"{who}. Leave the tenant out and toft picks it: toft tenant set-colour {name} {colour}",
    )
