"""`tenant.overview`: every level side by side (the design, "The global view"): what each holds,
when something was last done there, and what was done in each of the last weeks. It asks each level
in turn through the gateway, keeps nothing of the answers, and leaves no run, here or there.

What a level answers goes through one gate (`toft.tenants.gate`): numbers and moments come out of a
tenant, and no word. A level that can't be read, or a part of one, never keeps the others from being
shown: its numbers are not known (null), and a warning says so."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.sizes import human_size
from toft.core.tenant import tenant_not_found, toft_home
from toft.dispatch import Held, Outcome, Request, Span
from toft.tenants import gate, service
from toft.tenants.base import TenantCommand
from toft.tenants.trends import By, Life, span_of, trends

NOT_COUNTED = "LEVEL_NOT_COUNTED"


@dataclass(frozen=True, kw_only=True)
class OverviewParams(Params):
    name: str | None = field(
        default=None,
        metadata={
            "help": "One tenant, or personal; left out, every level.",
            "positional": True,
            "complete": "tenant",
        },
    )
    by: tuple[By, ...] = field(
        default=("week",),
        metadata={
            "help": "What the trends are told by: week (the last nine), day (the last fifteen) or "
            "month (the last one and this one)."
        },
    )
    sizes: bool = field(
        default=False,
        metadata={
            "help": "Tell too what the files take and how much the lakes grew: it reads every "
            "folder, which takes longer the more a level holds."
        },
    )


class Overview(TenantCommand):
    """Show every level side by side: what each holds, when it was last active, and its trends.

    Numbers, days and lengths of time alone: nothing of a tenant's is named. `levels` is what each
    holds now; `trends` is what was done in each week, and how it was as the week ended, for the
    weeks the level was there in: `job_seconds` is how long the runs in a runtime took, `changed`
    counts documents and not saves, `meeting_seconds` and `block_seconds` are the hours in meetings
    and in time blocks up to now, and what was open and overdue in a week gone by is worked out from
    what the tasks say now. A level that can't be read is told in `unread`, and what is not known of
    it is null (`-`), never 0."""

    name = "tenant.overview"
    params_cls = OverviewParams
    safety_tier = "S0"
    reads_only = True
    recorded = False
    full_help = True

    def on_handle(self, request: Request[OverviewParams]) -> Outcome:
        p, now = request.params, self.context.called_at
        by = tuple(dict.fromkeys(p.by)) or ("week",)
        span = span_of(by, now.date())
        rows = service.list_tenants(toft_home())
        if p.name is not None:
            service.reachable(p.name)
            names = [row["name"] for row in rows]
            rows = [row for row in rows if row["name"] == p.name]
            if not rows:
                raise tenant_not_found(p.name, names)
        report: dict[str, Any] = {
            "at": stamp(now), "until": span.until.isoformat(), "levels": [], "trends": [],
            "unread": [],
        }  # fmt: skip
        warnings = []
        for row in rows:
            level = row["name"]
            told = self._told(level, span, sizes=p.sizes)
            report["levels"].append(_level(row, told))
            report["trends"] += trends(level, told.daily, by, span, _life(row, span))
            if told.unread:
                report["unread"] += [
                    {"level": level, "module": module, "code": code}
                    for module, code in told.unread.items()
                ]
                warnings.append(not_counted(level, told.unread))
        return Outcome(report=report, warnings=tuple(warnings))

    def _told(self, level: str, span: Span, *, sizes: bool) -> gate.Passed:
        days = {"since": span.since.isoformat(), "until": span.until.isoformat()}
        try:
            answers = self.context.tally_level(level, **days, sizes=sizes)
        except HandlerError as exc:
            return gate.closed(exc.code, len(span), sizes=sizes)
        return gate.passed(answers, len(span), sizes=sizes)


def _level(row: Mapping[str, Any], told: gate.Passed) -> dict[str, Any]:
    held = dict(told.held)
    if Held.BYTES in held:
        size = held[Held.BYTES]
        held["size"] = None if size is None else human_size(size)
    return {
        "name": row["name"],
        "status": row["status"],
        "last_active": told.last_active,
        **held,
        "created_at": row["created_at"],
        "archived_at": row["archived_at"],
    }


def _life(row: Mapping[str, Any], span: Span) -> Life:
    archived = row["archived_at"]
    return Life(
        span.day_of(row["created_at"]), len(span) if archived is None else span.day_of(archived)
    )


def not_counted(level: str, unread: Mapping[str | None, str]) -> Issue:
    """What is said of a level that could not be read whole: which modules, and the codes."""
    if (code := unread.get(None)) is not None:
        what = f"{level} could not be read ({code})"
    else:
        parts = ", ".join(f"{module} ({code})" for module, code in unread.items())
        what = f"not all of {level} could be read: {parts}"
    return left_out(level, what)


def left_out(level: str, what: str) -> Issue:
    """The warning that `what` of a level is not told, and where to see why."""
    return Issue(
        NOT_COUNTED,
        what,
        f"See what is wrong there: toft --tenant {level} doctor. It also brings up to date what an "
        "older toft wrote.",
    )
