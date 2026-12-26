"""What was typed and is not saved: the draft of a query, or of the new one (`NEW`), one of each at
a level; and the text of the console's Scratch page (`SCRATCH`), which is of no query and is never
saved as one: a save takes a statement along and leaves it as it is.

**Nothing typed is lost, and nothing replaced unnoticed.** A text that takes the place of another
was made from it, or is a newer one of the same writer (`toft.dispatch.writing`); any other is
refused as DRAFT_STALE, and nothing changes. Where there is no draft, any text is taken but a late
one, which was sent before the one that was saved or thrown away.

**It is no revision.** It is kept as it is typed, half a statement too: nothing reads its binds, no
search finds it, and nothing but its page and `query.typed` gives it. A save that kept the text it
was typed as drops it in the same transaction (`saved_as`), so no crash falls between the two.

**No password.** What holds a credential is not kept, as in no revision: the lines of the SQL that
it stands on, or a whole name or description. The rest is the draft, so a password that is typed
slowly costs its own line and no more, and what was kept of it before goes with that line. When
the rest holds one too, or nothing is left, the text is refused. The draft of before then goes, as
it may hold the beginning of it, unless the credential came whole in what is new, as a pasted one
does."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from os.path import commonprefix

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.named import NamedArtifact, ranges
from toft.dispatch.writing import Writing, follows, goes_over, is_late
from toft_query.catalog import DraftRow, QueryCatalog, Typed, digest
from toft_query.credentials import credential_lines, holds_credential, with_credentials

NEW = "new"  # what a query that is not there yet is called: no id is a word
SCRATCH = "scratch"  # the text of the Scratch page
OF_NO_QUERY = (NEW, SCRATCH)
SAID_MAX = 10_000  # bytes of a new query's name, and of its description
A_SECRET = "what looks like a password or a token"
TAKE_IT_OUT = (
    "Take it out: a query runs with a profile, whose secret stays in the vault, and a value it "
    "needs is a bind."
)


@dataclass(frozen=True)
class Kept:
    """What became of a text: whether the draft is that text now, or is dropped as it asked, and
    the draft's row. `late`: a later one of its writer's was there, or this very one. `left_out`:
    what of it is not kept, as it holds a credential."""

    row: DraftRow
    late: bool = False
    kept: bool = True
    left_out: LeftOut | None = None


@dataclass(frozen=True)
class LeftOut:
    """What of a text holds a credential: lines of its SQL, from 1, and names of what is beside."""

    lines: tuple[int, ...] = ()
    texts: tuple[str, ...] = ()

    @property
    def issue(self) -> Issue:
        """The warning that the draft has none of it."""
        many = len(self.lines) > 1
        what = [f"line{'s' if many else ''} {ranges(self.lines)}"] if self.lines else []
        what += [f"the {name}" for name in self.texts]
        some = many or len(what) > 1
        return Issue(
            "SECRET_IN_TEXT",
            f"{' and '.join(what)} {'hold' if some else 'holds'} {A_SECRET}: the draft is kept "
            f"without {'them' if some else 'it'}",
            TAKE_IT_OUT,
        )


def keep(
    catalog: QueryCatalog,
    of: str,
    typed: Typed | None,
    sent: Writing,
    engine: str | None,
    called: Callable[[str], NamedArtifact | None],
) -> Kept:
    """Make `typed` the draft, or drop the one there is (None), by the rules above. `engine` is
    what its SQL is read as; `called` gives the active query of a name."""
    rest, left_out = (None, None) if typed is None else _without_credentials(typed, engine)
    looked: set[str] = set()  # the queries that hold the text of a new one, when it was asked
    is_saved = False  # as one of them, under its name
    while True:
        with catalog.transaction():
            holders = _holders(catalog, of, rest)
            if holders <= looked:
                done, went = _change(catalog, of, typed, rest, left_out, sent, engine, is_saved)
                break
        # names are another catalog's, and no call is made in a transaction
        looked, is_saved = holders, _is_that_one(rest, holders, called)
    if went and left_out is not None:
        catalog.empty_log()  # it is overwritten in the file, and the log still has it
    if done is None:
        raise _credential(went)
    return done


def _change(
    catalog: QueryCatalog,
    of: str,
    typed: Typed | None,
    rest: Typed | None,
    left_out: LeftOut | None,
    sent: Writing,
    engine: str | None,
    is_saved: bool,
) -> tuple[Kept | None, bool]:
    """Do it, in a transaction: what became of the text, None when it is refused, and whether the
    text of before went."""
    row = catalog.draft(of)
    whole = left_out is not None and _came_whole(row.typed, typed, engine)
    refused = left_out is not None and (rest is None or _nothing_left(of, rest, whole))
    if rest is not None and (is_saved or _is_nothing_new(catalog, of, rest)):
        rest = None
    same = not refused and row.typed == rest
    if is_late(sent, row):
        return Kept(row, late=True, kept=same, left_out=left_out if same else None), False
    if row.typed is not None and not (same or goes_over(sent, row)):
        raise _stale(row)
    if refused:
        _put(catalog, row, row.typed if whole else None, sent)
    elif not same or follows(sent, row) or row.typed is None:
        _put(catalog, row, rest, sent)
    now = catalog.draft(of)
    went = row.typed is not None and now.typed != row.typed
    return None if refused else Kept(now, left_out=left_out), went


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
    if typed is None or typed.sql == sql or goes_over(sent, row):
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
    """Make `typed` the text of the draft `row`, written by `sent`'s writer. When one who names no
    writer drops it, as from a terminal, the last one stays known: a page's older text may come."""
    if typed == row.typed and sent.writer is None:
        return
    if typed != row.typed:
        at = None if typed is None else stamp(datetime.now(UTC))
        row = dataclasses.replace(row, edit=row.edit + 1, typed=typed, typed_at=at)
    if typed is not None or sent.writer is not None:
        row = dataclasses.replace(row, writer=sent.writer, number=sent.number)
    catalog.put_draft(row)


