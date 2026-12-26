"""The Review queue: what waits for its owner to put it in order. `docs.review` lists it.

**Three reasons, and a thing is there for one of them**, the first that it has: it is unsorted
(captured, and in the Inbox: `toft_inbox` lists those), its text has an open question, or nobody
looked at it for a while. Only what is active, and the level's own.

**An open question** is a line under a heading "Open questions" that is not ticked, in a document
of any kind, by the text its page shows. One of a daily log that the next log has too was carried
over into that, and is asked there.

**Looked at** is what was changed, or said to be still right (`docs.still_right`): opening a page
records nothing. That word is kept beside the thing and is no change of it: no version, no new day
in its lists, nothing for a design's baseline. Asked about are the things that say how something is
or is done (`REVIEWED`), but no daily log and no weekly review: that time is over, and they stay
as they were.

**`docs.tick_question` ticks the question that was seen, or none**: it is told by what it says and
where it stands, not by the number of its line."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from itertools import pairwise
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import from_tenant, personal_part, refuse_change
from toft.core.search import check_limit
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange, DocsRead
from toft_docs.carrying import KEPT_FOR
from toft_docs.catalog import Current, DocsCatalog, DocumentRow
from toft_docs.checklist import Unticked, tick_all, untick_all
from toft_docs.daily import KIND as DAILY_LOG
from toft_docs.documents import Documents
from toft_docs.kinds import KINDS, kind_of
from toft_docs.library_params import LIBRARY_FILE
from toft_docs.own_templates import remember
from toft_docs.params import DOCUMENT, invalid
from toft_docs.questions import asked_before, asked_in
from toft_docs.templates_catalog import KeptChange, TickRow
from toft_docs.writing import revise

REVIEWED = (DOCUMENT, LIBRARY_FILE, "query", "pipeline")  # types that a page may ask about
QUESTIONS_SHOWN = 20  # of one document
EVERY = 2**31
LIST = "See what waits: toft docs review"
type Report = dict[str, Any]


@dataclass(frozen=True, kw_only=True)
class ReviewParams(Params):
    stale_after_days: int | None = field(
        default=None,
        metadata={
            "help": "Days after which something that nobody changed is asked about (default: the "
            "setting stale_after_days, 90)."
        },
    )
    limit: int = field(
        default=50, metadata={"help": "At most this many things for each reason (default 50)."}
    )


@dataclass(frozen=True)
class Asks:
    """A document that has open questions: they, and how many of its questions are answered."""

    open: Sequence[tuple[Unticked, str]]
    ticked: int


class Review(DocsRead):
    """List what waits to be put in order: open questions, and what nobody looked at for a while.

    An open question is a line under "Open questions" that is not ticked. What was captured and
    not sorted yet is only counted here: toft inbox list has it."""

    name = "docs.review"
    params_cls = ReviewParams
    tables = {
        "questions": {
            "title": str, "line": int, "question": str, "open": int, "ticked": int, "kind": str,
            "updated_at": str, "id": str,
        },
        "stale": {
            "title": str, "type": str, "kind": str, "updated_at": str, "said_at": str, "links": int,
            "id": str,
        },
        "counts": {"why": str, "things": int},
    }  # fmt: skip

    def on_handle(self, request: Request[ReviewParams]) -> Outcome:
        p = request.params
        check_limit(p.limit)
        days = self.settings.stale_after_days if p.stale_after_days is None else p.stale_after_days
        if days < 1:
            raise invalid("`stale_after_days` is under 1", "Pass a number of days: 90")
        try:
            cutoff = stamp(clock.now() - timedelta(days=days))
        except OverflowError:
            raise invalid("`stale_after_days` is too large", "Pass a number of days: 90") from None
        catalog = self.documents.catalog()
        asks: dict[str, Asks] = {}
        logs: Mapping[str, str] = {}
        said: Mapping[str, str] = {}
        drafts: set[str] = set()
        if catalog is not None:
            with catalog:
                logs = catalog.logs()
                asks = asking(catalog, logs)
                said, drafts = catalog.said_still_right(), catalog.drafts_since(cutoff)
        # the last made first: a tick changes its document, which stays where its reader has it
        questions = sorted(
            self.find(type=DOCUMENT, ids=list(asks)), key=lambda one: one["id"], reverse=True
        )
        away = {*asks, *logs, *drafts, *(id_ for id_, at in said.items() if at >= cutoff)}
        for kind in KINDS.values():
            if kind.dated:
                its = self.find(type=DOCUMENT, kind=kind.name, before=cutoff)
                away.update(one["id"] for one in its)
        stale = [
            one
            for type_ in self.types()
            for one in self.find(type=type_, before=cutoff, sort="updated_at")
            if one["id"] not in away
        ]
        stale.sort(key=lambda one: (looked_at(one, said), one["id"]))
        counts = {
            "unsorted": self.unsorted(), "questions": len(questions), "stale": len(stale),
        }  # fmt: skip
        shown = self.find(ids=[one["id"] for one in stale[: p.limit]], wide=True)
        about = {one["id"]: one for one in shown}
        report = {
            "questions": [
                line
                for one in self.wide(questions[: p.limit])
                for line in lines_of(one, asks[one["id"]])
            ],
            "stale": [
                stale_line(about[one["id"]], said.get(one["id"]))
                for one in stale[: p.limit]
                if one["id"] in about  # it went since the read before
            ],
            "counts": [{"why": why, "things": n} for why, n in counts.items()],
            "stale_after_days": days,
        }
        metrics = {f"{why}_things": n for why, n in counts.items()}
        return Outcome(report=report, metrics=metrics)

    # -- what artifacts says -------------------------------------------------------------------

    @property
    def level(self) -> str:
        return "tenant" if from_tenant(self.documents.tenant) else "personal"

    def find(self, **which: Any) -> list[Report]:
        """The active, sorted artifacts of the level itself that are these."""
        if which.get("ids") == []:
            return []
        given = {"unsorted": False, "level": self.level, "limit": EVERY, **which}
        found = self.documents.context.read("artifacts.find", **given).report
        return [dict(one) for one in found["artifacts"]]

    def wide(self, found: list[Report]) -> list[Report]:
        """The same, with all that a list may say of each."""
        about = {one["id"]: one for one in self.find(ids=[one["id"] for one in found], wide=True)}
        return [about[one["id"]] for one in found if one["id"] in about]

    def types(self) -> list[str]:
        """Those of `REVIEWED` whose module is here."""
        known = self.documents.context.read("artifacts.types").report["types"]
        return [one["type"] for one in known if one["type"] in REVIEWED]

    def unsorted(self) -> int:
        counts = self.documents.context.read(
            "artifacts.counts", unsorted=True, level=self.level
        ).report["counts"]
        return next((one["artifacts"] for one in counts if one["filter"] == "total"), 0)


def asking(catalog: DocsCatalog, logs: Mapping[str, str]) -> dict[str, Asks]:
    """The documents with an open question, by id. `logs`: the day of each that is a daily log."""
    texts = dict(catalog.may_ask())
    after = dict(pairwise(sorted(logs, key=lambda id_: logs[id_])))  # each log's next one
    found = {}
    for id_, text in texts.items():
        asks = asked_before(text)
        if asks.open and id_ in after:
            later = catalog.current(after[id_])
            asks = asked_in(text, "" if later is None else later.text)
        if asks.open:
            found[id_] = Asks(asks.open, asks.ticked)
    return found


def looked_at(one: Report, said: Mapping[str, str]) -> str:
    """When it was last changed, or said to be still right, as a list of artifacts says a time."""
    return max(str(one["updated"]), said.get(one["id"], "")[:19].replace("T", " "))


def lines_of(about: Report, asks: Asks) -> list[Report]:
    return [
        {
            "title": about["name"],
            "line": one.line,
            "question": one.text,
            "more": more,
            "open": len(asks.open),
            "ticked": asks.ticked,
            "kind": kind_of(about["kind"]).name,
            "updated_at": about["updated_at"],
            "id": about["id"],
            "key": one.key,
        }
        for one, more in asks.open[:QUESTIONS_SHOWN]
    ]


def stale_line(about: Report, said: str | None) -> Report:
    return {
        "title": about["name"],
        "type": about["type"],
        "kind": about["kind"],
        "updated_at": about["updated_at"],
        "said_at": said,
        "links": about["links"],
        "id": about["id"],
    }


# -- still right ---------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class StillRightParams(Params):
    thing: str = field(
        metadata={
            "help": "A document, a library file, a query or a pipeline, by its name or its id.",
            "positional": True,
            "unrecorded": True,
            "complete": "artifact",
        }
    )


class StillRight(DocsChange):
    """Say that something is still right: the Review queue asks about it again in 90 days.

    Or as many as the setting stale_after_days has. Nothing of it is changed, and it gets no new
    version."""

    name = "docs.still_right"
    params_cls = StillRightParams
    history_keys = ("id", "type", "again")

    def change(self, request: Request[StillRightParams]) -> Outcome:
        documents, given = self.documents, request.params.thing
        refuse_change(documents.is_personal(given), self.name)
        documents.unsaid(given)
        about = named(documents, given)
        id_, title, type_ = str(about["id"]), str(about["name"]), str(about["type"])
        refuse_change(personal_part(id_) is not None, self.name)
        documents.unsaid(title)
        refuse_not_reviewed(about)
        now = clock.now()
        with documents.to_write() as catalog, catalog.transaction():
            was, at = catalog.said_still_right().get(id_), stamp(now)
            catalog.say_still_right(id_, at)
            remember(catalog, request, id_, was, at)
        again = now + timedelta(days=self.settings.stale_after_days)
        report = {
            "id": id_,
            "title": title,
            "type": type_,
            "said_at": at,
            "again": again.astimezone().date().isoformat(),
        }
        if request.caller is None:
            report["undo"] = request.run_id
        return Outcome(report=report, artifacts=(id_,))


def named(documents: Documents, given: str) -> Mapping[str, Any]:
    """The artifact that `given` names, of any type. A refusal may say the names of others (`Did you
    mean`), which are the owner's words too: its reader is told them, and run history is not."""
    context = documents.context
    got = context.read("artifacts.get", check=False, id=given)
    if not got.ok:
        said = " ".join(f"{one.message} {one.hint}" for one in got.errors)
        found = context.read("artifacts.find", status="all", limit=EVERY).report["artifacts"]
        documents.unsaid(*(str(one["name"]) for one in found if str(one["name"]) in said))
        got.raise_for_error()
    return got.report


