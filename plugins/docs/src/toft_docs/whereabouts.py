"""`docs.whereabouts`: whether a document, or a file of the library, is in the trash, for the page
of its artifact, and before somebody makes that active.

A template of the level's own has no trash. Going back to the built-in one archives it and keeps
every version, so it is there, and active again it is used again. One without a version is gone: its
first save stopped before it had a text."""

from __future__ import annotations

from toft.core.ages import stamp
from toft.dispatch import Outcome, Request, Where, Whereabouts, WhereaboutsParams
from toft_docs import clock
from toft_docs.base import DocsRead
from toft_docs.documents import restore_by


class WhereIs(DocsRead):
    """Where a document, a library file or a template is: there, in the trash, or gone.

    Of one in the trash, until when it is restored and by which command."""

    name = "docs.whereabouts"
    params_cls = WhereaboutsParams
    hidden = True

    def on_handle(self, request: Request[WhereaboutsParams]) -> Outcome:
        id_ = request.params.id
        return Outcome(report={"id": id_, **self.of(id_).report()})

    def of(self, id_: str) -> Whereabouts:
        catalog = self.documents.catalog()
        if catalog is None:
            return Whereabouts(Where.GONE)
        with catalog:
            file = catalog.library_file(id_)
            row = file or catalog.document(id_)
            if row is None and id_ in catalog.own_templates():
                return Whereabouts(Where.THERE)
        if row is None:
            return Whereabouts(Where.GONE)
        if row.trashed_at is None:
            return Whereabouts(Where.THERE)
        until = restore_by(row.trashed_at)
        restore = f"toft docs {'restore' if file is None else 'library-restore'} {id_}"
        in_time = clock.now() <= until
        return Whereabouts(Where.TRASH, stamp(until), restore if in_time else None)
