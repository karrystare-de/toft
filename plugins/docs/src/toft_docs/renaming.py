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
next rename, by whatever gives its old title to another (`titles.give`), or by `docs.doctor
--repair`.

**What a link meant.** The name alone does not tell what is to be changed: once the old title is
another's, a link to that one says it too. So what is written down is which links of a text led to
the renamed document, and in which edit of the text (`was_edit`). A text that was written since is
looked at again: only a link that still leads to it is changed (`still_right`).

**While someone writes.** A page that is open on a text goes on writing: its next text gets the same
names changed (`writing.write`), and it is told the text as it is kept."""

from __future__ import annotations

import contextlib
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import timedelta
from functools import partial
from itertools import batched

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.interrupts import finishes
from toft.core.mentions import LONGEST, escaped, mentions_in, readings, renames, target_of
from toft.core.names import same_name_key
from toft_docs import clock
from toft_docs.catalog import UNREADABLE, DocsCatalog, Renaming, unless_damaged
from toft_docs.documents import REPAIR, Documents, left_halfway
from toft_docs.linking import AT_ONCE
from toft_docs.writing import renamed

KEPT = timedelta(days=1)  # how long a page may have been open on a text without a word to toft
TRIES = 3  # for a text that someone writes in meanwhile


@dataclass(frozen=True)
class Naming:
    """A document whose text names the one that is renamed: the links that do (`Mention.link`: one
    that shows it is told from one that names it), each with what it says then, how many of the
    text's are one of them, and which edit of it was read."""

    id: str
    targets: Mapping[str, str]
    links: int
    edit: int


def naming(documents: Documents, id_: str, was: str, title: str) -> list[Naming]:
    """The documents whose text will say `title` where it says `was` now."""
    said, edits = naming_texts(documents, was)
    found = []
    for some in batched(said, AT_ONCE):
        means = meanings(documents, {one: list(said[one]) for one in some})
        then = {
            one: {target: other for target, (start, end) in named[id_].items()
                  if len(target_of(other := target[:start] + escaped(title) + target[end:]))
                  <= LONGEST}
            for one, named in means.items() if id_ in named
        }  # fmt: skip
        after = meanings(
            documents, {one: list(to.values()) for one, to in then.items()}, as_if={id_: title}
        )
        for one, to in then.items():
            right = after.get(one, {}).get(id_, {})
            kept = {target: other for target, other in to.items() if other in right}
            if kept:
                links = sum(said[one][target] for target in kept)
                found.append(Naming(one, kept, links, edits[one]))
    return found


def naming_texts(
    documents: Documents, name: str, *, trashed: bool = False
) -> tuple[dict[str, Counter[str]], dict[str, int]]:
    """The documents, but for those in the trash (unless `trashed`), whose current text has a link
    that can mean `name`: its targets that can, each with how often a rename could change it, and
    which edit the text is."""
    catalog = documents.catalog()
    said: dict[str, Counter[str]] = {}
    edits: dict[str, int] = {}
    if catalog is None:
        return said, edits
    with catalog:
        for one in sorted({*catalog.drafts(), *catalog.mentioning([name])}):
            now = unless_damaged(partial(catalog.current, one))
            if now is not None and (trashed or now.row.trashed_at is None):
                targets = Counter(targets_of(now.text, name))
                if targets:
                    said[one], edits[one] = targets, now.row.edit
    return said, edits


def targets_of(text: str, name: str) -> Iterable[str]:
    """Each link of `text` (`Mention.link`) that can mean `name` and may be changed."""
    key = same_name_key(name)
    can: dict[str, bool] = {}
    for one in mentions_in(text):
        if one.link not in can:
            can[one.link] = can_mean(one.link, key)
        if can[one.link] and one.sure:
            yield one.link


def can_mean(link: str, key: str) -> bool:
    return any(same_name_key(reading.name) == key for reading in readings(link))