def refuse_not_reviewed(about: Mapping[str, Any]) -> None:
    """NOT_REVIEWED for what the queue never asks about."""
    is_log = about["type"] == DOCUMENT and kind_of(about["kind"]).name == DAILY_LOG.name
    if about["status"] == "active" and about["type"] in REVIEWED and not is_log:
        return
    if about["status"] != "active":
        said, how = f"it is {about['status']}", "Make it active first if it is of use again."
    else:
        said = f"it is a {DAILY_LOG.name if is_log else about['type'].replace('_', ' ')}"
        how = f"It asks about documents, library files, queries and pipelines. {LIST}"
    raise HandlerError(
        ErrorCategory.CONFLICT,
        "NOT_REVIEWED",
        f"the Review queue doesn't ask about that: {said}",
        how,
    )


def take_back_word(documents: Documents, done: KeptChange) -> Report:
    """Take back that it is still right, while nobody said so again."""
    with documents.to_write() as catalog, catalog.transaction():
        if catalog.said_still_right().get(done.artifact_id) != done.became:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "CHANGED_SINCE",
                "it can't be undone any more: it was said to be still right again since",
                "Undo that one first.",
            )
        catalog.say_still_right(done.artifact_id, done.was)
        catalog.drop_kept_change(done.run_id)
    return {"undone": done.operation, "id": done.artifact_id}


