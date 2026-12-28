"""`runs.tally`: what the global view shows of a level's runs."""

from __future__ import annotations

from datetime import datetime

from toft.dispatch import Daily, Span, Tallied, Tally, TallyHandler
from toft.runs.catalog import RUNNING, RunCatalog
from toft.runs.gone import deleted_since

FAILED = "failed"
# a run that ended by itself. One whose process was killed gets its end from who found it, maybe
# days later: how long it worked is not known
ENDED = ("success", "partial", FAILED, "cancelled")


class TallyRuns(TallyHandler):
    """Count the runs of each day, those that failed and how long the jobs took (modules only).

    And tell when the last run was. The runs are those a list shows, each on the day it began: what
    a run called is no run of its own. Time is told of the runs in a runtime, on the days they
    worked. One that was killed or still runs has none that is known: it counts by itself, on the
    day it began. The tenant commands are no work in the level (to show it, to archive it), so none
    of them is its last run; and of a run that was killed only its beginning is known. A day
    whose runs were deleted (`runs.gc`) is not known."""

    name = "runs.tally"
    module = "runs"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        catalog = RunCatalog.existing(self.context.tenant)
        none = [0] * len(span)
        if catalog is None:
            return Tally({}, dict.fromkeys(TALLIED.daily, none))
        with catalog:
            began = catalog.query(
                "SELECT started_at, status FROM runs"
                " WHERE started_at >= ? AND started_at < ? AND +parent_run_id IS NULL",
                (span.begins, span.ends),
            )
            jobs = catalog.query(
                "SELECT started_at, finished_at FROM runs"
                f" WHERE runtime IS NOT NULL AND status IN {ENDED} AND finished_at >= ?",
                (span.begins,),
            )
            untimed = catalog.query(  # by the status, which few have, and not by the time
                "SELECT started_at FROM runs WHERE runtime IS NOT NULL AND status = ?"
                " AND +started_at >= ? AND +started_at < ?",
                (RUNNING, span.begins, span.ends),
            )
            first = catalog.one("SELECT min(started_at) AS at FROM runs")
            last = catalog.one(
                f"SELECT max(coalesce(iif(status IN {ENDED}, finished_at, NULL), started_at)) AS at"
                " FROM runs WHERE module != 'tenant'"
            )
            gone = deleted_since(catalog, span.begins)
        worked = [0.0] * len(span)
        for job in jobs:
            begin, end = map(datetime.fromisoformat, (job["started_at"], job["finished_at"]))
            for day, seconds in span.seconds(begin, end).items():
                worked[day] += seconds
        daily = {
            Daily.RUNS: span.counted(run["started_at"] for run in began),
            Daily.FAILED: span.counted(
                run["started_at"] for run in began if run["status"] == FAILED
            ),
            Daily.JOB_SECONDS: [round(seconds) for seconds in worked],
            Daily.JOBS_UNTIMED: span.counted(job["started_at"] for job in untimed),
        }
        if gone is not None:  # nobody knows how many there were of these days
            last_of_them = span.day_of(gone.before)
            daily = {
                name: [None if day <= last_of_them else n for day, n in enumerate(each)]
                for name, each in daily.items()
            }
        return Tally({}, daily, first and first["at"], last and last["at"])


TALLIED = Tallied(
    TallyRuns.name,
    daily=(Daily.RUNS, Daily.FAILED, Daily.JOB_SECONDS, Daily.JOBS_UNTIMED),
)
