"""The docs operations. Every one runs in main, on the catalogs of the call's level.

**Two catalogs.** A document's title, kind, stage, tags and status are its artifact's; its text,
its versions and its draft are in the docs catalog. An operation that changes both changes one,
then the other, in an order whose half `docs.doctor` finds and mends, or the same call made again
finishes (a new kind, a field), and never calls the other module while it holds its own catalog's
lock.

**What run history keeps** of a call is ids, version numbers and counts. A title, a text, a diff, a
tag and a file's name are the owner's words: no run, log or error message holds one.

`docs.draft` and the reads are never recorded: a page sends a draft every few seconds."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from toft.contracts import Issue, Status
from toft.core.ages import stamp
from toft.core.catalog import brief_waits
from toft.core.diff import text_diff
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import from_tenant, personal_part, refuse_change
from toft.core.search import check_limit
from toft.core.titled import EVERY
from toft.core.titles import checked_title
from toft.dispatch import Outcome, Request
from toft.dispatch.writing import Writing
from toft_docs import clock, outside
from toft_docs.base import DocsChange, DocsRead
from toft_docs.catalog import DocsCatalog
from toft_docs.design_lines import checklist_of
from toft_docs.design_templates import DESIGN, EARLIER, SYSTEM
from toft_docs.documents import EXAMPLE, REPAIR, Document, Documents, restore_by
from toft_docs.kinds import STAGE, Kind, kind_named
from toft_docs.level_templates import InUse, kinds_in, templates_in, version_in
from toft_docs.listing import LINE, listed
from toft_docs.making import NewDocument, look, make
from toft_docs.own_fields import fields_of, own_words, value_given
from toft_docs.own_templates import begins_at
from toft_docs.params import (
    AddParams,
    DiffParams,
    DraftParams,
    FieldsParams,
    KindParams,
    ListParams,
    NameVersionParams,
    NewParams,
    PlaceParams,
    RenameParams,
    SaveParams,
    ShowParams,
    VersionsParams,
    invalid,
)
from toft_docs.renaming import (
    Done,
    begin,
    change_texts,
    finish,
    linked_already,
    links_left,
    naming,
    take_back,
    unfinished,
)
from toft_docs.starting import (
    Links,
    initiative_named,
    refuse_outside,
    start_named,
    started,
)
from toft_docs.templates import design_template, lines_of, template_for, template_of
from toft_docs.titled import Named, Titled
from toft_docs.titles import first_stage, rename, set_stage, taken
from toft_docs.writing import (
    VERSION,
    Cut,
    Text,
    aside,
    checked_name,
    checked_text,
    cut,
    draft,
    not_kept,
    saved,
    version_line,
)

type Report = dict[str, Any]

PLACE_WAIT_MS = 100  # long enough for another's short write, and nobody notices it


# -- making one -------------------------------------------------------------------------------


class New(DocsChange):
    """Write a new document: a note from its template, or any other kind, or your own text.

    It starts from the level's own template where it has one (docs template-save). A design has five
    (--template), with a review checklist. One made of an idea (--derived-from) is linked to it, and
    starts with what the idea says first."""

    name = "docs.new"
    params_cls = NewParams
    history_keys = ("id", "kind", "template", "derived_from", "version", "bytes", "dry_run")

    def change(self, request: Request[NewParams]) -> Outcome:
        p, documents, most = request.params, self.documents, self.settings.max_text_bytes
        template = template_for(p.template, p.kind)
        used = templates_in(documents)[template.name]
        kind = used.kind
        title = documents.new_title(p.title, self.name)
        if p.checklist is not None and kind.name != DESIGN:
            raise invalid(
                "only a design has a review checklist",
                "Leave `checklist` out, or make a design: --kind design.",
            )
        checklist = None if p.checklist is None else checklist_of(template, p.checklist)
        start = None if p.derived_from is None else start_named(documents, p.derived_from)
        within = None if p.initiative is None else initiative_named(documents, p.initiative)

        def begun(title: str) -> str:
            text = used.begins(title, initiative=None if within is None else within.name)
            return checked_text(text if start is None else started(text, start.text), most)

        links = Links(documents, None if start is None else start.document, within)
        new = NewDocument(
            title=title,
            kind=kind,
            text=begun(title) if p.text is None else checked_text(p.text, most),
            begun=begun if p.text is None else None,
            tags=p.tags,
            description=p.description,
            template=template,
            template_version=used.version,
            checklist=checklist,
            unsorted=p.unsorted,
            numbered=p.numbered,
            links=links,
        )
        of: Report = {"template": template.name}
        if start is not None:
            of["derived_from"] = start.document.ref
        if p.dry_run:
            look(documents, new)
            size = len(new.text.encode())
            about = {"title": new.title, "kind": kind.name, **of, "bytes": size, "dry_run": True}
            return Outcome(report=about)
        id_ = make(documents, new)
        refuse_outside(documents, id_, links)
        if new.begun is not None and used.version and (place := begins_at(new.text)):
            with documents.to_write() as catalog:
                catalog.set_place(id_, *place)
        report = made(documents, id_) | of
        return Outcome(report=report, warnings=links.warnings, artifacts=(id_,))


class Add(DocsChange):
    """Make a document of a text file from outside toft: a copy of it, or the file moved in."""

    name = "docs.add"
    params_cls = AddParams
    history_keys = ("id", "kind", "version", "bytes", "moved")

    def change(self, request: Request[AddParams]) -> Outcome:
        p, documents = request.params, self.documents
        most = self.settings.max_text_bytes
        kind = kinds_in(templates_in(documents))[kind_named(p.kind).name]
        documents.unsaid(p.file.name, stem(p.file.name))
        title = (
            checked_title(stem(p.file.name), "title", EXAMPLE)
            if p.title is None
            else documents.new_title(p.title, self.name)
        )
        if p.mode == "move":
            outside.refuse_link(p.file)
        file = outside.read(p.file, most)
        new = NewDocument(
            title=title, kind=kind, text=file.text, tags=p.tags, description=p.description
        )
        id_ = make(documents, new)
        report = made(documents, id_)
        kept: tuple[Issue, ...] = ()
        if p.mode == "move":
            with documents.to_write() as catalog:
                held = catalog.text(id_, 1)
            left = outside.delete(p.file, file, held)
            kept = () if left is None else (left,)
        report["moved"] = p.mode == "move" and not kept
        status = Status.PARTIAL if kept else Status.SUCCESS
        return Outcome(status, report, errors=kept, artifacts=(id_,))


def stem(name: str) -> str:
    """A file's name without its last ending: `scn.notes.md` is `scn.notes`."""
    head, dot, _ = name.rpartition(".")
    return head if dot and head else name


