"""The docs operations. Every one runs in main, on the catalogs of the call's level.

**Two catalogs.** A document's title, kind, stage, tags and status are its artifact's; its text,
its versions and its draft are in the docs catalog. An operation that changes both changes one,
then the other, in an order whose half `docs.doctor` finds and mends, and never calls the other
module while it holds its own catalog's lock.

**What run history keeps** of a call is ids, version numbers and counts. A title, a text, a diff, a
tag and a file's name are the owner's words: no run, log or error message holds one.

`docs.draft` and the reads are never recorded: a page sends a draft every few seconds."""

from __future__ import annotations

from typing import Any

from toft.contracts import Issue, Status
from toft.core.ages import stamp
from toft.core.diff import text_diff
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import from_tenant, personal_part, refuse_change
from toft.core.search import check_limit
from toft.dispatch import Handler, Outcome, Request
from toft_docs import outside
from toft_docs.catalog import DocsCatalog, VersionRow
from toft_docs.configs import DocsConfig
from toft_docs.documents import Document, Documents, checked_title, exists_error, restore_by
from toft_docs.kinds import KINDS, STAGE, KindField, kind_named
from toft_docs.listing import LINE, listed
from toft_docs.making import NewDocument, make
from toft_docs.params import (
    AddParams,
    DiffParams,
    DraftParams,
    FieldsParams,
    KindParams,
    ListParams,
    NewParams,
    RenameParams,
    SaveParams,
    ShowParams,
    VersionsParams,
    Writing,
    invalid,
)
from toft_docs.writing import Cut, Text, checked_name, checked_text, cut, draft

type Report = dict[str, Any]
VERSION = {
    "version": int,
    "name": str,
    "saved_at": str,
    "bytes": int,
    "added": int,
    "removed": int,
}


class DocsHandler(Handler):
    module = "docs"

    @property
    def documents(self) -> Documents:
        return Documents(self.context)

    @property
    def settings(self) -> DocsConfig:
        config = self.context.config
        assert isinstance(config, DocsConfig)  # the spec's config_cls
        return config


class DocsRead(DocsHandler):
    """Base of what only reads: it makes no catalog, and is never recorded."""

    safety_tier = "S0"
    reads_only = True
    recorded = False


class DocsChange(DocsHandler):
    safety_tier = "S1"


# -- making one -------------------------------------------------------------------------------


class New(DocsChange):
    """Write a new document: a note from its template, or any other kind, or your own text."""

    name = "docs.new"
    params_cls = NewParams
    history_keys = ("id", "kind", "version", "bytes")

    def on_handle(self, request: Request[NewParams]) -> Outcome:
        p, documents = request.params, self.documents
        kind = kind_named(p.kind)
        text = kind.template if p.text is None else p.text
        new = NewDocument(
            title=checked_title(p.title),
            kind=kind,
            text=checked_text(text, self.settings.max_text_bytes),
            tags=p.tags,
            description=p.description,
        )
        id_ = make(documents, new)
        return Outcome(report=made(documents, id_), artifacts=(id_,))


class Add(DocsChange):
    """Make a document of a text file from outside toft: a copy of it, or the file moved in."""

    name = "docs.add"
    params_cls = AddParams
    history_keys = ("id", "kind", "version", "bytes", "moved")

    def on_handle(self, request: Request[AddParams]) -> Outcome:
        p, documents = request.params, self.documents
        most = self.settings.max_text_bytes
        kind = kind_named(p.kind)
        documents.unsaid(p.file.name, stem(p.file.name))
        title = checked_title(p.title if p.title is not None else stem(p.file.name))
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
            left = outside.delete(p.file, file, held, most)
            kept = () if left is None else (left,)
        report["moved"] = p.mode == "move" and not kept
        status = Status.PARTIAL if kept else Status.SUCCESS
        return Outcome(status=status, report=report, errors=kept, artifacts=(id_,))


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
        row = found.whole
        with reading(documents, found) as catalog:
            row = catalog.document(found.id) or row  # its text and its edit from one moment
            version = p.from_version
            if version is None and row.draft_at is None:
                version = row.latest
            text = catalog.current(row) if version is None else text_of(catalog, found, version)
            count = catalog.count(found.id)
        trashed = row.trashed_at
        report = {
            "id": found.ref,
            "title": found.title,
            "kind": found.kind.name,
            "fields": found.fields,
            "tags": list(found.about["tags"]),
            "description": found.about["description"],
            "level": "personal" if found.personal or not from_tenant(documents.tenant)
            else "tenant",
            "read_only": found.personal or documents.tenant.read_only or documents.tenant.archived,
            "status": "trashed" if trashed is not None else found.about["status"],
            "restore_by": stamp(restore_by(trashed)) if trashed is not None else None,
            "created_at": found.about["created_at"],
            "updated_at": found.about["updated_at"],
            "version": version,
            "latest": row.latest,
            "versions": count,
            "draft": row.draft_at is not None,
            "draft_at": row.draft_at,
            "edit": row.edit,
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
        latest = found.whole.latest
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "VERSION_NOT_FOUND",
            "that document has no such version",
            f"It has versions 1 to {latest}: toft docs versions {found.ref}",
        )
    return text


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


