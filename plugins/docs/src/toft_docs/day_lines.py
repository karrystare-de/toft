"""A daily log line by line, for a page that shows the day beside other things (the console's
Today, `toft today`): what its plan and its entries say (`docs.daily_lines`), and a tick in it
(`docs.daily_tick`).

**What is left out is counted**, so that a plan never looks shorter than it is: lines that are not
ticked in another part of the log, those after the last that is told, and whether the plan says
something that is no list. A log whose plan was renamed or taken out has its whole checklist told.

**A tick is of the line that was meant.** Whoever has a list of the lines says what the line was
(`key`), so a log that changed meanwhile has that line ticked wherever it stands by now, and is
refused when no line, or more than one, is that. It is a version of its own, as an entry is
(`toft_docs.entries`): a text that somebody types meanwhile gets the tick too, and `docs.undo`
takes it off again, for an hour."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.mentions import SHOWS, Mention, mentions_in, plain
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange, DocsHandler, DocsRead
from toft_docs.carrying import KEPT_FOR
from toft_docs.catalog import CarriedRow, Current, DayRow, DocumentRow
from toft_docs.checklist import (
    LOG,
    PLAN,
    Boxed,
    Said,
    Section,
    Ticked,
    boxed_points,
    points_under,
    tick,
)
from toft_docs.daily import DAY, Beside, about, log_day, no_log
from toft_docs.documents import trashed_error
from toft_docs.offers import left_before, readable, seen_offer
from toft_docs.writing import revise

PLANNED = 100  # lines of the plan that are told, with how many more there are
ENTRIES = 20  # entries of the log: the last ones
SHOWN = 300  # characters of a line
_AT = re.compile(r"(\d{1,2}:\d{2})(?:[ \t]+|\Z)")
_WORDS = re.compile(r"(?<!\\)\|(.*)\Z", re.S)

type Report = dict[str, Any]


@dataclass(frozen=True, kw_only=True)
class LinesParams(Params):
    day: str = field(default="today", metadata=DAY)


class DailyLines(DocsRead):
    """Show a day's log line by line: its plan, with what is ticked, and its last entries.

    For screens, and other modules, which show the day beside other things."""

    name = "docs.daily_lines"
    params_cls = LinesParams
    hidden = True

    def on_handle(self, request: Request[LinesParams]) -> Outcome:
        documents, today = self.documents, clock.today()
        day = log_day(request.params.day, today)
        catalog, held, now = documents.catalog(), None, None
        left: tuple[str, int] | None = None  # of the last log, for today's
        warnings: tuple[Any, ...] = ()
        if catalog is not None:
            with catalog:
                held = catalog.log_of(day.isoformat())
                if held is not None and held.trashed_at is None:
                    now = text_of(catalog, held)
                    if day == today:
                        offer, warnings = seen_offer(catalog, held)
                        if offer is not None and not offer.answered:
                            left = (offer.day, len(offer.lines))
                elif held is None and day == today:
                    left, warnings = left_before(catalog, day.isoformat())
        log, lost = about(documents, held)
        told = _nothing() if now is None else self.told(now)
        report = {
            "day": day.isoformat(),
            **log,
            "read_only": documents.tenant.read_only or documents.tenant.archived,
            "edit": None if now is None else now.row.edit,
            **told,
            "offer": left and {"day": left[0], "lines": left[1]},
        }
        return Outcome(report=report, warnings=(*lost, *warnings))

    def told(self, now: Current) -> Report:
        text = now.text
        found = points_under(text, PLAN)
        plan = found or Section(boxed_points(text, LOG), False)
        log = points_under(text, LOG) or Section([], False)
        entries = [one for one in log.points if one.deep == 0]
        lines, last = plan.points[:PLANNED], entries[-ENTRIES:]
        links = Links.of(self, now, [*lines, *last])
        left = sum(one.ticked is False for one in plan.points)
        return {
            "has_plan": found is not None,
            "plan": [
                {"line": one.line, "key": one.key, "ticked": one.ticked, "deep": one.deep,
                 **links.says(one.start, one), "links": links.of_line(one)}
                for one in lines
            ],
            "plan_after": len(plan.points) - len(lines),
            "plan_says_more": plan.says_more,
            "unticked": left,
            "unticked_elsewhere": sum(not one.ticked for one in boxed_points(text)) - left,
            "log": [self.entry(links, text, one) for one in last],
            "log_before": len(entries) - len(last),
        }  # fmt: skip

    def entry(self, links: Links, text: str, one: Said) -> Report:
        at = _AT.match(text, one.start, one.end)
        start = one.start if at is None else at.end()
        return {"line": one.line, "at": at and at[1], **links.says(start, one)}


def text_of(catalog: Any, held: DayRow) -> Current:
    """The log's text; DAILY_LOG_UNREADABLE when it can't be read: it is no empty one."""
    now = readable(catalog, held)
    if now is None:  # it was deleted for good just now, so its day has none
        raise no_log(date.fromisoformat(held.day), Beside(None, None))
    return now


def _nothing() -> Report:
    return {
        "has_plan": False, "plan": [], "plan_after": 0, "plan_says_more": False, "unticked": 0,
        "unticked_elsewhere": 0, "log": [], "log_before": 0,
    }  # fmt: skip


@dataclass(frozen=True)
class Links:
    """The `[[links]]` in some lines of a text, with what each names."""

    text: str
    found: Sequence[Mention]
    means: Mapping[str, Mapping[str, Any] | None]

    @classmethod
    def of(cls, handler: DocsHandler, now: Current, lines: Iterable[Said | Boxed]) -> Links:
        spans = sorted((one.start, one.end) for one in lines)
        starts, found = [start for start, _ in spans], []
        for one in mentions_in(now.text) if spans else ():
            n = bisect_right(starts, one.start) - 1
            if n >= 0 and one.end <= spans[n][1]:
                found.append(one)
        if not found:
            return cls(now.text, (), {})
        asked = {now.row.id: list(dict.fromkeys(one.link for one in found))}
        said = handler.context.read("artifacts.mentioned", texts=asked, alike=True)
        said = said.report["texts"]
        return cls(now.text, found, said[0]["means"] if said else {})

    def of_line(self, line: Said | Boxed) -> list[Report]:
        """What all of a line links to, each once, however much of it is shown; and what else has
        that name (`alike`)."""
        within = (one for one in self.found if line.start <= one.start < line.end)
        named = (its for one in within if (its := self.means.get(one.link)) is not None)
        found = {its["id"]: _thing(its) | {"alike": its["alike"]} for its in named}
        return list(found.values())

    def words(self, line: Boxed) -> str:
        """All that a line says, each link as the words it is shown as."""
        parts, at = [], line.start
        for one in self.found:
            if line.start <= one.start < line.end:
                first = one.start - (len(SHOWS) if one.shows else 2)
                parts += [self.text[at:first], _shown(one, self.means.get(one.link))]
                at = one.end + 2
        return "".join([*parts, self.text[at : line.end]])

    def says(self, start: int, line: Said) -> Report:
        """What a line says from `start` on, cut where it is long: its words, and each link with
        what it names (`to`), if there is such a thing."""
        parts: list[Report] = []
        at, left = start, SHOWN
        for one in self.found:
            if not start <= one.start < line.end:
                continue
            first = one.start - (len(SHOWS) if one.shows else 2)
            its = self.means.get(one.link)
            parts.append({"text": self.text[at:first], "to": None})
            if its is None:
                parts.append({"text": self.text[first : one.end + 2], "to": None})
            else:
                parts.append({"text": _shown(one, its), "to": _thing(its)})
            at = one.end + 2
        parts.append({"text": self.text[at : line.end], "to": None})
        said, cut = [], False
        for part in parts:
            if not part["text"]:
                continue
            if left <= 0:  # the one before it filled the line
                cut = True
                break
            if len(part["text"]) > left:
                part, cut = part | {"text": part["text"][: left - 1] + "\u2026"}, True
            said.append(part)
            if cut:
                break
            left -= len(part["text"])
        return {"says": _joined(said), "more": line.more or cut}


def _thing(its: Mapping[str, Any]) -> Report:
    return {key: its[key] for key in ("id", "type", "kind", "name", "status")}


def _shown(one: Mention, its: Mapping[str, Any] | None) -> str:
    """The words a link is shown as: its own, or the name with the section it names; all that it
    says when it names nothing."""
    before = len(SHOWS) if one.shows else 0
    target = one.target
    words = _WORDS.search(target, 0 if its is None else its["end"] - before)
    if words is not None and (said := plain(words[1])):
        return said
    if its is None:
        return plain(target)
    return plain(target[its["start"] - before : words.start() if words else None])


def _joined(parts: Iterable[Report]) -> list[Report]:
    """The parts with those beside each other that name nothing in one."""
    joined: list[Report] = []
    for part in parts:
        if joined and part["to"] is None and joined[-1]["to"] is None:
            joined[-1] = part | {"text": joined[-1]["text"] + part["text"]}
        else:
            joined.append(part)
    return joined


# -- a tick ----------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class TickParams(Params):
    line: int = field(
        metadata={"help": "The line, by its number as toft today gives it.", "positional": True}
    )
    day: str = field(
        default="today",
        metadata={"help": "Of the log of which day: today (default), yesterday or 2026-12-11."},
    )
    key: str | None = field(
        default=None,
        metadata={
            "help": "What the line was as it was listed (docs.daily_lines): refused when no line "
            "is that any more."
        },
    )


class DailyTick(DocsChange):
    """Tick a line of today's daily log, by its number."""

    name = "docs.daily_tick"
    params_cls = TickParams
    history_keys = ("id", "day", "line", "already", "version")

    def change(self, request: Request[TickParams]) -> Outcome:
        p, documents, today = request.params, self.documents, clock.today()
        day, edit = log_day(p.day, today), 0
        done: Ticked | None = None
        with documents.to_write() as catalog:
            held = catalog.log_of(day.isoformat())
            if held is None:
                raise no_log(day, Beside.of(catalog, day.isoformat()))
            if held.trashed_at is not None:
                raise trashed_error(held.document_id)

            def change(now: Current) -> str:
                nonlocal done
                done = tick(now.text, p.line, p.key)
                if done is None:
                    raise no_line(p)
                return done.text

            def also(row: DocumentRow, is_new: bool) -> None:
                nonlocal edit
                edit, now = row.edit, clock.now()
                if done is None or done.already:
                    return
                catalog.forget_carried(stamp(now - KEPT_FOR))
                catalog.keep_carried(
                    CarriedRow(
                        document_id=held.document_id, edit=edit, run_id=request.run_id,
                        undoes=None, version=row.latest, at=done.at, length=1,
                        made_at=stamp(now),
                    )
                )  # fmt: skip

            version = revise(catalog, held.document_id, change, also)
            assert done is not None and version is not None  # or it was refused
        report = {
            "id": held.document_id, "day": held.day, "line": done.line, "already": done.already,
            "version": version.version, "edit": edit,
        }  # fmt: skip
        if done.already:
            return Outcome(report=report)
        if request.caller is None:
            report["undo"] = request.run_id
        warnings = documents.tell(held.document_id)
        return Outcome(report=report, warnings=warnings, artifacts=(held.document_id,))


def no_line(p: TickParams) -> HandlerError:
    if p.key is not None:
        return HandlerError(
            ErrorCategory.CONFLICT,
            "LINE_CHANGED",
            "the line was changed since it was listed, or is gone, so nothing was ticked",
            "Look at the log as it is now, and tick the line there: toft today",
        )
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "LINE_NOT_FOUND",
        f"line {p.line} of the daily log is no line with a box to tick",
        "See the lines and their numbers: toft today",
    )


HANDLERS = (DailyLines, DailyTick)
