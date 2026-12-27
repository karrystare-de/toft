"""Writing a document's text: its draft, and the version cut from it.

**Nothing typed is lost, and nothing replaced unnoticed.** A caller that writes says where its text
comes from, by the rule of `toft.dispatch.writing`: what it was made from (`base`, the document's
`edit` it last saw), who writes (`writer`) and which of its own texts this is (`number`). One that
is late is dropped, and the answer says so (`kept`: whether the document has exactly that text). One
that is made from another text than the current one, and not the same as it, is refused as
DRAFT_STALE, and nothing changes. Someone else wrote meanwhile: a page shows both.

One more change is no stranger's: toft's own, a rename's other name in the links of a text, or the
lines carried over into a daily log (`toft_docs.meanwhile`), whoever is writing in it. A text made
before one gets the same change as it is written, and the answer has it as it is kept then (`text`).

A cut takes the current text as it is when it is made, so a draft that arrives at the same moment is
in that version or in the draft after it, whole."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.diff import text_diff
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.mentions import renames, reworded
from toft.dispatch.writing import follows, goes_over, is_late
from toft_docs import clock
from toft_docs.catalog import (
    Current,
    DocsCatalog,
    DocumentRow,
    Names,
    Renaming,
    VersionRow,
    names_in,
    size,
)
from toft_docs.documents import Document, trashed_error
from toft_docs.meanwhile import changes_since
from toft_docs.params import invalid

NAME_MAX = 100
VERSION = {  # what a line of `docs.versions`, and a save's report, say of a version
    "version": int,
    "name": str,
    "saved_at": str,
    "bytes": int,
    "added": int,
    "removed": int,
}
TRIES = 3  # times a cut looks at its texts before it does so with the catalog locked


@dataclass(frozen=True, kw_only=True)
class Text:
    """A text to write, and where it comes from (all None: a person's own command, which
    writes over whatever is there; `write_version` keeps an unseen draft first)."""

    text: str
    base: int | None = None
    writer: str | None = None
    number: int | None = None

    @property
    def unconditional(self) -> bool:
        return self.base is None and self.writer is None


@dataclass(frozen=True)
class Written:
    """What a write did: whether the document has the text now, its row after it, and the text
    when it is another than the one given (toft changed something in it: `changes_since`), with
    whether that is only the name of what was `renamed`; and the links that toft put behind lines
    of the document meanwhile, and that the text is without: nobody can tell which line of it each
    belongs to (`unplaced`)."""

    kept: bool
    row: DocumentRow
    text: str | None = None
    renamed: bool = False
    unplaced: tuple[str, ...] = ()

    def report(self) -> dict[str, Any]:
        """What a page or a program that sent a text is told of it."""
        said = {} if self.text is None else {"text": self.text, "renamed": self.renamed}
        return said | ({"unplaced": list(self.unplaced)} if self.unplaced else {})

    @property
    def warnings(self) -> tuple[Issue, ...]:
        """What was not done, without a word of the text: run history keeps a warning."""
        if not self.unplaced:
            return ()
        many = len(self.unplaced)
        its = "a line became a task" if many == 1 else f"{many} lines became tasks"
        what = "its link is not in it" if many == 1 else "their links are not in it"
        return (
            Issue(
                "LINE_NOT_KNOWN",
                f"{its} since the text was made, and nobody can tell which it is in the text, so "
                f"{what}",
                "The report's `unplaced` has what to type behind the line. toft docs undo with "
                "the run that made the task takes that back.",
            ),
        )


@dataclass(frozen=True)
class Cut:
    """What a cut did: the version it kept, the document's last one after it (but for one kept
    aside, which is before that), whether it is a new one, the
    document's row, whether the text given was kept (None: none was given), the version an
    unseen draft was kept as first, the name the version had before, and what became of the text
    given (`Written.report`)."""

    version: VersionRow
    new: bool
    row: DocumentRow
    kept: bool | None = None
    draft_kept_as: int | None = None
    was_named: str | None = None
    wrote: Written | None = None


@dataclass(frozen=True)
class Looked:
    """What was read in the texts of a change before the catalog was locked, as a long one takes
    seconds: the lines added and removed from one to the next, by both, and what the links of each
    name."""

    changed: Mapping[tuple[str, str], tuple[int, int]]
    names: Mapping[str, Names]


def look_at(steps: Iterable[tuple[str, str]]) -> Looked:
    """`steps`: a text and the one that takes its place, for each version to be kept."""
    made = {(a, b) for a, b in steps if a != b}
    return Looked({both: _changed(*both) for both in made}, {b: names_in(b) for _, b in made})


def checked_text(text: str, most: int) -> str:
    """The text, exactly as given: TEXT_TOO_LARGE over `most` bytes, and INVALID_PARAMS for half
    of a surrogate pair, which no UTF-8 can hold."""
    try:
        length = size(text)
    except UnicodeEncodeError:
        raise invalid(
            "the text holds half of a character (a lone surrogate), which UTF-8 can't keep",
            "Pass the text as it was typed, not cut in the middle of an emoji.",
        ) from None
    if length > most:
        raise too_large(most)
    return text


def too_large(most: int) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "TEXT_TOO_LARGE",
        f"the text is over {most:,} bytes",
        "Split it into several documents, or raise the module's max_text_bytes: "
        "toft.init(docs=DocsConfig(max_text_bytes=...)).",
    )


def checked_name(name: str) -> str:
    """A version's name: one line of printable characters."""
    name = name.strip()
    if not 0 < len(name) <= NAME_MAX or not name.isprintable():
        raise invalid(
            f"a version's name is one line of 1-{NAME_MAX} characters",
            'Pass a short one: --name "before the review"',
        )
    return name