def version_line(row: VersionRow) -> Report:
    return {key: getattr(row, key) for key in VERSION}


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
    """List the kinds of document: what each is for, its template, and the fields it has."""

    name = "docs.kinds"
    tables = {"kinds": {"name": str, "about": str, "fields": list, "template": str}}

    def on_handle(self, request: Request) -> Outcome:
        rows = [
            {
                "name": kind.name,
                "about": kind.about,
                "fields": [field.line() for field in kind.fields],
                "template": kind.template,
            }
            for kind in KINDS.values()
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
    """Autosave a document's text as its one draft; docs save keeps it as a version.

    It is made to be called every few seconds: it takes the id alone, adds nothing to run
    history, and changes one row. A text that comes after a later one of its writer's is not
    kept, and the report says so."""

    name = "docs.draft"
    params_cls = DraftParams
    recorded = False

    def on_handle(self, request: Request[DraftParams]) -> Outcome:
        p, documents = request.params, self.documents
        personal = personal_part(p.id)
        refuse_change(personal is not None and from_tenant(documents.tenant), self.name)
        id_ = p.id if personal is None else personal
        new = written(p, p.text, self.settings.max_text_bytes)
        with documents.to_write() as catalog:
            done = draft(catalog, id_, new)
        report = {
            "id": id_,
            "kept": done.kept,
            "edit": done.row.edit,
            "draft": done.row.draft_at is not None,
            "draft_at": done.row.draft_at,
            "latest": done.row.latest,
        }
        return Outcome(report=report)


class Save(DocsChange):
    """Keep a document's draft as a version, or a text, a file's or an earlier version's.

    What changes nothing makes no version; a name given then goes to the last one."""

    name = "docs.save"
    params_cls = SaveParams
    history_keys = ("id", "version", "new", "kept", "bytes", "added", "removed")

    def on_handle(self, request: Request[SaveParams]) -> Outcome:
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
            new = None if text is None else written(p, text, most)
            done = cut(catalog, found.id, new, name)
        warnings = documents.tell(found.id) if done.new else ()
        return Outcome(report=saved(found, done), warnings=warnings, artifacts=(found.id,))


def saved(found: Document, done: Cut) -> Report:
    """What a save's report says of the version it kept."""
    report = {
        "id": found.id,
        "title": found.title,
        **version_line(done.version),
        "new": done.new,
        "kept": done.kept is not False,
        "edit": done.row.edit,
    }
    if done.draft_kept_as is not None:
        report["draft_kept_as"] = done.draft_kept_as
    if done.was_named is not None:
        report["was_named"] = done.was_named
    return report


# -- what it is -------------------------------------------------------------------------------


class Rename(DocsChange):
    """Give a document another title; its versions, tags and links stay with it."""

    name = "docs.rename"
    params_cls = RenameParams
    history_keys = ("id",)

    def on_handle(self, request: Request[RenameParams]) -> Outcome:
        p, documents = request.params, self.documents
        title = checked_title(p.to, "to")
        found = documents.to_change(p.doc, self.name)
        rename(documents, found.id, title)
        report = {"id": found.id, "title": title, "was": found.title}
        return Outcome(report=report, artifacts=(found.id,))


def rename(documents: Documents, id_: str, title: str) -> None:
    documents.with_title(title)  # a refusal would name the one that has it
    try:
        documents.context.dispatch("artifacts.rename", id=id_, name=title)
    except HandlerError as exc:
        if exc.code != "ARTIFACT_EXISTS":
            raise
        raise taken(documents, title, "Pick another title.") from None


def taken(documents: Documents, title: str, otherwise: str) -> HandlerError:
    active = [r["id"] for r in documents.with_title(title) if r["status"] == "active"]
    return exists_error(active[0] if active else None, otherwise)


class SetKind(DocsChange):
    """Make a document another kind; its text stays, unless it is still the old template."""

    name = "docs.set_kind"
    params_cls = KindParams
    history_keys = ("id", "kind", "was", "version", "new")

    def on_handle(self, request: Request[KindParams]) -> Outcome:
        p, documents = request.params, self.documents
        kind = kind_named(p.kind)
        found = documents.to_change(p.doc, self.name)
        row, was = found.whole, found.kind
        done = None
        with documents.to_write() as catalog:
            if kind != was and catalog.current(row) == was.template:
                try:
                    done = cut(catalog, found.id, Text(text=kind.template, base=row.edit), None)
                except HandlerError as exc:
                    if exc.code != "DRAFT_STALE":  # else someone wrote in it just now: it stays
                        raise
        dispatch = documents.context.dispatch
        dispatch("artifacts.update", id=found.id, kind=kind.name)
        stage = kind.field(STAGE)
        if stage is not None and found.about["stage"] is None:
            dispatch("artifacts.set_stage", id=found.id, stage=stage.default)
        now = documents.by_id(found.id)
        assert now is not None  # it was just changed
        report = {
            "id": found.id,
            "title": found.title,
            "kind": kind.name,
            "was": was.name,
            "fields": now.fields,
            "version": now.whole.latest,
            "new": done is not None and done.new,
            "edit": now.whole.edit,
        }
        return Outcome(report=report, artifacts=(found.id,))


class SetFields(DocsChange):
    """Set the fields a document's kind has: a decision's status, an idea's or design's stage."""

    name = "docs.set_fields"
    params_cls = FieldsParams
    history_keys = ("id", "kind", "state")

    def on_handle(self, request: Request[FieldsParams]) -> Outcome:
        p, documents = request.params, self.documents
        if not p.fields:
            raise invalid("no field is given", "Pass one: --fields status=accepted")
        found = documents.to_change(p.doc, self.name)
        kind = found.kind
        found.whole  # noqa: B018 - one made halfway keeps no field
        given = {name: field_value(found, name, value) for name, value in p.fields.items()}
        kept = {name: value for name, value in given.items() if name != STAGE}
        if kept:
            with documents.to_write() as catalog, catalog.transaction():
                row = catalog.document(found.id)
                assert row is not None  # it was there, and only gc deletes one
                catalog.set_fields(found.id, {**row.fields, **kept})
        if STAGE in given:  # which says that it changed too
            documents.context.dispatch("artifacts.set_stage", id=found.id, stage=given[STAGE])
        warnings = documents.tell(found.id) if STAGE not in given else ()
        now = documents.by_id(found.id)
        assert now is not None  # it was just changed
        report = {
            "id": found.id,
            "title": found.title,
            "kind": kind.name,
            "fields": now.fields,
            "state": next(iter(now.fields.values())),
            "status": now.about["status"],
        }
        return Outcome(report=report, warnings=warnings, artifacts=(found.id,))


def field_value(found: Document, name: str, value: str) -> str:
    """`value` as the field `name` of the document's kind takes it; INVALID_PARAMS for a field
    the kind hasn't, or a value the field doesn't take."""
    kind = found.kind
    field = kind.field(name)
    if field is None:
        has = "; ".join(described(f) for f in kind.fields)
        raise invalid(
            f"a {kind.name} has no such field",
            f"Its fields: {has}."
            if has
            else f"A {kind.name} has no fields of its own; a "
            "decision has a status, an idea and a design a stage (toft docs kinds).",
        )
    plain = value.strip().casefold().replace(" ", "_").replace("-", "_")
    if plain not in field.choices:
        raise invalid(f"`{field.name}` does not take that value", f"Pass {described(field)}.")
    return plain


def described(field: KindField) -> str:
    return f"{field.name}={'|'.join(field.choices)}"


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
    Save,
    Rename,
    SetKind,
    SetFields,
)