type Meanings = dict[str, dict[str, dict[str, tuple[int, int]]]]


def meanings(
    documents: Documents, texts: Mapping[str, list[str]], as_if: Mapping[str, str] | None = None
) -> Meanings:
    """For each document the artifacts its targets name, each with those targets and where in each
    the name is."""
    if not texts:
        return {}
    params = {"texts": texts} if as_if is None else {"texts": texts, "as_if": as_if}
    said = documents.context.dispatch("artifacts.mentioned", **params).report["texts"]
    found: Meanings = {}
    for text in said:
        its = found.setdefault(text["id"], {})
        for target, means in text["means"].items():
            if means is not None:
                its.setdefault(means["id"], {})[target] = (means["start"], means["end"])
    return found


def linked_already(documents: Documents, id_: str, title: str, but: Iterable[Renaming] = ()) -> int:
    """How many documents have a link by `title` already that leads to something else, or to
    nothing: all of those lead to the renamed document then, and no rename tells them apart. But
    for the links that are changed before (`but`)."""
    said, _ = naming_texts(documents, title)
    for one in but:
        for target in one.targets:
            said.get(one.document_id, Counter()).pop(target, None)
    many = 0
    for some in batched(said, AT_ONCE):
        texts = {one: list(said[one]) for one in some}
        now, then = meanings(documents, texts), meanings(documents, texts, as_if={id_: title})
        for one in some:
            its = then.get(one, {}).get(id_, {})
            many += any(target not in now.get(one, {}).get(id_, {}) for target in its)
    return many


# -- doing it ----------------------------------------------------------------------------------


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
                    targets=one.targets, was_edit=one.edit, begun_at=stamp(now), stopped=False,
                    edit=None,
                )
            )  # fmt: skip
    return change


def take_back(documents: Documents, change: str) -> None:
    with documents.to_write() as catalog:
        catalog.forget_renamings("change = ?", change)


@dataclass(frozen=True)
class Done:
    """The documents that were changed, each with how many of its links, and for how many that
    failed, with the first reason."""

    changed: Counter[str] = field(default_factory=Counter)
    failed: int = 0
    why: HandlerError | None = None


def change_texts(documents: Documents, change: str) -> Done:
    """Do what is left to do of a change: the renamed document has its new title. Another process
    may be at it too: each text is changed once."""
    changed: Counter[str] = Counter()
    failed, why, over = 0, None, False
    with documents.to_write() as catalog:
        try:
            left = catalog.renamings("change = ? AND edit IS NULL", change)
            for some in batched(left, AT_ONCE):
                looked_at = still_right(documents, catalog, some)
                for one in some:
                    try:
                        links = change_text(documents, catalog, one, looked_at)
                    except HandlerError as exc:  # one that can't be changed keeps none back
                        failed, why = failed + 1, why or exc
                        if exc.code in UNREADABLE:  # nor will it ever be: no other waits for it
                            forget(catalog, one)
                        continue
                    if links:
                        changed[one.document_id] = links
            over = not failed
        finally:
            if not over:  # a Ctrl-C too
                say_stopped(catalog, change)
    return Done(changed, failed, why)


def forget(catalog: DocsCatalog, one: Renaming) -> None:
    catalog.forget_renamings("document_id = ? AND change = ?", one.document_id, one.change)


@finishes
def say_stopped(catalog: DocsCatalog, change: str) -> None:
    """Have the rest found at once: what a killed process leaves is, after a minute."""
    with contextlib.suppress(HandlerError):  # as then
        catalog.renaming_stopped(change)