def found(cat: DocsCatalog, id_: str) -> DocumentRow:
    """The document to write, looked at again."""
    return to_write(cat.document(id_), id_)


def holding(cat: DocsCatalog, id_: str) -> Current:
    """The same, with the text it holds."""
    now = cat.current(id_)
    to_write(None if now is None else now.row, id_)
    assert now is not None  # else it was refused
    return now


def to_write(row: DocumentRow | None, id_: str) -> DocumentRow:
    if row is None:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "DOCUMENT_NOT_FOUND",
            "no document has that id",
            "Pass the `id` toft docs list or show gives (toft docs doctor finds one made only "
            "halfway).",
        )
    if row.trashed_at is not None:
        raise trashed_error(id_)
    return row


class CaughtUp:
    """A text to write, with what toft changed in the document since it was made done in it too
    (`changes_since`). That takes a while in a long one, so it is worked out once for each edit
    of the document, before the catalog is locked."""

    def __init__(self, cat: DocsCatalog, id_: str, new: Text) -> None:
        self._cat, self._id, self._new = cat, id_, new
        self._made: tuple[int, Text, bool, tuple[str, ...]] | None = None

    def is_known(self, row: DocumentRow) -> bool:
        new = self._new
        if new.base is None or new.base >= row.edit or is_late(new, row):
            return True  # nothing is to be done in it
        return self._made is not None and self._made[0] == row.edit

    def at(self, row: DocumentRow) -> tuple[Text, bool, tuple[str, ...]]:
        """The text to write in the document `row`, whether only names were changed in it, and
        what is `Written.unplaced`."""
        new, only_names, unplaced = self._new, True, list[str]()
        if new.base is None or new.base >= row.edit or is_late(new, row):
            return new, True, ()
        if self._made is None or self._made[0] != row.edit:
            since = changes_since(self._cat, self._id, new.base)
            if follows(new, row) or new.base + len(since) == row.edit:  # nothing else happened
                for change in since:
                    changed = change.to(new.text)
                    only_names = only_names and (change.renames or changed == new.text)
                    if change.link is not None and change.link not in changed:
                        unplaced.append(change.link)
                    new = replace(new, text=changed, base=row.edit)
            self._made = (row.edit, new, only_names, tuple(unplaced))
        return self._made[1:]


def write(cat: DocsCatalog, id_: str, new: Text, caught_up: CaughtUp | None = None) -> Written:
    """Make `new` the document's current text, by the rules above. Run it in a transaction."""
    now = holding(cat, id_)
    row, given = now.row, new.text
    mine = follows(new, row)
    if is_late(new, row):
        return Written(new.text == now.text, row)
    new, only_names, unplaced = (caught_up or CaughtUp(cat, id_, new)).at(row)
    same = new.text == now.text
    if not (same or new.unconditional or goes_over(new, row)):
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "DRAFT_STALE",
            "the document was changed since the text was made, so it was not written over",
            f"Nothing is lost: see what it holds now (toft docs show {id_}), put the two "
            f"together, and send that with --base {row.edit}.",
        )
    if same:
        if mine:  # its number counts, so an older one of its texts that comes later is late
            cat.written(id_, row.edit, new.writer, new.number)
    else:
        if new.text == cat.text(id_, row.latest):
            cat.drop_draft(id_)
        else:
            cat.put_draft(id_, new.text, stamp(clock.now()))
        cat.written(id_, row.edit + 1, new.writer, new.number)
    text = new.text if new.text != given else None
    return Written(True, found(cat, id_), text, text is not None and only_names, unplaced)