def made(documents: Documents, id_: str) -> Report:
    """What a new document's report says: enough for a page to open it."""
    found = documents.by_id(id_)
    assert found is not None  # it was just made
    row = found.whole
    with documents.to_write() as catalog:
        version = catalog.version(id_, row.latest)
    assert version is not None  # its first
    return {
        "id": found.ref,
        "title": found.title,
        "kind": found.kind.name,
        "version": version.version,
        "bytes": version.bytes,
        "edit": row.edit,
    }


# -- reading ----------------------------------------------------------------------------------


class List(DocsRead):
    """List the documents, the last changed first: the tenant's and, from a tenant, personal's."""

    name = "docs.list"
    params_cls = ListParams
    tables = {"documents": LINE}

    def on_handle(self, request: Request[ListParams]) -> Outcome:
        p = request.params
        check_limit(p.limit)
        found = listed(self.documents, p)
        metrics = {"documents": len(found.lines)}
        return Outcome(
            report={"documents": found.lines}, warnings=tuple(found.warnings), metrics=metrics
        )


class Show(DocsRead):
    """Show a document: its text (the draft, when it has one), its kind, fields and tags."""

    name = "docs.show"
    params_cls = ShowParams

    def on_handle(self, request: Request[ShowParams]) -> Outcome:
        p, documents = request.params, self.documents
        found = documents.named(p.doc)
        found.whole  # noqa: B018 - one made halfway has no text, and says why
        with reading(documents, found) as catalog:
            row, version = found.whole, p.from_version
            text: str | None = None
            renamed = False
            if p.unless_edit != row.edit:
                now = catalog.current(found.id)
                if now is None:  # deleted for good just now
                    raise documents.not_found("", personal=found.personal)
                row = now.row
                text = now.text if version is None else text_of(catalog, found, version)
                if p.unless_edit is not None:
                    since = catalog.renamed_since(found.id, p.unless_edit)
                    renamed = 0 < len(since) == row.edit - p.unless_edit
            if version is None and row.draft_at is None:
                version = row.latest
            count = catalog.count(found.id)
            own = catalog.own_fields(found.id, found.kind.name)
            place = catalog.place(found.id) if p.from_version is None else None
        trashed = row.trashed_at
        report = {
            "id": found.ref,
            "title": found.title,
            "kind": found.kind.name,
            "fields": found.fields,
            "own_fields": own,
            "tags": list(found.about["tags"]),
            "description": found.about["description"],
            "level": "personal" if found.personal or not from_tenant(documents.tenant)
            else "tenant",
            "read_only": found.personal or documents.tenant.read_only or documents.tenant.archived,
            "status": "trashed" if trashed is not None else found.about["status"],
            "restore_by": stamp(restore_by(trashed)) if trashed is not None else None,
            "deleted_at": trashed,
            "created_at": found.about["created_at"],
            "updated_at": found.about["updated_at"],
            "version": version,
            "latest": row.latest,
            "versions": count,
            "draft": row.draft_at is not None,
            "draft_at": row.draft_at,
            "edit": row.edit,
            "renamed": renamed,
            "place": place,
            "text": text,
        }  # fmt: skip
        return Outcome(report=report)


