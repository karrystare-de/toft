"""Finding a library file, and changing what the owner says of it: its title, and where it came
from. Its tags, its description and its links are its artifact's, changed as any other's
(`toft artifacts tag`, `describe`, `link`)."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import HandlerError
from toft.core.personal import PREFIX, from_tenant, own_part
from toft.core.search import check_limit
from toft.core.sizes import human_size
from toft.dispatch import Outcome, Request
from toft_docs.documents import restore_by
from toft_docs.handlers import renamed
from toft_docs.library import (
    LibraryChange,
    LibraryFile,
    LibraryFiles,
    LibraryRead,
    Shelf,
    checked_source,
)
from toft_docs.library_catalog import LibraryRow
from toft_docs.library_params import (
    LIBRARY_FILE,
    LibraryListParams,
    LibraryRenameParams,
    LibrarySourceParams,
    ReadLibraryParams,
)
from toft_docs.library_titles import LibraryTitles
from toft_docs.listing import levels_read

LINE = {
    "title": str,
    "kind": str,
    "type": str,
    "size": str,
    "tags": list,
    "links": int,
    "status": str,
    "added_at": str,
    "updated": str,
    "restore_by": str,
    "missing": bool,
    "bytes": int,
    "name": str,
    "source": str,
    "level": str,
    "id": str,
}
type Line = dict[str, Any]


class LibraryList(LibraryRead):
    """List the library's files, the last changed first: the tenant's and, from it, personal's."""

    name = "docs.library_list"
    params_cls = LibraryListParams
    tables = {"files": LINE}

    def on_handle(self, request: Request[LibraryListParams]) -> Outcome:
        p = request.params
        check_limit(p.limit)
        lines: list[Line] = []
        warnings: list[Issue] = []
        for personal in levels_read(from_tenant(self.library.tenant), p.level):
            try:
                lines += self.level_lines(p, personal, warnings)
            except HandlerError as exc:
                if not personal:
                    raise
                message = f"personal's library files are left out: {exc.message}"
                warnings.append(Issue(exc.code, message, exc.hint, exc.category))
        lines.sort(key=lambda one: (one["updated"], one["id"]), reverse=True)
        del lines[p.limit :]
        return Outcome(
            report={"files": lines}, warnings=tuple(warnings), metrics={"files": len(lines)}
        )

    def level_lines(
        self, p: LibraryListParams, personal: bool, warnings: list[Issue]
    ) -> list[Line]:
        """One level's part of the list."""
        catalog = self.library.catalog(personal=personal)
        rows: dict[str, LibraryRow] = {}
        if catalog is not None:
            with catalog:
                rows = {row.id: row for row in catalog.library_files()}
        gone = {id_ for id_, row in rows.items() if row.trashed_at is not None}
        if p.status == "trashed":
            found = self.artifacts(p, personal, "all", sorted(gone), warnings) if gone else []
        else:
            here = self.artifacts(p, personal, p.status, None, warnings, more=len(gone))
            found = [one for one in here if own_part(one["id"]) not in gone]
        lines = [(one, rows.get(own_part(one["id"]))) for one in found[: p.limit]]
        shelf = Shelf(self.context, personal=personal)
        there = shelf.there([row.stored for _, row in lines if row is not None])
        return [line(one, row, there) for one, row in lines]

    def artifacts(
        self,
        p: LibraryListParams,
        personal: bool,
        status: str,
        ids: list[str] | None,
        warnings: list[Issue],
        more: int = 0,
    ) -> list[dict[str, Any]]:
        found = self.context.dispatch(
            "artifacts.find",
            type=LIBRARY_FILE,
            kind=p.kind,
            name=(PREFIX if personal else "") + own_part(p.title) if p.title else None,
            tags=p.tags or [],
            status=status,
            level="personal" if personal or not from_tenant(self.library.tenant) else "tenant",
            limit=p.limit + more,  # those in the trash take the place of none
            wide=True,
            ids=ids,
        )
        warnings += found.warnings
        return list(found.report["artifacts"])


