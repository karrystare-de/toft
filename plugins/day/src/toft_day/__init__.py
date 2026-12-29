"""toft-day: what the day and the week hold, gathered from the modules that own it. It keeps nothing
of its own but when the owner last looked, which failures they have seen, which weeks they finished,
and for an hour what a tick did."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec, NameSource, to_undo
from toft_day.catalog import DayCatalog
from toft_day.finishing import HANDLERS as FINISHING
from toft_day.runs_needed import HANDLERS as RUNS_NEEDED
from toft_day.seeing import FAILED_RUN
from toft_day.seeing import HANDLERS as SEEING
from toft_day.show import HANDLERS as SHOWING
from toft_day.ticking import HANDLERS as TICKING
from toft_day.undoing import HANDLERS as UNDOING
from toft_day.week import HANDLERS as WEEK

HANDLERS = (*SHOWING, *WEEK, *FINISHING, *SEEING, *TICKING, *UNDOING, *RUNS_NEEDED)
MODULE = ModuleSpec(
    "day",
    ModuleConfig,
    HANDLERS,
    catalog=DayCatalog,
    names={
        FAILED_RUN: NameSource("day.unseen", key="failures", field="run_id", beside="what"),
        "day_change": to_undo("day"),
    },
)

__all__ = ["MODULE"]