def reading(documents: Documents, found: Document) -> DocsCatalog:
    catalog = documents.catalog(personal=found.personal)
    assert catalog is not None  # its row was read from it
    return catalog


def text_of(catalog: DocsCatalog, found: Document, version: int) -> str:
    """Version `version`'s text; VERSION_NOT_FOUND, with the numbers there are."""
    text = catalog.text(found.id, version)
    if text is None:
        raise no_version(found)
    return text


def no_version(found: Document) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "VERSION_NOT_FOUND",
        "that document has no such version",
        f"It has versions 1 to {found.whole.latest}: toft docs versions {found.ref}",
    )


class Versions(DocsRead):
    """List a document's versions, the newest first: when each was kept, its name, its size."""

    name = "docs.versions"
    params_cls = VersionsParams
    tables = {"versions": VERSION}

    def on_handle(self, request: Request[VersionsParams]) -> Outcome:
        p, documents = request.params, self.documents
        check_limit(p.limit)
        found = documents.named(p.doc)
        found.whole  # noqa: B018 - one made halfway has none, and says why
        with reading(documents, found) as catalog:
            rows = [version_line(row) for row in catalog.versions(found.id, p.limit)]
        return Outcome(report={"versions": rows}, metrics={"versions": len(rows)})


class Diff(DocsRead):
    """Compare two versions of a document, or its last version with the one before it."""

    name = "docs.diff"
    params_cls = DiffParams

    def on_handle(self, request: Request[DiffParams]) -> Outcome:
        p, documents = request.params, self.documents
        if p.context < 0:
            raise invalid("`context` is below 0", "Pass 0 or more unchanged lines.")
        found = documents.named(p.doc)
        b = p.b if p.b is not None else found.whole.latest
        a = p.a if p.a is not None else b - 1
        if p.a is None and p.b is None and b == 1:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "VERSION_NOT_FOUND",
                "that document has one version, so there is none to compare it with",
                f"Keep another first: toft docs save {found.ref}",
            )
        with reading(documents, found) as catalog:
            before, after = text_of(catalog, found, a), text_of(catalog, found, b)
        diff = text_diff(
            before, after, before=f"version {a}", after=f"version {b}", context=p.context
        )
        report = {
            "id": found.ref,
            "title": found.title,
            "a": a,
            "b": b,
            "added": diff.added,
            "removed": diff.removed,
            "coarse": diff.coarse,
            "diff": diff.text,
        }
        warnings = ()
        if diff.endings:
            warnings = (
                Issue(
                    "LINE_ENDINGS_ONLY",
                    f"{len(diff.endings)} of the changed lines differ only in how they end "
                    "(CRLF or LF)",
                    "An editor or a tool changed the line ends; the words are the same.",
                ),
            )
        return Outcome(report=report, warnings=warnings)