# -- a question that is answered -----------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class TickQuestionParams(Params):
    doc: str = field(
        metadata={
            "help": "The document, by its title or its id.",
            "positional": True,
            "unrecorded": True,
            "complete": DOCUMENT,
        }
    )
    line: int | None = field(
        default=None,
        metadata={
            "help": "The question's line in the text, as toft docs review gives it.",
            "positional": True,
        },
    )
    key: str | None = field(
        default=None,
        metadata={
            "help": "Or its `key`, as docs review reports it: the question itself, wherever it "
            "stands by now.",
            "unrecorded": True,
        },
    )

    def __post_init__(self) -> None:
        if (self.line is None) == (self.key is None):
            raise invalid(
                "a question is named by its `line` or by its `key`, one of the two",
                f"Pass its line: toft docs tick-question DOC 12. {LIST}",
            )


class TickQuestion(DocsChange):
    """Tick an open question of a document: it is answered. The text gets a new version.

    A question that was changed since it was listed is refused, and nothing else is ticked in its
    place."""

    name = "docs.tick_question"
    params_cls = TickQuestionParams
    history_keys = ("id", "left", "version")

    def change(self, request: Request[TickQuestionParams]) -> Outcome:
        p, documents = request.params, self.documents
        found = documents.to_change(p.doc, self.name)
        found.whole  # noqa: B018 - one made halfway has no text
        documents.unsaid(found.title)
        ticked: list[Unticked] = []
        which = ""

        def change(now: Current) -> str | None:
            nonlocal which
            ticked[:] = [
                one
                for one, _ in asked_in(now.text).open
                if (one.line == p.line if p.key is None else one.key == p.key)
            ][:1]
            done = tick_all(now.text, ticked[0].key) if ticked else None
            if done is None:
                return None
            text, which = done
            return text

        with documents.to_write() as catalog:
            edit = keep_tick(catalog, found.id, change, lambda: which, run_id=request.run_id)
            if edit is None:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "QUESTION_CHANGED",
                    "no open question of the document is that one: it was ticked or changed since, "
                    "or it never was one",
                    f"Nothing was ticked. {LIST}",
                )
            now = catalog.current(found.id)
        assert now is not None  # it was just changed
        report = {
            "id": found.id,
            "title": found.title,
            "question": ticked[0].text,
            "left": len(asked_in(now.text).open),
            "version": now.row.latest,
            "edit": edit,
        }
        if request.caller is None:
            report["undo"] = request.run_id
        return Outcome(report=report, warnings=documents.tell(found.id), artifacts=(found.id,))


