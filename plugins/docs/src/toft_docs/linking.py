"""The `mentions` links of the documents, kept in step with the `[[links]]` of each one's last
version: what an artifact's name in a text means, and which link a text lacks or has too many, is
the artifacts module's to say (`artifacts.mention`); which documents to ask it for is said here.

- A new version: that document, when its text has a link, or had one.
- Another document has a name, or gives one up (made, renamed, deleted, restored, archived): each
  document with a link that can mean it. So a name written before there was anything of that name
  is a link as soon as there is.

A version and a title are noted as they are kept or given (`Documents.left`), and `after` does the
rest once: as each operation that changes documents ends (`base.DocsChange`).

An artifact of another module that comes later, or is renamed, is told to nobody here: the next
save of a text that names it links it, and until then `docs.doctor` says so.

The text is kept already when its links are written. Links that can't be are a warning, and
`docs.doctor --repair` makes them."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from itertools import batched

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.search import INDEX_STALE
from toft.core.sizes import Progress
from toft_docs.catalog import MOST_NAMES, DocsCatalog, Left, names_in
from toft_docs.documents import REPAIR, Documents

MODULE = DocsCatalog.NAME  # who wrote the links of a text, as artifacts keeps it
AT_ONCE = 200  # texts asked of artifacts in one call: it holds its catalog's lock meanwhile
TRIES = 3  # for a text that someone writes meanwhile


def after(documents: Documents) -> tuple[Issue, ...]:
    """What follows the versions this call kept and the titles it gave or took: the links of each
    document those are of, or that can mean one of those; what went wrong, as warnings. It opens
    catalogs of its own, so call it with none open."""
    left, documents.left = documents.left, Left()
    warnings = link(documents, left)
    if left.index_broken:
        warnings += (
            Issue(
                INDEX_STALE,
                "the text is kept, but a search does not find it: the search index is damaged",
                f"Make the index again from the documents: {REPAIR}",
            ),
        )
    if left.names_left_out:
        warnings += (
            Issue(
                "MENTIONS_LEFT_OUT",
                f"the text has more than {MOST_NAMES:,} names in [[links]]: the artifacts named "
                "after those are not linked",
                "Split it into several documents. Its text is kept whole.",
            ),
        )
    return warnings


def saying(documents: Documents, names: Collection[str]) -> list[str]:
    """The documents with a link that can mean one of these names."""
    catalog = documents.catalog() if names else None
    if catalog is None:
        return []
    with catalog:
        return catalog.mentioning(names)


def settle(documents: Documents) -> None:
    """The same, for a caller that is told of a failure as an error, as the doctor is."""
    left, documents.left = documents.left, Left()
    make_links(documents, left.linked.union(saying(documents, left.titles)))


def link(documents: Documents, left: Left) -> tuple[Issue, ...]:
    try:
        make_links(documents, left.linked.union(saying(documents, left.titles)))
    except HandlerError as exc:
        error = Issue(exc.code, exc.message, exc.hint, exc.category)
        said = f"the text is kept, but its links could not be written: {exc.message}"
        return (replace(error, message=said, hint=f"Write them: {REPAIR}"),)
    return ()


def make_links(documents: Documents, ids: Collection[str]) -> None:
    """Have the links of these documents be those their texts ask for."""
    for some in batched(sorted(ids), AT_ONCE):
        said = says(documents, some)
        for _ in range(TRIES):
            documents.context.dispatch("artifacts.mention", texts=said)
            now = says(documents, some)
            if now == said:
                break
            said = now  # another version of one was kept meanwhile, by someone who may be done


def says(documents: Documents, ids: Collection[str]) -> dict[str, list[str]]:
    """What the links of these documents say, as it is kept with each last version."""
    with documents.to_write() as catalog:
        return catalog.targets(ids)


def linked_to(documents: Documents, id_: str) -> list[str]:
    """The documents whose text links to an artifact of the level."""
    found = documents.context.dispatch("artifacts.related", check=False, id=id_, direction="in")
    return [
        str(one["id"])
        for one in found.report.get("links", ())
        if one["type"] == "mentions" and one["written_by"] == MODULE
    ]


# -- for docs.doctor ---------------------------------------------------------------------------


def out_of_step(documents: Documents) -> list[str]:
    """The documents with other links than their text asks for."""
    catalog = documents.catalog()
    if catalog is None:
        return []
    wrong: set[str] = set()
    with catalog:
        said: dict[str, list[str]] = {}
        for id_, text in catalog.last_texts():
            names = names_in(text)  # what is kept beside the text is looked at too
            said[id_] = names.targets
            if set(names.rows) != catalog.names_kept(id_):
                wrong.add(id_)
    for some in batched(said, AT_ONCE):
        asked = {id_: said[id_] for id_ in some}
        found = documents.context.dispatch("artifacts.mentioned", texts=asked).report["texts"]
        wrong.update(one["id"] for one in found if not one["in_step"])
    return sorted(wrong)


def link_again(documents: Documents, ids: Collection[str]) -> None:
    """Make these documents' links what their texts ask for, read again: some hundred at a time,
    with progress in a terminal. Those of some that can't be keep no other's back."""
    verbs = ("linking documents:", "linked documents:")
    progress = Progress(len(ids), verbs=verbs, counted="{:,}".format)
    why: HandlerError | None = None
    for some in batched(ids, AT_ONCE):
        try:
            read_again(documents, some)
            make_links(documents, some)
        except HandlerError as exc:
            why = why or exc
        else:
            progress.add(len(some))
    if len(ids) > AT_ONCE:
        progress.finish()
    if why is not None:
        raise why


def read_again(documents: Documents, ids: Collection[str]) -> None:
    with documents.to_write() as catalog:
        last = {id_: one for id_ in ids if (one := catalog.last(id_)) is not None}
        read = {id_: (version, names_in(text)) for id_, (version, text) in last.items()}
        with catalog.transaction():
            for id_, (version, names) in read.items():
                catalog.keep_names(id_, version, names)