class KindsList(DocsRead):
    """List the kinds of document: what each is for, its template, and the fields it has.

    Both as this level has them: `own` says which fields its own template adds."""

    name = "docs.kinds"
    tables = {"kinds": {"name": str, "about": str, "fields": dict, "template": str, "dated": bool}}

    def on_handle(self, request: Request) -> Outcome:
        templates = templates_in(self.documents)
        rows = [
            {
                "name": kind.name,
                "about": kind.about,
                "fields": [field.line() for field in kind.fields],
                "template": templates[template_of(kind).name].text,
                "dated": kind.dated,
            }
            for kind in kinds_in(templates).values()
        ]
        return Outcome(report={"kinds": rows})


class Settings(DocsRead):
    """What a page that edits a document goes by: when to ask for a version, how much it holds."""

    name = "docs.settings"
    hidden = True

    def on_handle(self, request: Request) -> Outcome:
        config = self.settings
        report = {
            "version_after_s": config.version_after_s,
            "max_text_bytes": config.max_text_bytes,
        }
        return Outcome(report=report)


# -- writing ----------------------------------------------------------------------------------


def written(p: Writing, text: str, most: int) -> Text:
    return Text(text=checked_text(text, most), base=p.base, writer=p.writer, number=p.number)


class Draft(DocsChange):
    """Keep a document's text as its one draft, so that no crash loses it.

    It is made to be called every few seconds: it takes the id alone, adds nothing to run
    history, and changes one row. A text that comes after a later one of its writer's is not
    kept, and the report says so."""

    name = "docs.draft"
    params_cls = DraftParams
    recorded = False

    def change(self, request: Request[DraftParams]) -> Outcome:
        p, documents = request.params, self.documents
        personal = personal_part(p.id)
        refuse_change(personal is not None and from_tenant(documents.tenant), self.name)
        id_ = p.id if personal is None else personal
        new = written(p, p.text, self.settings.max_text_bytes)
        with documents.to_write() as catalog:
            done = draft(catalog, id_, new)
        report: Report = {
            "id": id_,
            "kept": done.kept,
            "edit": done.row.edit,
            "draft": done.row.draft_at is not None,
            "draft_at": done.row.draft_at,
            "latest": done.row.latest,
        }
        report |= done.report()
        warnings = done.warnings if done.kept else (not_kept(done.row),)
        return Outcome(report=report, warnings=warnings)


class Place(DocsChange):
    """Keep where the cursor of a document is, so that its page opens there the next time.

    As docs draft, it takes the id alone, adds nothing to run history and changes one row: two
    numbers, and nothing of the text. One that can't be kept is given up almost at once: a page
    sends the next one as the cursor rests again."""

    name = "docs.place"
    params_cls = PlaceParams
    hidden = True
    recorded = False

    def change(self, request: Request[PlaceParams]) -> Outcome:
        p, documents = request.params, self.documents
        personal = personal_part(p.id)
        refuse_change(personal is not None and from_tenant(documents.tenant), self.name)
        id_ = p.id if personal is None else personal
        with brief_waits(PLACE_WAIT_MS), documents.to_write() as catalog:
            if not catalog.set_place(id_, p.line, p.letter):
                raise documents.not_found("", personal=False)
        return Outcome(report={"id": id_, "line": p.line, "letter": p.letter})