def still_right(
    documents: Documents, catalog: DocsCatalog, them: Collection[Renaming]
) -> dict[str, Renaming]:
    """What is to be changed in each text as it is now, by its document, with the edit it was
    looked at in: where the new target names the renamed document, and, in a text that was written
    since, the old one does still. One in the trash is left out."""
    rows = catalog.documents([one.document_id for one in them])
    here = {
        one.document_id: one
        for one in them
        if one.document_id in rows and rows[one.document_id].trashed_at is None
    }
    since = {id_ for id_, one in here.items() if rows[id_].edit != one.was_edit}
    means = meanings(
        documents,
        {id_: [*one.targets.values(), *(one.targets if id_ in since else ())]
         for id_, one in here.items()},
    )  # fmt: skip
    found = {}
    for id_, one in here.items():
        its = means.get(id_, {}).get(one.renamed, {})
        targets = {
            target: other
            for target, other in one.targets.items()
            if other in its and (id_ not in since or target in its)
        }
        found[id_] = replace(one, targets=targets, was_edit=rows[id_].edit)
    return found


def change_text(
    documents: Documents, catalog: DocsCatalog, one: Renaming, looked_at: dict[str, Renaming]
) -> int:
    """Change one text, looked at again when it was written meanwhile; how many of its links."""
    id_ = one.document_id
    for _ in range(TRIES):
        now = looked_at.get(id_)
        if now is None or not now.targets:  # in the trash it keeps the old title, and its links
            forget(catalog, one)
            return 0
        links = renamed(catalog, now)
        if links is not None:
            return links
        looked_at = still_right(documents, catalog, [one])
    raise HandlerError(
        ErrorCategory.CONFLICT,
        "DOCUMENT_BEING_WRITTEN",
        "someone kept writing in a document while its links were changed",
        f"Change them when nobody writes in it: {REPAIR}",
    )


# -- what one that stopped halfway left --------------------------------------------------------


@dataclass(frozen=True)
class Unfinished:
    """A rename that stopped before each text said the new title, and those that are left."""

    change: str
    renamed: str
    left: list[Renaming]


def unfinished(
    documents: Documents, *, of: str | None = None, saying: str | None = None
) -> list[Unfinished]:
    """The renames that have texts left: of one document (`of`), those that left a link which can
    mean a title (`saying`), or, with neither, all that no call is at any more. One that was stopped
    before the title was changed has none: there is nothing to do."""
    catalog = documents.catalog()
    if catalog is None:
        return []
    with catalog:
        left: dict[str, list[Renaming]] = {}
        for one in catalog.renamings("edit IS NULL"):
            left.setdefault(one.change, []).append(one)
        in_trash = catalog.trashed() if left else {}
    key = None if saying is None else same_name_key(saying)

    def is_meant(each: list[Renaming]) -> bool:
        first = each[0]
        if of is None and key is None:
            return first.stopped or left_halfway(first.begun_at)
        if first.renamed == of:
            return True
        return key is not None and any(can_mean(t, key) for one in each for t in one.targets)

    left = {change: each for change, each in left.items() if is_meant(each)}
    names = documents.titles({each[0].renamed for each in left.values()}) if left else {}
    found = []
    for change, each in left.items():
        first = each[0]
        here = [one for one in each if one.document_id not in in_trash]
        if here and names.get(first.renamed) == first.title:
            found.append(Unfinished(change, first.renamed, here))
    return found


def finish(
    documents: Documents, *, of: str | None = None, saying: str | None = None
) -> Counter[str]:
    """Change the texts that renames left (`unfinished`): how many links of each document. Raises
    the reason when one can't be changed now."""
    changed: Counter[str] = Counter()
    for one in unfinished(documents, of=of, saying=saying):
        done = change_texts(documents, one.change)
        if done.why is not None:
            raise done.why
        changed += done.changed
    return changed


def links_left(documents: Documents, them: Iterable[Unfinished]) -> Counter[str]:
    """How many links of each document `finish` would change."""
    catalog = documents.catalog()
    changed: Counter[str] = Counter()
    if catalog is None:
        return changed
    with catalog:
        for one in (left for each in them for left in each.left):
            now = unless_damaged(partial(catalog.current, one.document_id))
            if now is not None:
                changed[one.document_id] += renames(now.text, one.targets)
    return +changed
