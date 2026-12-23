"""Renaming a document: the texts of its level that name it say its new title too.

**What is changed.** Each `[[link]]` whose name is the renamed document's (as `artifacts.mentioned`
reads it, as if the document had its new title already) says the new one: its section, its
other words and a `document:` or `personal:` before it stay, and so does the old title anywhere
else, in code say. It is changed in the document's current text, a draft's too, and kept as a
version. A document in the trash is left as it is: a title that was given up goes on naming the
document that had it, until another has it, so its links are whole when it is restored. A tenant's
texts that name a personal document are not changed either, for the same reason: personal reads no
tenant.

**One after another.** What is to be done is written down first (`renamings`), then the title is
changed, then each text, each with its own transaction. A call that is stopped on the way leaves
every link whole, as the old title still names the document, and the rest is done by the document's
next rename or `docs.doctor --repair`.

**While someone writes.** A page that is open on a text goes on writing: its next text gets the same
names changed (`writing.write`), and it is told the text as it is kept."""

from __future__ import annotations

import contextlib
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from itertools import batched

from toft.core.ages import stamp
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.core.interrupts import finishes
from toft.core.mentions import LONGEST, escaped, mentions_in, readings
from toft.core.names import same_name_key
from toft_docs import clock
from toft_docs.catalog import DocsCatalog, Renaming
from toft_docs.documents import Documents, left_halfway
from toft_docs.linking import AT_ONCE
from toft_docs.writing import renamed

KEPT = timedelta(days=1)  # how long a page may have been open on a text without a word to toft


@dataclass(frozen=True)
class Naming:
    """A document whose text names the one that is renamed: the targets that do, each with what it
    says then, and how many links of the text have one of them."""

    id: str
    targets: Mapping[str, str]
    links: int


def naming(documents: Documents, id_: str, was: str, title: str) -> list[Naming]:
    """The documents whose text will say `title` where it says `was` now."""
    catalog = documents.catalog()
    if catalog is None:
        return []
    said: dict[str, Counter[str]] = {}
    with catalog:
        drafts = set(catalog.drafts_with_links())
        for one in sorted(drafts.union(catalog.mentioning([was]))):
            now = catalog.current(one)
            if now is not None and now.row.trashed_at is None:
                targets = Counter(targets_of(now.text, was))
                if targets:
                    said[one] = targets
    found = []
    for some in batched(said, AT_ONCE):
        means = meanings(documents, {one: list(said[one]) for one in some})
        then = {
            one: {target: other for target, (start, end) in named[id_].items()
                  if len(other := target[:start] + escaped(title) + target[end:]) <= LONGEST}
            for one, named in means.items() if id_ in named
        }  # fmt: skip
        after = meanings(
            documents, {one: list(to.values()) for one, to in then.items()}, as_if={id_: title}
        )
        for one, to in then.items():
            right = after.get(one, {}).get(id_, {})
            kept = {target: other for target, other in to.items() if other in right}
            if kept:
                found.append(Naming(one, kept, sum(said[one][target] for target in kept)))
    return found


def targets_of(text: str, name: str) -> Iterable[str]:
    """The target of each link of `text` that can mean `name`."""
    key = same_name_key(name)
    can: dict[str, bool] = {}
    for one in mentions_in(text):
        if one.target not in can:
            can[one.target] = any(same_name_key(r.name) == key for r in readings(one.target))
        if can[one.target]:
            yield one.target


type Meanings = dict[str, dict[str, dict[str, tuple[int, int]]]]


def meanings(
    documents: Documents, texts: Mapping[str, list[str]], as_if: Mapping[str, str] | None = None
) -> Meanings:
    """For each document the artifacts its targets name, each with those targets and where in each
    the name is."""
    params = {"texts": texts} if as_if is None else {"texts": texts, "as_if": as_if}
    said = documents.context.dispatch("artifacts.mentioned", **params).report["texts"]
    found: Meanings = {}
    for text in said:
        its = found.setdefault(text["id"], {})
        for target, means in text["means"].items():
            if means is not None:
                its.setdefault(means["id"], {})[target] = (means["start"], means["end"])
    return found