class Save(DocsChange):
    """Keep a document's draft as a version, or a text, a file's or an earlier version's.

    What changes nothing makes no version; a name given then goes to the last one. A text kept
    `aside` is a version before the document's own, which stays its text."""

    name = "docs.save"
    params_cls = SaveParams
    history_keys = ("id", "version", "new", "kept", "bytes", "added", "removed")

    def change(self, request: Request[SaveParams]) -> Outcome:
        p, documents = request.params, self.documents
        most = self.settings.max_text_bytes
        name = checked_name(p.name) if p.name is not None else None
        if p.name is not None:
            documents.unsaid(p.name)
        text = checked_text(p.text, most) if p.text is not None else None
        found = documents.to_change(p.doc, self.name)
        found.whole  # noqa: B018 - refused before the file is read
        if p.file is not None:
            text = outside.read(p.file, most).text
        with documents.to_write() as catalog:
            if p.from_version is not None:
                text = text_of(catalog, found, p.from_version)
            if p.aside:
                assert text is not None  # it was refused without one
                done = aside(catalog, found.id, checked_text(text, most), name)
            else:
                new = None if text is None else written(p, text, most)
                done = cut(catalog, found.id, new, name)
        warnings = documents.tell(found.id) if done.new else ()
        if done.kept is False:
            warnings += (not_kept(done.row),)
        elif done.wrote is not None:
            warnings += done.wrote.warnings
        return Outcome(report=saved(found, done), warnings=warnings, artifacts=(found.id,))


class NameVersion(DocsChange):
    """Give one of a document's versions a name, or another one than it has.

    The texts stay as they are: what was typed since that version is a draft still."""

    name = "docs.name_version"
    params_cls = NameVersionParams
    history_keys = ("id", "version")

    def change(self, request: Request[NameVersionParams]) -> Outcome:
        p, documents = request.params, self.documents
        documents.unsaid(p.name)
        name = checked_name(p.name)
        found = documents.to_change(p.doc, self.name)
        found.whole  # noqa: B018 - one made halfway has no versions, and says why
        with documents.to_write() as catalog, catalog.transaction():
            was = catalog.version(found.id, p.of_version)
            if was is None:
                raise no_version(found)
            catalog.name_version(found.id, p.of_version, name)
        report = {"id": found.id, "title": found.title, "version": p.of_version, "name": name}
        if was.name is not None:
            report["was_named"] = was.name
        return Outcome(report=report, artifacts=(found.id,))


# -- what it is -------------------------------------------------------------------------------


class Rename(DocsChange):
    """Give a document another title, and write it in the other documents that name this one.

    Each document whose text names it in a [[link]] says the new title then, as a new version of
    it; --dry-run lists them and changes nothing. One in the trash, and a tenant's that names a
    personal document, keep the old title: it goes on naming the document until another has it.
    Its own text, versions, tags and links stay as they are."""

    name = "docs.rename"
    params_cls = RenameParams
    history_keys = ("id", "changed", "dry_run")
    tables = {"documents": {"title": str, "links": int, "id": str}}

    def change(self, request: Request[RenameParams]) -> Outcome:
        p, documents = request.params, self.documents
        title = documents.new_title(p.to, self.name, "to")
        found = documents.to_change(p.doc, self.name)
        return renamed(documents, documents, found, title, dry_run=p.dry_run)


def renamed(
    documents: Documents, names: Titled[Any], found: Named, title: str, *, dry_run: bool
) -> Outcome:
    """Give a document or a library file (`names`) another title, and write it in the documents
    that say the old one."""
    report: Report = {"id": found.id, "title": title, "was": found.title}
    if dry_run:
        refuse_taken(names, found, title)
        left = unfinished(documents, of=found.id, saying=title)
        changed = links_left(documents, left)
        for one in naming(documents, found.id, found.title, title):
            changed[one.id] += one.links
        already = linked_already(
            documents, found.id, title, but=[one for each in left for one in each.left]
        )
        report |= renamed_report(documents, changed, dry_run=True)
        return Outcome(report=report, warnings=linked_already_warning(already, names.words.noun))
    # what an earlier rename left: links to this one, and those to another by the new title
    its = finish(documents, of=found.id)
    others = finish(documents, saying=title)
    already = linked_already(documents, found.id, title)
    change = begin(documents, found.id, title, naming(documents, found.id, found.title, title))
    try:
        rename(documents, found.id, title, found.title, names=names)
    except HandlerError:
        take_back(documents, change)
        raise
    done = change_texts(documents, change)
    warnings = linked_already_warning(already, names.words.noun)
    if done.why is not None:
        warnings += (not_all_changed(done),)
    # a link of `its` has the new title now too, and is one
    report |= renamed_report(documents, (its | done.changed) + others, dry_run=False)
    return Outcome(report=report, warnings=warnings, artifacts=(found.id,))


