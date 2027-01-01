"""What is pinned in a level, as it is changed: at most 12, things and pages of the console alike
(`toft.artifacts.pages` says what each is, and gives the list), in their owner's order.

What is in the trash keeps its row and takes no place: who counts from 1 counts those in sight."""

from __future__ import annotations

from dataclasses import replace

from toft.artifacts.addresses import Address
from toft.artifacts.base import Report
from toft.artifacts.catalog import ArtifactCatalog, PageRow
from toft.artifacts.fields import Naming, invalid
from toft.artifacts.levels import Levels
from toft.artifacts.pages import LIST, Kept, Look, artifact_at
from toft.artifacts.whereabouts import Asked, refuse_not_there
from toft.core.descriptions import one_line
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.personal import own_part
from toft.dispatch import HandlerContext

PINS_MOST = 12  # that are in sight: what is in the trash takes no place
PIN_NAME_MAX = 60  # characters of a pin's own name: it stands in a menu
NEW = 0  # the place of a pin that has none yet


class Pins:
    """The pins of a level, to be changed. Each change is one transaction, so two at once lose
    nothing."""

    def __init__(self, context: HandlerContext, levels: Levels, cat: ArtifactCatalog) -> None:
        self._context, self._levels, self._cat = context, levels, cat
        rows = cat.pages("pin")
        self._look = Look(context, levels, rows)
        self._away = {row.key for row in rows if self._look.line(row) is None}

    def add(self, one: Kept, place: int | None, name: str | None, dry_run: bool) -> Report:
        """Pin it, last or at its `place`; one that is pinned stays as it is."""
        name = own_name(name, one.type)
        if one.found is not None and self._cat.pin(one.key) is None:
            refuse_not_there(one.found, Asked(self._context, [one.found]).told(one.found)[0])
        with self._cat.transaction():
            rows = self._cat.pages("pin")
            there = [row.key for row in self._in_sight(rows)]
            if self._cat.pin(one.key) is not None:
                number = there.index(one.key) + 1 if one.key in there else None
            elif len(there) >= PINS_MOST:
                raise full()
            else:
                number = self._put(rows, one.row("pin", place=NEW, name=name), place, dry_run)
        return {**one.told(), "place": number}

    def move(self, key: str, place: int, dry_run: bool) -> Report:
        with self._cat.transaction():
            row = self._row(key)
            number = self._put(self._cat.pages("pin"), row, place, dry_run)
        return {**self._told(row), "place": number}

    def rename(self, key: str, name: str | None, dry_run: bool) -> Report:
        """Give it a name of its own; with none it is called by its page and its filter again."""
        with self._cat.transaction():
            row = self._row(key)
            if row.type != LIST:
                raise no_own_name()
            own = own_name(name, row.type)
            if not dry_run:
                self._cat.change_page(row.id, name=own)
        return {**self._told(replace(row, name=own)), "own_name": own}

    def take_off(self, key: str, dry_run: bool) -> Report:
        with self._cat.transaction():
            row = self._row(key)
            if not dry_run:
                self._cat.drop_page(row.id)
        return self._told(row)

    def key(self, id_: str | None, page: str | None) -> str:
        """What tells the pin of an artifact or of a page from the others, its thing gone or not."""
        if id_ is not None:
            return id_ if self._cat.pin(id_) else self._levels.resolve(id_).ref
        address = Address.read(str(page))
        for own in (address.text, str(address.name)):
            if self._cat.pin(own) is not None:
                return own
        found = artifact_at(self._levels, address) if address.thing is not None else None
        return address.text if found is None else found.ref

    def _row(self, key: str) -> PageRow:
        row = self._cat.pin(key)
        if row is None:
            found = self._levels.find(key) if is_id(own_part(key)) else None
            said = Naming(
                ErrorCategory.NOT_FOUND, "VIEW_NOT_FOUND",
                f"{'that page' if found is None else found.label} is not pinned",
                "See what is: toft artifacts views",
            )  # fmt: skip
            raise said if found is None else said.of(found.called)
        return row

    def _told(self, row: PageRow) -> Report:
        return {"id" if row.page is None else "page": row.key, "name": self._look.name(row)}

    def _in_sight(self, rows: list[PageRow]) -> list[PageRow]:
        return [row for row in rows if row.key not in self._away]

    def _put(self, rows: list[PageRow], row: PageRow, place: int | None, dry_run: bool) -> int:
        """Put `row` at `place` among those in sight, or last; gives its place there. What is in the
        trash keeps the one before it, and comes back beside that."""
        rest = [one for one in rows if one.key != row.key]
        there = self._in_sight(rest)
        number = min(place or len(there) + 1, len(there) + 1)
        at = rest.index(there[number - 1]) if number <= len(there) else len(rest)
        for n, one in enumerate([*rest[:at], row, *rest[at:]], 1):
            if dry_run or one.place == n:
                continue
            if one.place == NEW:
                self._cat.add_page(replace(one, place=n))
            else:
                self._cat.change_page(one.id, place=n)
        return number


def own_name(name: str | None, type_: str) -> str | None:
    """A pin's own name, as it is kept: only that of a list with a filter has one."""
    if name is None or not name.strip():
        return None
    if type_ != LIST:
        raise no_own_name()
    return one_line(name, "name", PIN_NAME_MAX)


def no_own_name() -> HandlerError:
    return invalid(
        "only the pin of a list with a filter takes a name of its own",
        "Any other has the name of its page or its thing, and follows when that is renamed.",
    )


def full() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT, "PINS_FULL",
        f"at most {PINS_MOST} can be pinned, and more is no shortcut",
        "Take one off first: toft artifacts views unpin --id ID, or --page PAGE. All of them: "
        "toft artifacts views",
    )  # fmt: skip
