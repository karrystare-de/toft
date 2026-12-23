"""What toft itself changes in a document's text while somebody may be typing in it: the names of a
rename (`toft_docs.renaming`), and the lines carried over into a daily log, or out of it again
(`toft_docs.carrying`).

Neither is a stranger's text, so nobody is asked about it: a text that was made before one gets the
same change as it is written (`toft_docs.writing`)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from toft.core.mentions import reworded
from toft_docs.catalog import CarriedRow, DocsCatalog
from toft_docs.checklist import chunks_of, put_in, take_out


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
    undone = {row.undoes for row in carried} & {row.run_id for row in carried}
    for row in carried:
        # one that was taken back since then, and its undo, are nothing to a text from before both
        of = None if {row.run_id, row.undoes} & undone else row
        made.append(
            Change(
                row.edit, lambda text, of=of: text if of is None else _again(cat, of, text), False
            )
        )
    return sorted(made, key=lambda change: change.edit)


def _again(cat: DocsCatalog, row: CarriedRow, text: str) -> str:
    """Another text with the lines of `row` put in too, or taken out."""
    lines = lines_of(cat, row)
    if row.undoes is not None:
        return take_out(text, row.at, lines)[0]
    return put_in(text, chunks_of(lines)).text


def lines_of(cat: DocsCatalog, row: CarriedRow) -> str:
    """What was put into the text (`Put.added`), as the version that was made of it has it."""
    text = cat.text(row.document_id, row.version) or ""
    return text[row.at : row.at + row.length]