def refuse_taken(names: Titled[Any], found: Named, title: str) -> None:
    """What renaming it would refuse: DOCUMENT_EXISTS."""
    listed = found.about["status"] == "active"
    if (listed or names.keeps_title) and names.holder(title, but=found.id) is not None:
        raise taken(names, title, "Pick another title.", but=found.id)


def renamed_report(documents: Documents, links: Mapping[str, int], *, dry_run: bool) -> Report:
    titles = documents.titles(links)
    documents.unsaid(*titles.values())
    lines = [{"title": titles.get(id_, ""), "links": n, "id": id_} for id_, n in links.items()]
    lines.sort(key=lambda line: (str(line["title"]).casefold(), line["id"]))
    return {"changed": len(lines), "documents": lines, "dry_run": dry_run}


def linked_already_warning(many: int, what: str) -> tuple[Issue, ...]:
    if not many:
        return ()
    return (
        Issue(
            "TITLE_LINKED_ALREADY",
            f"{many} document(s) have a [[link]] by the new title already, which led to something "
            f"else or to nothing: it leads to this {what} now",
            "Another rename changes those links too, also one back to the old title. Where a text "
            "means something else of that name, say its type before it: [[scope:NAME]].",
        ),
    )


def not_all_changed(done: Done) -> Issue:
    assert done.why is not None  # something failed
    return Issue(
        "DOCUMENT_RENAME_UNFINISHED",
        f"the document has its new title, but {done.failed} document(s) still say the old one: "
        f"{done.why.message}",
        f"Their links lead to it all the same. Change them: {REPAIR}",
        done.why.category,
    )


class SetKind(DocsChange):
    """Make a document another kind; its text stays, unless it is still the old template."""

    name = "docs.set_kind"
    params_cls = KindParams
    history_keys = ("id", "kind", "was", "version", "new", "changed")

    def change(self, request: Request[KindParams]) -> Outcome:
        p, documents = request.params, self.documents
        kind = kind_named(p.kind)
        found = documents.to_change(p.doc, self.name)
        found.whole  # noqa: B018 - one made halfway has no text to look at
        was = found.kind
        done = begin_as(documents, found, kind) if kind != was else None
        self.context.dispatch("artifacts.update", id=found.id, kind=kind.name)
        now = documents.by_id(found.id)
        assert now is not None  # it was just changed
        first_stage(documents, now)
        report = {
            "id": found.id,
            "title": found.title,
            "kind": kind.name,
            "was": was.name,
            "changed": kind != was,
            "fields": now.fields,
            "version": now.whole.latest,
            "new": done is not None and done.new,
            "edit": now.whole.edit,
        }
        return Outcome(report=report, artifacts=(found.id,))


@dataclass(frozen=True)
class Beginning:
    """What an untouched document gets as its text: the template of its new kind, filled in as on
    the day it was made. `edit`: the edit of the text that was looked at, and `was` the version of
    the document that has it, or will have. `typed`: it is a draft still. `version`: the version of
    the level's own template that a design is made of by that."""

    text: str
    edit: int
    was: int
    typed: bool
    version: int | None


def begin_as(
    documents: Documents, found: Document, kind: Kind, templates: Mapping[str, InUse] | None = None
) -> Cut | None:
    """Make a text that is still the template of the document's kind the one of the new `kind`; None
    when it stays as it is. `templates`: those in use, when the caller read them."""
    after = beginning(documents, found, kind, templates or templates_in(documents))
    return None if after is None else make_anew(documents, found.id, after)


def make_anew(documents: Documents, id_: str, after: Beginning) -> Cut | None:
    """Give a document the text it starts from. The one it had is a version before that, also when
    it was typed there again: Undo goes back to it. None when the text was not made: someone wrote
    in it just now, and it stays, or gave it this very text."""
    with documents.to_write() as catalog:
        try:
            if after.typed:
                cut(catalog, id_, None, None)
            done = cut(catalog, id_, Text(text=after.text, base=after.edit), None)
        except HandlerError as exc:
            if exc.code != "DRAFT_STALE":
                raise
            return None
        if after.version is not None:  # its page compares with that
            catalog.begin_design(id_, SYSTEM.name, lines_of(SYSTEM), after.version)
    return done if done.new else None


