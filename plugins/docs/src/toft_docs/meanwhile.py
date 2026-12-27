"""What toft itself changes in a document's text while somebody may be typing in it: the names of a
rename (`toft_docs.renaming`), and the lines carried over into a daily log (`toft_docs.carrying`),
an entry of it (`toft_docs.entries`) or a tick in it (`toft_docs.day_lines`), or out of it again; an
open question that was ticked in the Review queue (`toft_docs.reviewing`); the link behind a line
that became a task (`toft_docs.line_tasks`); and a title in plain words that was made a link
(`toft_docs.unlinked`).

None is a stranger's text, so nobody is asked about it: a text that was made before one gets the
same change as it is written (`toft_docs.writing`)."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass

from toft.core.mentions import reworded
from toft_docs.catalog import CarriedRow, DocsCatalog
from toft_docs.checklist import (
    Taken,
    are_lines,
    is_behind,
    is_entry,
    is_tick,
    put_behind,
    put_entry,
    put_missing,
    take_entry_out,
    take_from_behind,
    take_out,
    tick_all_too,
    tick_too,
    untick,
    untick_all,
)
from toft_docs.plain_words import is_link, link_too, unlink
from toft_docs.templates_catalog import TickRow


@dataclass(frozen=True)
class Change:
    """One change toft made in a text, by the `edit` that did it, and how to make it in another.
    `link`: the one that it put behind a line, which another text may have no such line for."""

    edit: int
    to: Callable[[str], str]
    renames: bool
    link: str | None = None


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
        added = "" if of is None or of.undoes is not None else added_by(cat, of)
        made.append(
            Change(
                row.edit, lambda text, of=of: text if of is None else _again(cat, of, text), False,
                link=added.strip() if is_behind(added) else None,
            )
        )  # fmt: skip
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
    if tick.undoes is None:
        return tick_all_too(text, tick.question)
    return untick_all(text, tick.question) or text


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
        if are_lines(added := added_by(cat, row))
    ]


def _again(cat: DocsCatalog, row: CarriedRow, text: str) -> str:
    """Another text with the lines of `row` put in too, its line ticked, its link put behind the
    line or made of the words; or that taken back."""
    if row.undoes is not None:
        return taken_out(cat, row, text).text
    if is_tick(added := added_by(cat, row)):
        return tick_too(text, with_lines(cat, row), row.at)
    if is_link(added):
        return link_too(text, with_lines(cat, row), row.at, row.length)
    if is_behind(added):
        was = with_lines(cat, row)
        put = put_behind(text, was[: row.at] + was[row.at + row.length :], row.at, added)
        return text if put is None else put.text
    if is_entry(added):  # a text from before it can't have it
        return put_entry(text, entry_of(added)).text
    return put_missing(text, added)


def taken_out(cat: DocsCatalog, row: CarriedRow, text: str) -> Taken:
    """A text of the document without the lines, the tick or the link that `row` says were put into
    it. What a rename changed in them since is toft's own, and doesn't keep them there."""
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

    was, added, since_then = with_lines(cat, row), added_by(cat, row), renamed if titles else None
    if is_tick(added):
        return untick(text, was, row.at, since_then)
    if is_link(added):
        return unlink(text, was, row.at, row.length, since_then)
    out = take_from_behind if is_behind(added) else take_entry_out if is_entry(added) else take_out
    return out(text, was, row.at, row.length, since_then)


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