def _is_nothing_new(catalog: QueryCatalog, of: str, typed: Typed) -> bool:
    """Whether the text is what is saved: the query's latest revision's, or that of the one it was
    made from. Of no query, whether nothing was typed."""
    if of in OF_NO_QUERY:
        said = (typed.sql, typed.name, typed.description)
        return not any(text and text.strip() for text in said)
    query = catalog.entry(of)
    held = catalog.holding(of, _digest(typed))
    return query is not None and held is not None and held.rev in (query.latest, typed.after)


def _holders(catalog: QueryCatalog, of: str, typed: Typed | None) -> set[str]:
    """The queries that a new one's text may be saved as by now: a page that closes as it saves one
    sends the text once more, and that may come after the save."""
    if of != NEW or typed is None or not typed.name:
        return set()
    return catalog.saved_with(_digest(typed), typed.engine)


def _is_that_one(
    typed: Typed | None, holders: set[str], called: Callable[[str], NamedArtifact | None]
) -> bool:
    """Whether the query of the typed name is one of `holders`, and nothing more was said of it."""
    one = called(typed.name) if typed is not None and typed.name else None
    if typed is None or one is None or one.id not in holders:
        return False
    return (typed.description or "").strip() in ("", one.description)


def _digest(typed: Typed) -> str:
    return digest(typed.sql.encode("utf-8"))


def _without_credentials(typed: Typed, engine: str | None) -> tuple[Typed | None, LeftOut | None]:
    """The text without what holds a credential, and what that is; no text when the rest holds one
    too, as its SQL reads as another one without those lines."""
    texts = with_credentials(None, None, _beside(typed))
    lines = credential_lines(typed.sql, engine or "")
    if not texts and not lines:
        return typed, None
    sql = "\n".join(x for n, x in enumerate(typed.sql.split("\n"), 1) if n not in set(lines))
    said = {name: None if name in texts else text for name, text in _beside(typed)}
    rest = dataclasses.replace(typed, sql=sql, **said)
    holds_one = with_credentials(sql, engine, _beside(rest))
    return None if holds_one else rest, LeftOut(tuple(lines), tuple(texts))


def _beside(typed: Typed) -> list[tuple[str, str | None]]:
    """What is typed beside the SQL, each with its name."""
    return [("name", typed.name), ("description", typed.description)]


def _nothing_left(of: str, rest: Typed, whole: bool) -> bool:
    """Whether the draft is not `rest`, as no SQL is left in it. When the credential came `whole`,
    the draft there is has more; else what was said of a new query is worth keeping."""
    if rest.sql.strip():
        return False
    return whole or of != NEW or not any(text and text.strip() for _, text in _beside(rest))


def _came_whole(was: Typed | None, now: Typed | None, engine: str | None) -> bool:
    """Whether what was put into the SQL of `was` to make `now` holds the credential by itself, so
    `was` has none of it."""
    if was is None or now is None:
        return False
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
        f"the text holds {A_SECRET}: it was not kept" + (went if begun else ""),
        TAKE_IT_OUT,
    )