def beginning(
    documents: Documents, found: Document, kind: Kind, templates: Mapping[str, InUse]
) -> Beginning | None:
    """What a document whose text is still the template's starts from as another kind; None when
    the text may be the owner's. It is the template's when it is the built-in one, or any version
    of the level's own filled in with what the document has now: one that was renamed since, or
    that was made for an initiative, keeps its text."""
    with documents.to_write() as catalog:
        held, first = catalog.current(found.id), catalog.version(found.id, 1)
        design = catalog.designs([found.id]).get(found.id)
        kept = template_of(found.kind) if design is None else design_template(design.template)
        was = kept if found.kind.name == DESIGN else template_of(found.kind)
        rows = catalog.template_versions(was.name, EVERY)
        to, version = templates[template_of(kind).name], None
        if kind.name == DESIGN and design is not None:  # it was one before: of the same template
            to = version_in(catalog, design_template(design.template), design.template_version)
        elif kind.name == DESIGN:
            version = to.version
    if held is None or first is None:  # deleted for good just now, or no longer whole
        return None
    title, day = found.title, clock.day_of(first.saved_at)
    began = {was.text, *(InUse(was, row).begins(title, day=day) for row in rows)}
    if found.kind.name == DESIGN:
        began.add(EARLIER)
    if held.text not in began:
        return None
    typed = held.row.draft_at is not None
    text, was = to.begins(title, day=day), held.row.latest + typed
    return Beginning(text, held.row.edit, was, typed, version)


class SetFields(DocsChange):
    """Set the fields a document's kind has: a decision's status, an idea's or design's stage.

    One that the level's own template added is set in the same way; with no value (outcome=), the
    document has it not set. One that the template has no more can only be cleared so."""

    name = "docs.set_fields"
    params_cls = FieldsParams
    history_keys = ("id", "kind", "state", "changed")

    def change(self, request: Request[FieldsParams]) -> Outcome:
        p, documents = request.params, self.documents
        if not p.fields:
            raise invalid("no field is given", "Pass one: --fields status=accepted")
        found = documents.to_change(p.doc, self.name)
        kind = kinds_in(templates_in(documents))[found.kind.name]
        found.whole  # noqa: B018 - one made halfway keeps no field
        documents.unsaid(*own_words(kind))
        was = found.fields
        with documents.to_write() as catalog:
            has = catalog.own_fields(found.id, kind.name)
            most = catalog.last_template(kind.name) if p.earlier else 0
            versions = catalog.template_versions(kind.name, most)
        documents.unsaid(*has, *has.values())
        earlier = [one for version in versions for one in fields_of(version.fields)]
        given = {n: value_given(kind, n, value, has, earlier) for n, value in p.fields.items()}
        own = {name: v for name, v in given.items() if name in kind.own or not kind.field(name)}
        kept = {name: value for name, value in given.items() if name not in {STAGE, *own}}
        with documents.to_write() as catalog, catalog.transaction():
            had = catalog.own_fields(found.id, kind.name)
            if kept:
                row = catalog.document(found.id)
                assert row is not None  # it was there, and only gc deletes one
                catalog.set_fields(found.id, {**row.fields, **kept})
            catalog.set_own_fields(found.id, kind.name, own)
            has = catalog.own_fields(found.id, kind.name)
        if STAGE in given:  # which says that it changed too
            warnings = set_stage(documents, found, given[STAGE])
        else:
            warnings = documents.tell(found.id)
        now = documents.by_id(found.id)
        assert now is not None  # it was just changed
        report = {
            "id": found.id,
            "title": found.title,
            "kind": kind.name,
            "fields": now.fields,
            "own_fields": has,
            "state": next(iter(now.fields.values()), None),
            "status": now.about["status"],
            "changed": now.fields != was or has != had,
        }
        return Outcome(report=report, warnings=warnings, artifacts=(found.id,))


HANDLERS = (
    New,
    Add,
    List,
    Show,
    Versions,
    Diff,
    KindsList,
    Settings,
    Draft,
    Place,
    Save,
    NameVersion,
    Rename,
    SetKind,
    SetFields,
)
