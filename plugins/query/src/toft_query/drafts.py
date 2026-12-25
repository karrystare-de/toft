"""What was typed and is not saved: the draft of a query, or of the new one (`NEW`), one of each at
a level.

**Nothing typed is lost, and nothing replaced unnoticed.** A text that takes the place of another
was made from it, or is a newer one of the same writer (`toft.dispatch.writing`); any other is
refused as DRAFT_STALE, and nothing changes. Where there is no draft, any text is taken but a late
one, which was sent before the one that was saved or thrown away.

**It is no revision.** It is kept as it is typed, half a statement too: nothing reads its binds, no
search finds it, and nothing but its page and `query.typed` gives it. A save that kept the text it
was typed as drops it in the same transaction (`saved_as`), so no crash falls between the two.

**No password.** A text that holds a credential is not kept, as no revision would be. Until then
the draft may have held the beginning of it, so that goes too, unless the credential came whole in
what is new, as a pasted one does."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import UTC, datetime
from os.path import commonprefix

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import holds_unmistakable_credential
from toft.dispatch.writing import Writing, follows, is_late
from toft_query.catalog import DraftRow, QueryCatalog, Typed, digest
from toft_query.credentials import holds_credential

NEW = "new"  # what a query that is not there yet is called: no id is a word
SAID_MAX = 10_000  # bytes of a new query's name, and of its description


@dataclass(frozen=True)
class Kept:
    """What became of a text: whether the draft is that text now, or is dropped as it asked, and
    the draft's row. `late`: a later one of its writer's was there."""

    row: DraftRow
    late: bool = False
    kept: bool = True


def keep(
    catalog: QueryCatalog, of: str, typed: Typed | None, sent: Writing, engine: str | None
) -> Kept:
    """Make `typed` the draft, or drop the one there is (None), by the rules above. `engine` is
    what its SQL is read as."""
    secret = typed is not None and _holds_credential(typed, engine)
    with catalog.transaction():
        row = catalog.draft(of)
        if typed is not None and _is_nothing_new(catalog, of, typed):
            typed = None
        if is_late(sent, row):
            return Kept(row, late=True, kept=row.typed == typed)
        same = row.typed == typed
        if row.typed is not None and not (same or follows(sent, row) or sent.base == row.edit):
            raise _stale(row)
        if secret:
            begun = row.typed is not None and not _came_whole(row.typed, typed, engine)
            _put(catalog, row, None if begun else row.typed, sent)
        elif not same or follows(sent, row) or row.typed is None:
            _put(catalog, row, typed, sent)
        now = catalog.draft(of)
    if secret:
        if begun:
            catalog.empty_log()  # it is overwritten in the file, and the log still has it
        raise _credential(begun)
    return Kept(now)


def saved_as(catalog: QueryCatalog, of: str, sql: str, sent: Writing) -> None:
    """The text `sql` is a revision now: drop the draft it was typed as. Another's draft stays, and
    so does what its writer typed since. Run it in the transaction that made the revision."""
    row = catalog.draft(of)
    typed = row.typed
    if is_late(sent, row):
        if typed is not None and typed.sql == sql:  # a page that closed sent it once more
            catalog.put_draft(
                dataclasses.replace(row, edit=row.edit + 1, typed=None, typed_at=None)
            )
        return
    if typed is None or typed.sql == sql or follows(sent, row) or sent.base == row.edit:
        _put(catalog, row, None, sent)


def late(of: str, row: DraftRow) -> Issue:
    """The warning for a text that came late."""
    return Issue(
        "TEXT_NOT_KEPT",
        "the text was not kept: its writer sent a later one, a save or a discard before it",
        f"See the draft there is: toft query typed {of}. To write over it, send the text with a "
        f"number above {row.number}, or as a new writer.",
    )


def _put(catalog: QueryCatalog, row: DraftRow, typed: Typed | None, sent: Writing) -> None:
    """Make `typed` the text of the draft `row`, written by `sent`'s writer."""
    if typed != row.typed:
        at = None if typed is None else stamp(datetime.now(UTC))
        row = dataclasses.replace(row, edit=row.edit + 1, typed=typed, typed_at=at)
    elif row.edit == 0 and sent.writer is None:
        return  # there was none, and nobody's later text is to be told from an older one
    catalog.put_draft(dataclasses.replace(row, writer=sent.writer, number=sent.number))


def _is_nothing_new(catalog: QueryCatalog, of: str, typed: Typed) -> bool:
    """Whether the text is what is saved: the query's latest revision's, or that of the one it was
    made from. Of a new query, whether nothing was typed."""
    if of == NEW:
        said = (typed.sql, typed.name, typed.description)
        return not any(text and text.strip() for text in said)
    query = catalog.entry(of)
    held = catalog.holding(of, digest(typed.sql.encode("utf-8")))
    return query is not None and held is not None and held.rev in (query.latest, typed.after)


def _holds_credential(typed: Typed, engine: str | None) -> bool:
    beside = (typed.name or "", typed.description or "")
    return any(map(holds_unmistakable_credential, beside)) or holds_credential(
        typed.sql, engine or ""
    )


def _came_whole(was: Typed, now: Typed | None, engine: str | None) -> bool:
    """Whether what was put into the SQL of `was` to make `now` holds the credential by itself, so
    `was` has none of it."""
    assert now is not None  # it holds one
    a, b = was.sql, now.sql
    start = len(commonprefix((a, b)))
    end = len(commonprefix((a[start:][::-1], b[start:][::-1])))
    return holds_credential(b[start : len(b) - end], engine or "")


def _stale(row: DraftRow) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "DRAFT_STALE",
        f"another text was typed meanwhile (at {row.typed_at}), so it was not written over",
        f"Nothing is lost: see it (toft query typed {row.of}), and then send yours, or the two "
        f"put together, with --base {row.edit}.",
    )


def _credential(begun: bool) -> HandlerError:
    went = ", and the draft there was is thrown away: it may hold the beginning of it"
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "SECRET_IN_TEXT",
        "the text holds what looks like a password or a token: it was not kept"
        + (went if begun else ""),
        "Take it out: a query runs with a profile, whose secret stays in the vault, and a value "
        "it needs is a bind.",
    )