def draft(cat: DocsCatalog, id_: str, new: Text) -> Written:
    caught_up = CaughtUp(cat, id_, new)
    for tries in range(TRIES + 1):
        with cat.transaction():
            if tries == TRIES or caught_up.is_known(found(cat, id_)):
                return write(cat, id_, new, caught_up)
        caught_up.at(found(cat, id_))
    raise AssertionError("the last try always writes it")


def cut(cat: DocsCatalog, id_: str, new: Text | None, name: str | None) -> Cut:
    """Keep the document's current text (`new` first, when it is given) as a version, with
    `name`; or, when it is the last version's text, only name that one."""

    caught_up = None if new is None else CaughtUp(cat, id_, new)

    def texts(before: str, now: Current) -> Iterable[str]:
        if new is None or caught_up is None or is_late(new, now.row):
            return before, now.text
        text = caught_up.at(now.row)[0].text
        return (before, now.text, text) if new.unconditional else (before, text)

    return _looking(cat, id_, texts, lambda looked: _cut(cat, id_, new, name, looked, caught_up))


def aside(cat: DocsCatalog, id_: str, text: str, name: str | None) -> Cut:
    """Keep `text` as a version, with `name`, and then the document's own text as the last one: in
    one change, so it never has the other. One that is there already is not kept again."""

    def texts(before: str, now: Current) -> Iterable[str]:
        return before, now.text, text, now.text

    return _looking(cat, id_, texts, lambda looked: _aside(cat, id_, text, name, looked))


def renamed(cat: DocsCatalog, one: Renaming) -> int | None:
    """Change the names in the text `one` was looked at in (its `was_edit`): the renaming is done
    then. How many links were changed; None, and nothing is, when the text was written since."""
    links = 0

    def change(now: Current) -> str | None:
        nonlocal links
        links = renames(now.text, one.targets)
        return reworded(now.text, one.targets) if now.row.edit == one.was_edit else None

    def also(row: DocumentRow, _: bool) -> None:
        cat.renaming_is_done(one, row.edit)

    def is_left() -> bool:
        sql = "document_id = ? AND change = ? AND edit IS NULL"
        return bool(cat.renamings(sql, one.document_id, one.change))

    if revise(cat, one.document_id, change, also, unless=lambda: not is_left()) is not None:
        return links
    return None if is_left() else 0  # someone else did it just now


def revise(
    cat: DocsCatalog,
    id_: str,
    change: Callable[[Current], str | None],
    also: Callable[[DocumentRow, bool], None],
    unless: Callable[[], bool] = lambda: False,
) -> VersionRow | None:
    """Make of the document's text what `change` makes of it, as a version, and do `also` in the
    same transaction, with the row after it and whether anything changed. Whoever writes in the
    document goes on. Its last version after that; None, and nothing is done, when `change` gives
    no text, or `unless` says so once the catalog is locked."""
    made: tuple[int, str | None] | None = None

    def changed(now: Current) -> str | None:
        nonlocal made
        if made is None or made[0] != now.row.edit:
            made = (now.row.edit, change(now))
        return made[1]

    def keep(looked: Looked) -> VersionRow | None:
        now = holding(cat, id_)
        new = changed(now)
        if new is None or unless():
            return None
        if is_new := new != now.text:
            _add(cat, id_, new, None, looked)
            cat.drop_draft(id_)
            cat.written(id_, now.row.edit + 1, now.row.writer, now.row.number)
        row = found(cat, id_)
        also(row, is_new)
        version = cat.version(id_, row.latest)
        assert version is not None  # it is the last one
        return version

    def texts(before: str, now: Current) -> Iterable[str]:
        new = changed(now)
        return () if new is None else (before, new)

    return _looking(cat, id_, texts, keep)


