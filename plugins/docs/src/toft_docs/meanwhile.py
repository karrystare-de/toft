"""What toft itself changes in a document's text while somebody may be typing in it: the names of a
rename (`toft_docs.renaming`), and the lines carried over into a daily log (`toft_docs.carrying`),
or an entry of it (`toft_docs.entries`), or out of it again; and an open question that was ticked in
the Review queue (`toft_docs.reviewing`).

None is a stranger's text, so nobody is asked about it: a text that was made before one gets the
same change as it is written (`toft_docs.writing`)."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass

from toft.core.mentions import reworded
from toft_docs.catalog import CarriedRow, DocsCatalog
from toft_docs.checklist import (
    Taken,
    is_entry,
    put_entry,
    put_missing,
    take_entry_out,
    take_out,
    tick_too,
    without_tick,
)
from toft_docs.templates_catalog import TickRow


@dataclass(frozen=True)
class Change:
    """One change toft made in a text, by the `edit` that did it, and how to make it in another."""

    edit: int
    to: Callable[[str], str]
    renames: bool


def changes_since(cat: DocsCatalog, id_: str, base: int) -> list[Change]:
    """The changes that toft made in a document's text after its edit `base`, one for each edit
    they made, in order."""
    made = [
        Change(one.edit or 0, lambda text, one=one: reworded(text, one.targets), True)
        for one in cat.renamed_since(id_, base)
    ]
    carried = cat.carried_since(id_, base)
    undone = _undone(carried)
    for row in carried:
        # one that was taken back since then, and its undo, are nothing to a text from before both
        of = None if {row.run_id, row.undoes} & undone else row
        made.append(
            Change(
                row.edit, lambda text, of=of: text if of is None else _again(cat, of, text), False
            )
        )
    ticked = cat.ticks_since(id_, base)
    undone = _undone(ticked)
    for tick in ticked:
        of = None if {tick.run_id, tick.undoes} & undone else tick
        made.append(Change(tick.edit, lambda text, of=of: _ticked(of, text), False))
    return sorted(made, key=lambda change: change.edit)


def _ticked(tick: TickRow | None, text: str) -> str:
    """Another text with that question ticked too, or unticked; as it is when it has none such."""
    if tick is None:
        return text
    change = tick_too if tick.undoes is None else without_tick
    return change(text, tick.question) or text


def _undone(carried: Collection[CarriedRow | TickRow]) -> set[str | None]:
    """The runs of these that others of them undid."""
    return {row.undoes for row in carried} & {row.run_id for row in carried}


def put_since(cat: DocsCatalog, id_: str, edit: int) -> list[str]:
    """The lines that were put into a document after its `edit`, and are not taken out again."""
    carried = cat.carried_since(id_, edit)
    undone = _undone(carried)
    return [
        added
        for row in carried
        if row.undoes is None and row.run_id not in undone
        if not is_entry(added := added_by(cat, row))
    ]


def _again(cat: DocsCatalog, row: CarriedRow, text: str) -> str:
    """Another text with the lines of `row` put in too, or taken out."""
    if row.undoes is not None:
        return taken_out(cat, row, text).text
    if is_entry(added := added_by(cat, row)):  # a text from before it can't have it
        return put_entry(text, entry_of(added)).text
    return put_missing(text, added)


def taken_out(cat: DocsCatalog, row: CarriedRow, text: str) -> Taken:
    """A text of the document without the lines that `row` says were put into it. What a rename
    changed in them since is toft's own, and doesn't keep them there."""
    since = row.edit
    if row.undoes is not None and (put := cat.carried_run(row.undoes)) is not None:
        since = put.edit
    titles = [
        one.targets
        for one in cat.renamed_since(row.document_id, since)
        if row.undoes is None or (one.edit or 0) < row.edit
    ]

    def renamed(was: str) -> str:
        for targets in titles:
            was = reworded(was, targets)
        return was

    out = take_entry_out if is_entry(added_by(cat, row)) else take_out
    return out(text, with_lines(cat, row), row.at, row.length, renamed if titles else None)


def added_by(cat: DocsCatalog, row: CarriedRow) -> str:
    """What was put into the document."""
    return with_lines(cat, row)[row.at : row.at + row.length]


def entry_of(added: str) -> str:
    """The entry in what was put into a text for it, which may begin the log too."""
    lines = added.splitlines()
    first = next(n for n, line in enumerate(lines) if line.startswith("- "))
    return "\n".join(lines[first:]).rstrip("\n")


def with_lines(cat: DocsCatalog, row: CarriedRow) -> str:
    """The text as it was once the lines were put into it: `row.at` is where."""
    return cat.text(row.document_id, row.version) or ""