def line(one: dict[str, Any], row: LibraryRow | None, there: Collection[str]) -> Line:
    """A library file as a list shows it. With no row, adding it stopped halfway: it has no file.
    `there`: the stored files that are."""
    trashed = row.trashed_at if row is not None else None
    return {
        "title": one["name"],
        "kind": one["kind"],
        "type": row.type.words(row.name) if row is not None else None,
        "size": human_size(row.bytes) if row is not None else None,
        "tags": one["tags"].split(", ") if one["tags"] else [],
        "links": one["links"],
        "status": "trashed" if trashed is not None else one["status"],
        "added_at": row.added_at if row is not None else None,
        "updated": one["updated_at"],
        "restore_by": stamp(restore_by(trashed)) if trashed is not None else None,
        "missing": row is None or row.stored not in there,
        "bytes": row.bytes if row is not None else None,
        "name": row.name if row is not None else None,
        "source": row.source if row is not None else None,
        "level": one["level"],
        "id": one["id"],
    }


class LibraryShow(LibraryRead):
    """Show what the library keeps of a file: its type and size, its source, and where it is."""

    name = "docs.library_show"
    params_cls = ReadLibraryParams

    def on_handle(self, request: Request[ReadLibraryParams]) -> Outcome:
        found = self.library.named(request.params.file)
        return Outcome(report=details(self.library, found))


def details(library: LibraryFiles, found: LibraryFile) -> dict[str, Any]:
    """A library file for people: `missing` when its stored file is gone, `changed` when that is no
    longer the one that was added."""
    row, about, tenant = found.whole, found.about, library.tenant
    shelf = Shelf(library.context, personal=found.personal)
    missing = shelf.file(row.stored) is None
    return {
        "id": found.ref,
        "title": found.title,
        "kind": row.type.kind,
        "type": row.type.words(row.name),
        "name": row.name,
        "bytes": row.bytes,
        "size": human_size(row.bytes),
        "source": row.source,
        "tags": list(about["tags"]),
        "description": about["description"],
        "embed": library.embed(found.id, found.title, personal=found.personal),
        "path": shelf.shown(row.stored),
        "missing": missing,
        "changed": not missing and shelf.changed(row),
        "level": "personal" if found.personal or not from_tenant(tenant) else "tenant",
        "read_only": found.personal or tenant.read_only or tenant.archived,
        "status": "trashed" if row.trashed_at is not None else about["status"],
        "restore_by": stamp(restore_by(row.trashed_at)) if row.trashed_at is not None else None,
        "deleted_at": row.trashed_at,
        "added_at": row.added_at,
        "updated_at": about["updated_at"],
    }


class LibraryRename(LibraryChange):
    """Give a library file another title, and write it in the documents that show or name it.

    Each document that says ![[OLD TITLE]] or [[OLD TITLE]] says the new one then, as a new
    version of it; --dry-run lists them and changes nothing. The stored file keeps its name."""

    name = "docs.library_rename"
    params_cls = LibraryRenameParams
    history_keys = ("id", "changed", "dry_run")
    tables = {"documents": {"title": str, "links": int, "id": str}}

    def change(self, request: Request[LibraryRenameParams]) -> Outcome:
        p = request.params
        title = self.library.new_title(p.to, self.name, "to")
        found = self.library.to_change(p.file, self.name)
        titles = LibraryTitles(self.library, self.documents)
        titles.refuse_taken(title, "Pick another title.", but=found.id)
        titles.refuse_shown(
            title, take_over=p.take_over, otherwise="pick another title", of=found.id
        )
        done = renamed(self.documents, self.library, found, title, dry_run=p.dry_run)
        shared = self.shared(title) if found.about["status"] == "active" else ()
        return replace(done, warnings=(*done.warnings, *shared))


class LibrarySetSource(LibraryChange):
    """Say where a library file came from."""

    name = "docs.library_set_source"
    params_cls = LibrarySourceParams
    history_keys = ("id", "changed")

    def change(self, request: Request[LibrarySourceParams]) -> Outcome:
        p = request.params
        source = checked_source(p.source)
        found = self.library.to_change(p.file, self.name)
        was = found.whole.source
        changed = source != was
        if changed:
            with self.library.to_write() as catalog:
                catalog.set_library_source(found.id, source)
        report = {"id": found.id, "title": found.title, "source": source, "was": was}
        report["changed"] = changed
        warnings = self.library.tell(found.id) if changed else ()
        return Outcome(report=report, warnings=warnings, artifacts=(found.id,))


HANDLERS = (LibraryList, LibraryShow, LibraryRename, LibrarySetSource)
