"""The levels that a window can save to, and the one that it begins in: the level last worked in
(`toft.core.tenant.worked_in`)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from toft.capture.words import Why, label_of
from toft.core.errors import HandlerError
from toft.core.personal import PERSONAL
from toft.core.tenant import (
    TENANT_VARIABLE,
    default_tenant,
    last_worked,
    locked_out,
    locked_tenant,
    read_tenants,
    tenant_not_found,
)

# each level's colour in the console's light look (`console/src/colours.css`), by a tenant's
# `colour`. The window is light, whatever the system is: `test_words.py` holds the two together.
INKS = {
    "blue": "#175cf7", "brown": "#7a4200", "teal": "#0d4f47", "pink": "#b0108f",
    "olive": "#786900", "wine": "#520716", "navy": "#161b48", "slate": "#54586a",
    PERSONAL: "#6b4fc0",
}  # fmt: skip
INK = "#1d1f22"  # of a colour that only a later toft has


@dataclass(frozen=True)
class Level:
    name: str
    number: int  # Alt and it picks the level, up to 9
    ink: str
    archived: bool = False

    @property
    def label(self) -> str:
        return label_of(self.name)


def levels_of(home: Path) -> list[Level]:
    """Every level of the home, by its number; only the one that TOFT_TENANT names, when it does."""
    held = locked_tenant()
    return sorted(
        (
            Level(
                one.name,
                one.number,
                INKS.get(PERSONAL if one.name == PERSONAL else one.colour or "", INK),
                one.archived,
            )
            for one in read_tenants(home)
            if held in (None, one.name)
        ),
        key=lambda one: one.number,
    )


def first_level(home: Path, levels: Sequence[Level], asked: str | None = None) -> Level:
    """The level a window begins in: the one that was `asked` for, else the one last worked in, of
    those that are not archived. With no such note it is the only employer tenant, as for any
    command; else Personal, which is no employer's. Raises HandlerError when there is none."""
    by_name = {one.name: one for one in levels}
    if asked is None:
        asked = locked_tenant()
    elif (held := locked_tenant()) is not None and asked != held:
        raise locked_out(held, f"{TENANT_VARIABLE} is set: leave --tenant out.")
    if asked is not None:
        if (level := by_name.get(asked)) is None:
            raise tenant_not_found(asked, list(by_name))
        return level
    active = [one for one in levels if not one.archived]
    if not active:
        raise tenant_not_found("", [])
    only = default_tenant(read_tenants(home))
    for name in (*last_worked(home), only, PERSONAL):
        if (level := by_name.get(name or "")) is not None and not level.archived:
            return level
    return active[0]


def why(exc: HandlerError) -> Why:
    return Why(exc.code, exc.message, exc.hint or "")


def archived(level: Level, instead: Level | None) -> Why:
    """The refusal of an archived level: where the text goes `instead`."""
    goes = f", and goes to {instead.label} now" if instead is not None else ""
    return Why(
        "TENANT_ARCHIVED",
        f"{level.label} is archived: nothing in it can be changed",
        f"Pick another level. Your text stays{goes}.",
    )