def begin(documents: Documents, id_: str, title: str, them: Iterable[Naming]) -> str:
    """Write down what is to be done, before the title is changed; the change's own id."""
    change, now = new_id(), clock.now()
    with documents.to_write() as catalog, catalog.transaction():
        catalog.forget_renamings("begun_at < ? AND edit IS NOT NULL", stamp(now - KEPT))
        for left in catalog.renamings("renamed = ? AND edit IS NULL", id_):
            if left.stopped or left_halfway(left.begun_at):  # of a title it never got, or no more
                catalog.forget_renamings("change = ?", left.change)
        for one in them:
            catalog.begin_renaming(
                Renaming(
                    document_id=one.id, change=change, renamed=id_, title=title,
                    targets=one.targets, begun_at=stamp(now), stopped=False, edit=None,
                )
            )  # fmt: skip
    return change


def take_back(documents: Documents, change: str) -> None:
    with documents.to_write() as catalog:
        catalog.forget_renamings("change = ?", change)


@dataclass(frozen=True)
class Done:
    """The documents that were changed, and for how many that failed, with the first reason."""

    changed: list[str]
    failed: int = 0
    why: HandlerError | None = None


def change_texts(documents: Documents, change: str) -> Done:
    """Do what is left to do of a change: the renamed document has its new title. Another process
    may be at it too: each text is changed once."""
    changed: list[str] = []
    failed, why, over = 0, None, False
    with documents.to_write() as catalog:
        try:
            for one in catalog.renamings("change = ? AND edit IS NULL", change):
                try:
                    if is_changed(catalog, one):
                        changed.append(one.document_id)
                except HandlerError as exc:  # one text that can't be changed keeps none back
                    failed, why = failed + 1, why or exc
            over = not failed
        finally:
            if not over:  # a Ctrl-C too
                say_stopped(catalog, change)
    return Done(changed, failed, why)


@finishes
def say_stopped(catalog: DocsCatalog, change: str) -> None:
    """Have the rest found at once: what a killed process leaves is, after a minute."""
    with contextlib.suppress(HandlerError):  # as then
        catalog.renaming_stopped(change)


def is_changed(catalog: DocsCatalog, one: Renaming) -> bool:
    row = catalog.document(one.document_id)
    if row is None or row.trashed_at is not None:  # it keeps the old title, and its links
        catalog.forget_renamings("document_id = ? AND change = ?", one.document_id, one.change)
        return False
    return renamed(catalog, one)


@dataclass(frozen=True)
class Unfinished:
    """A rename that stopped before each text said the new title."""

    change: str
    renamed: str
    texts: int


def unfinished(documents: Documents, id_: str | None = None) -> list[Unfinished]:
    """The renames that have texts left: those of one document, or all that no call is at any
    more. One that was stopped before the title was changed has none: there is nothing to do."""
    catalog = documents.catalog()
    if catalog is None:
        return []
    where, args = ("", ()) if id_ is None else (" AND renamed = ?", (id_,))
    with catalog:
        left: dict[str, list[Renaming]] = {}
        for one in catalog.renamings(f"edit IS NULL{where}", *args):
            left.setdefault(one.change, []).append(one)
        in_trash = catalog.trashed()
    names = documents.titles({each[0].renamed for each in left.values()}) if left else {}
    found = []
    for change, each in left.items():
        first = each[0]
        texts = sum(one.document_id not in in_trash for one in each)
        has_it = names.get(first.renamed) == first.title
        over = id_ is not None or first.stopped or left_halfway(first.begun_at)
        if has_it and texts and over:
            found.append(Unfinished(change, first.renamed, texts))
    return found
