"""What runs in the level now."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft_day.asked import Asked, Report

SHOWN = 20  # runs; `total` counts the rest
FOLLOWED = 10  # of them, whose own say of how far they got is asked for
TOLD = ("operation", "about", "began", "run_id")


def running(asked: Asked) -> Report:
    runs = asked.read("runs.list", status="running", wide=True, limit=SHOWN)["runs"]
    counted = asked.read("runs.counts", status="running")["counts"] if len(runs) == SHOWN else None
    lines = [_line(asked, one, n < FOLLOWED) for n, one in enumerate(runs)]
    report: Report = {"runs": lines, "total": len(lines) if counted is None else _total(counted)}
    stop = "What it writes: toft runs log RUN_ID. Stop it: toft runs cancel RUN_ID"
    return report | {
        "hint": stop if lines else asked.none("Nothing runs now. What did: toft runs list")
    }


def _total(counts: Any) -> int:
    return next(one["runs"] for one in counts if one["filter"] == "total")


def _line(asked: Asked, run: Mapping[str, Any], follow: bool) -> Report:
    if not asked.wide:
        return {key: run["started"] if key == "began" else run[key] for key in TOLD}
    shown = asked.context.read("runs.show", check=False, run_id=run["run_id"]) if follow else None
    more = {} if shown is None or not shown.ok else shown.report  # it may have ended just now
    return {
        **run,
        "can_cancel": more.get("can_cancel"),
        "progress": more.get("progress"),
        "usually_takes": more.get("usually_takes"),
    }
