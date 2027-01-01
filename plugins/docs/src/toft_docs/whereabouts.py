"""`docs.whereabouts`: whether a document, or a file of the library, is in the trash, for the page
of its artifact, for what is pinned and was opened last, and before somebody makes it active.

A template of the level's own has no trash. Going back to the built-in one archives it and keeps
every version, so it is there, and active again it is used again. One without a version is gone: its
first save stopped before it had a text. A built-in one has no artifact: it is
there by its name."""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from toft.core.ages import stamp
from toft.dispatch import Outcome, Request, Where, Whereabouts, WhereaboutsParams
from toft_docs import clock
from toft_docs.base import DocsRead
from toft_docs.catalog import DocsCatalog
from toft_docs.documents import restore_by
from toft_docs.templates import TEMPLATES

THERE, GONE = Whereabouts(Where.THERE), Whereabouts(Where.GONE)


class WhereIs(DocsRead):
    """Where documents, library files and templates are: there, in the trash, or gone.

    Of one in the trash, until when it is restored and by which command."""

    name = "docs.whereabouts"
    params_cls = WhereaboutsParams
    hidden = True

    def on_handle(self, request: Request[WhereaboutsParams]) -> Outcome:
        p = request.params
        catalog = self.documents.catalog(personal=p.personal) if p.ids else None
        with catalog or contextlib.nullcontext() as cat:
            of = (lambda _: GONE) if cat is None else kept_in(cat)
            return Outcome(report=p.told(of, lambda kind: THERE if kind in TEMPLATES else GONE))


def kept_in(catalog: DocsCatalog) -> Callable[[str], Whereabouts]:
    """Where what the catalog has a row of is, by its artifact's id."""
    templates = catalog.own_templates()

    def of(id_: str) -> Whereabouts:
        file = catalog.library_file(id_)
        row = file or catalog.document(id_)
        if row is None:
            return THERE if id_ in templates else GONE
        if row.trashed_at is None:
            return THERE
        until = restore_by(row.trashed_at)
        restore = f"toft docs {'restore' if file is None else 'library-restore'} {id_}"
        in_time = clock.now() <= until
        return Whereabouts(Where.TRASH, stamp(until), restore if in_time else None)

    return of