def _looking[Done](
    cat: DocsCatalog,
    id_: str,
    texts: Callable[[str, Current], Iterable[str]],
    change: Callable[[Looked], Done],
) -> Done:
    """`change`, with the catalog locked. Its `texts`, each a version in place of the one before it,
    are looked at before, and again when someone wrote meanwhile."""
    for tries in range(TRIES + 1):
        now = holding(cat, id_)
        row = now.row
        before = cat.text(id_, row.latest)
        assert before is not None  # a document has its versions
        looked = look_at(pairwise(texts(before, now)) if tries < TRIES else ())
        with cat.transaction():
            again = found(cat, id_)
            if tries < TRIES and (again.edit, again.latest) != (row.edit, row.latest):
                continue
            return change(looked)
    raise AssertionError("the last try always makes it")


def _changed(a: str, b: str) -> tuple[int, int]:
    diff = text_diff(a, b, before="", after="", context=0)
    return diff.added, diff.removed


def _add(cat: DocsCatalog, id_: str, text: str, name: str | None, looked: Looked) -> bool:
    """Keep `text` as the last version, unless it is; whether it is a new one."""
    row = found(cat, id_)
    last = cat.text(id_, row.latest)
    assert last is not None  # a document has its versions
    if text == last:
        return False
    changed = looked.changed.get((last, text)) or _changed(last, text)
    names = looked.names.get(text) or names_in(text)
    at = stamp(clock.now())
    cat.add_version(id_, row.latest + 1, text, at, name, changed=changed, names=names)
    return True


def _aside(cat: DocsCatalog, id_: str, text: str, name: str | None, looked: Looked) -> Cut:
    """`aside`, with the catalog locked."""
    now = holding(cat, id_)
    latest = now.row.latest
    before = cat.version(id_, latest - 1)
    is_there = before is not None and before.name == name and cat.text(id_, latest - 1) == text
    if new := not (text == now.text or (is_there and now.row.draft_at is None)):
        _add(cat, id_, now.text, None, looked)  # a draft: it stays the text, as a version
        _add(cat, id_, text, name, looked)
        _add(cat, id_, now.text, None, looked)
        cat.drop_draft(id_)
    row = found(cat, id_)
    version = cat.version(id_, row.latest - (text != now.text))
    assert version is not None  # it was just looked up, or kept
    return Cut(version, new, row)


def _cut(
    cat: DocsCatalog,
    id_: str,
    new: Text | None,
    name: str | None,
    looked: Looked,
    caught_up: CaughtUp | None,
) -> Cut:
    """`cut`, with the catalog locked."""
    wrote: Written | None = None
    draft_kept_as = None
    if new is not None:
        now = holding(cat, id_)
        if new.unconditional and new.text != now.text and _add(cat, id_, now.text, None, looked):
            draft_kept_as = now.row.latest + 1  # nobody saw it: it is not lost
        wrote = write(cat, id_, new, caught_up)
    made = _add(cat, id_, holding(cat, id_).text, name, looked)
    cat.drop_draft(id_)
    row = found(cat, id_)
    version = cat.version(id_, row.latest)
    assert version is not None  # it is the last one
    was = None
    if name is not None and not made and version.name != name:
        was = version.name
        cat.name_version(id_, row.latest, name)
        version = cat.version(id_, row.latest)
        assert version is not None
    if wrote is None:
        return Cut(version, made, row, None, draft_kept_as, was)
    return Cut(version, made, row, wrote.kept, draft_kept_as, was, wrote)


# -- what a report says of it ------------------------------------------------------------------


def version_line(row: VersionRow) -> dict[str, Any]:
    return {key: getattr(row, key) for key in VERSION}


def not_kept(row: DocumentRow) -> Issue:
    """The warning for a text that came late (`is_late`)."""
    return Issue(
        "TEXT_NOT_KEPT",
        "the text was not kept: its writer sent a later one of its texts before it",
        f"See what the document holds: toft docs show {row.id}. To write over it, send the text "
        f"with a number above {row.number}, or as a new writer.",
    )


def saved(found: Document, done: Cut) -> dict[str, Any]:
    """What a save's report says of the version it kept."""
    report = {
        "id": found.id,
        "title": found.title,
        **version_line(done.version),
        "new": done.new,
        "kept": done.kept is not False,
        "edit": done.row.edit,
    }
    if done.version.version != done.row.latest:  # it was kept aside
        report["latest"] = done.row.latest
    if done.draft_kept_as is not None:
        report["draft_kept_as"] = done.draft_kept_as
    if done.was_named is not None:
        report["was_named"] = done.was_named
    return report if done.wrote is None else report | done.wrote.report()
