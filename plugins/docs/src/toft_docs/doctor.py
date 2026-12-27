"""`docs.doctor`, which `toft doctor` runs: what is out of step between a level's documents and
their artifacts."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from functools import partial
from typing import Any

from toft.core.ages import stamp
from toft.core.personal import from_tenant
from toft.core.search import INDEX_STALE
from toft.core.titled import EVERY, move_links
from toft.dispatch import Outcome, Request, refuse_changes
from toft.dispatch.doctor import DoctorNote, Finding, of_personal, report_of
from toft_docs import clock, library_doctor
from toft_docs.base import DocsHandler
from toft_docs.catalog import DocsCatalog
from toft_docs.documents import TRASH_DAYS, Documents, left_halfway, past_restoring
from toft_docs.kinds import KINDS, NOTE, kind_of
from toft_docs.level_templates import templates_in
from toft_docs.linking import link_again, make_links, out_of_step
from toft_docs.making import NewDocument, add_text, register
from toft_docs.own_templates import without_text
from toft_docs.params import DOCUMENT, DoctorParams
from toft_docs.renaming import change_texts, unfinished
from toft_docs.starts import Starting, is_stopped, put_right
from toft_docs.starts_catalog import StartRow
from toft_docs.templates import template_of
from toft_docs.titled import UPGRADE
from toft_docs.titles import put_away
from toft_docs.unsaved import unsaved_texts

SHOWN = 5  # documents that one finding of many names


class Doctor(DocsHandler):
    """List what is out of step in the level's documents, each with its fix; --repair fixes it.

    DOCUMENT_UNFINISHED: a document has no text, as making it stopped halfway; repair gives it
    its kind's template. DOCUMENT_DAMAGED: a row holds what toft can't read, its kind's fields or
    since when it is in the trash; repair makes it whole without them. DOCUMENT_UNREGISTERED: a
    text's artifact is gone, and its title with it; repair lists it again as "Recovered document
    ID". DOCUMENT_TRASH_STALE: a document in the trash is still listed as an artifact; repair
    takes it out. DOCUMENT_UNREADABLE: a page of the catalog that a text is on is damaged; a backup
    has it. SEARCH_INDEX_STALE: the search index is damaged, or holds other words than the
    documents; repair makes it again. DOCUMENT_RENAME_UNFINISHED: a rename stopped before every
    text said the new title; repair does the rest. DOCUMENT_MENTIONS_STALE: the mentions links of
    documents are not those their [[links]] ask for; repair makes them so. START_UNFINISHED:
    starting a project from a design stopped halfway; repair goes on with it, or takes back what is
    left when it was being taken back. What you changed since stays as it is, and is said
    (START_LEFT). TEMPLATE_UNFINISHED: a template of the level's own has no text, as saving it
    stopped halfway; repair takes it off the list. DOCUMENT_TEXT_UNSAVED: what docs edit could
    not keep in a document is still in its file, for you to open.

    In the library: LIBRARY_FILE_MISSING: the file of a library file is gone; give it back with
    docs library-put-back. LIBRARY_FILE_CHANGED: it is not the one that was added; repair notes what
    it holds now. LIBRARY_FILE_UNFINISHED: adding one stopped before it had a file; repair takes it
    off the list. LIBRARY_FILE_UNLISTED: adding one stopped before it was listed; repair lists it,
    or deletes it when the library has the same file. LIBRARY_FILE_UNREGISTERED and
    LIBRARY_FILE_TRASH_STALE: as for a document.

    From a tenant, also why personal's can't be read, such as CATALOG_OUTDATED. What is past
    restoring is a note: docs gc deletes it."""

    name = "docs.doctor"
    params_cls = DoctorParams
    changes_with = ("--repair",)
    safety_tier = "S0"
    history_keys = ("found",)

    def on_handle(self, request: Request[DoctorParams]) -> Outcome:
        documents, repair = self.documents, request.params.repair
        if repair:
            refuse_changes(documents.tenant, self.name)
        found = self.findings(documents, request.run_id)
        return report_of(found, repair=repair, notes=self.notes(documents))

    def findings(self, documents: Documents, by: str) -> Iterator[Finding]:
        found = self.context.dispatch(
            "artifacts.find", type=DOCUMENT, status="all", wide=True, limit=EVERY,
            level="tenant" if from_tenant(documents.tenant) else "personal",
        )  # fmt: skip
        artifacts = {one["id"]: one for one in found.report["artifacts"]}
        catalog = documents.catalog()
        ids, trashed, past, damaged = [], {}, set(), []
        if catalog is not None:
            with catalog:
                ids, trashed = catalog.ids(), catalog.trashed()
                past = set(catalog.trashed_before(past_restoring()))
                damaged = catalog.damaged()
        without = artifacts.keys() - set(ids)
        made = {artifacts[id_]["name"]: id_ for id_ in without}
        again = {recovered(id_) for id_ in ids if id_ not in artifacts}
        for id_ in sorted(without):
            its = artifacts[id_]
            if its["name"] in again or not left_halfway(its["created_at"]):
                continue
            yield Finding(
                "DOCUMENT_UNFINISHED",
                f"the document {id_} has no text: making it stopped halfway",
                documents.repair,
                partial(finish, documents, id_, its),
            )
        for id_ in ids:
            if id_ not in artifacts and id_ not in past:  # gc was half done with those
                yield Finding(
                    "DOCUMENT_UNREGISTERED",
                    f"the document {id_} has its text, but no artifact, so nothing lists it",
                    documents.repair,
                    partial(recover, documents, id_, made, trashed=id_ in trashed),
                )
        for row in damaged:
            damage = (  # what is wrong, what mends it
                (row.fields, "its kind's fields", "the fields a new one has"),
                (row.trashed_at, "since when it is in the trash", "30 days from now there"),
            )
            unread, instead = zip(*((what, fix) for bad, what, fix in damage if bad), strict=True)
            yield Finding(
                "DOCUMENT_DAMAGED",
                f"the document {row.id} has a row toft can't read whole: " + " and ".join(unread),
                f"{documents.repair} gives it {' and '.join(instead)}",
                partial(mend, documents, row.id),
            )
        for id_ in trashed:
            if id_ in artifacts and artifacts[id_]["status"] == "active":
                yield Finding(
                    "DOCUMENT_TRASH_STALE",
                    f"the document {id_} is in the trash, but still listed as an artifact",
                    documents.repair,
                    partial(put_away, documents, id_, artifacts[id_]["name"], trashed=True),
                )
        for id_ in without_text(documents):
            yield Finding(
                "TEMPLATE_UNFINISHED",
                f"the template {id_} has no text, so the built-in one is used: saving it stopped "
                "halfway",
                f"{documents.repair} takes it off the list. Or save it again",
                partial(take_off, documents, id_),
            )
        yield from library_doctor.findings(documents)
        yield from self.of_texts(documents, by)
        for path in unsaved_texts(self.context):
            yield Finding(
                "DOCUMENT_TEXT_UNSAVED",
                "a text typed in docs edit, which its document could not take, is in a file",
                f"Open {path}, and delete it when you have what you need.",
            )
        if from_tenant(documents.tenant):
            yield from of_personal(DocsCatalog, UPGRADE, "documents and library files")

    @staticmethod
    def of_texts(documents: Documents, by: str) -> Iterator[Finding]:
        """What is made from the documents' texts: the search index, the links and projects. `by` is
        the run that repairs."""
        catalog = documents.catalog()
        if catalog is None:
            return
        with catalog:
            unread, problem = catalog.unreadable(), catalog.index_problem()
        for id_ in unread:
            yield Finding(
                "DOCUMENT_UNREADABLE",
                f"the text of the document {id_} can't be read: a page of {catalog.path.name} is "
                "damaged",
                "Restore a backup of the level (toft backup restore NAME). A version before may be "
                f"whole: toft docs versions {id_}",
            )
        if problem is not None:
            yield Finding(INDEX_STALE, problem, documents.repair, partial(index_again, documents))
        for one in unfinished(documents):
            yield Finding(
                "DOCUMENT_RENAME_UNFINISHED",
                f"{len(one.left)} document(s) still say the old title of {one.renamed}: renaming "
                "it stopped halfway",
                documents.repair,
                partial(go_on, documents, one.change),
            )
        for row in stopped_starts(documents):
            yield Finding(
                "START_UNFINISHED",
                f"starting the project {row.plan.name} from the design {row.document_id} stopped "
                f"halfway: the run {row.run_id}",
                f"{documents.repair} "
                + ("takes back what is left of it" if row.is_back else "goes on with it")
                + f". Or take it back yourself: toft docs undo {row.run_id}",
                partial(put_right, Starting(documents, row, by, resumed=True)),
            )
        if stale := out_of_step(documents):
            few = ", ".join(stale[:SHOWN]) + (", ..." if len(stale) > SHOWN else "")
            yield Finding(
                "DOCUMENT_MENTIONS_STALE",
                f"{len(stale)} document(s) have other mentions links than the [[links]] of their "
                f"text: {few}",
                documents.repair,
                partial(link_again, documents, stale),
            )

    @staticmethod
    def notes(documents: Documents) -> list[DoctorNote]:
        catalog = documents.catalog()
        if catalog is None:
            return []
        with catalog:
            before = past_restoring()
            files = [row.id for row in catalog.library_trashed_before(before)]
            past = {
                "DOCUMENTS_PAST_RESTORING": (list(catalog.trashed_before(before)), "document(s)"),
                "LIBRARY_FILES_PAST_RESTORING": (files, "library file(s)"),
            }
        return [
            {
                "code": code,
                "message": f"{len(ids)} {what} were deleted more than {TRASH_DAYS} days ago: "
                f"{', '.join(ids[:SHOWN])}{', ...' if len(ids) > SHOWN else ''}",
                "hint": "Delete them for good: toft docs gc",
            }
            for code, (ids, what) in past.items()
            if ids
        ]


def stopped_starts(documents: Documents) -> list[StartRow]:
    catalog = documents.catalog()
    if catalog is None:
        return []
    with catalog:
        return [row for row in catalog.open_starts() if is_stopped(row)]


def mend(documents: Documents, id_: str) -> None:
    with documents.to_write() as catalog, catalog.transaction():
        catalog.mend(id_, stamp(clock.now()))


def index_again(documents: Documents) -> None:
    with documents.to_write() as catalog:
        catalog.rebuild_index()


def go_on(documents: Documents, change: str) -> None:
    done = change_texts(documents, change)
    make_links(documents, done.changed)
    if done.why is not None:
        raise done.why


def finish(documents: Documents, id_: str, its: Mapping[str, Any]) -> None:
    """Give a document that was made only halfway its kind's template as its text."""
    template = templates_in(documents)[template_of(kind_of(its["kind"])).name]
    text = template.begins(its["name"], day=clock.day_of(its["created_at"]))
    add_text(documents, id_, NewDocument(title=its["name"], kind=template.kind, text=text))


def take_off(documents: Documents, id_: str) -> None:
    """Take a template that has no text off the list, unless another call saved it just now."""
    if id_ in without_text(documents):
        documents.context.dispatch("artifacts.remove", id=id_)


def recovered(id_: str) -> str:
    """The title of a text whose artifact is gone, and its own with it."""
    return f"Recovered document {id_}"


def recover(documents: Documents, id_: str, made: Mapping[str, str], *, trashed: bool) -> None:
    """List a text whose artifact is gone again, under a new id: only storage's artifacts keep
    an id they are given. The links to it follow, and its row has the new id last: until then repair
    finds it again, and goes on with the artifact that a stopped one `made` (those that have no
    text, by their title)."""
    title = recovered(id_)
    to = made.get(title) or register(documents, NewDocument(title=title, kind=KINDS[NOTE], text=""))
    move_links(documents.context, id_, to)
    with documents.to_write() as catalog:
        catalog.rekey(id_, to)
    make_links(documents, [to])
    if trashed:
        put_away(documents, to, title, trashed=True)