def keep_tick(
    catalog: DocsCatalog,
    id_: str,
    change: Callable[[Current], str | None],
    question: Callable[[], str],
    *,
    run_id: str,
    undoes: str | None = None,
) -> int | None:
    """Make `change` of the document's text, and keep that this `question` (as `tick_all` names
    it, once `change` found it) was ticked, or unticked. The edit that did it; None when `change`
    gave no text."""
    edit = 0

    def also(row: DocumentRow, _: bool) -> None:
        nonlocal edit
        edit, now = row.edit, clock.now()
        catalog.forget_ticks(stamp(now - KEPT_FOR))
        catalog.keep_tick(
            TickRow(
                run_id=run_id, document_id=id_, edit=edit, undoes=undoes, question=question(),
                made_at=stamp(now),
            )
        )  # fmt: skip

    return None if revise(catalog, id_, change, also) is None else edit


def take_back_tick(documents: Documents, tick: TickRow, run_id: str) -> Report:
    """Untick a question that a run ticked, while it still says what it did, and which one it was
    can be told from others that say the same."""

    def change(now: Current) -> str | None:
        return untick_all(now.text, tick.question)

    with documents.to_write() as catalog:
        edit = keep_tick(
            catalog, tick.document_id, change, lambda: tick.question,
            run_id=run_id, undoes=tick.run_id,
        )  # fmt: skip
        now = catalog.current(tick.document_id)
    if edit is None or now is None:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "CHANGED_SINCE",
            "it can't be undone any more: that question was changed since",
            f"Untick it in the text: toft docs edit {tick.document_id}",
        )
    return {
        "undone": TickQuestion.name,
        "id": tick.document_id,
        "version": now.row.latest,
        "edit": edit,
    }


HANDLERS = (Review, StillRight, TickQuestion)
