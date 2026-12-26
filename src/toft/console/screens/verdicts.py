"""How a rule went, as every page that shows one says it: a table's contract on Lakes, a dry run's
checks and contracts on Pipelines. Its rows are cells of text the server made, as a grid's are, but
a cell that is cut is all there is of it: no cursor keeps the whole."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from toft.console.rows import CELL_MAX, Cell
from toft.console.screens.base import Report

COLUMNS = 5000  # columns of a table a page shows
# a dry run cuts a value of its first rows itself, to so many characters and "…" (`SAMPLE_CHARS` in
# plugins/pipeline's engine); test_pipelines_screen runs one and reads what is known of it here
SAMPLE_CHARS = 200


def verdict_shown(place: int, row: Mapping[str, Any]) -> Report:
    """The rule at `place` among those of its contract or step, with some of the rows it was
    broken by."""
    kept = ("type", "name", "level", "passed", "violations")
    return {
        "place": place,
        **{key: row.get(key) for key in kept},
        "detail": cell_shown(row.get("detail")),
        "sample": rows_shown(row.get("sample") or ()),
    }


def verdicts_shown(said: Sequence[Mapping[str, Any]]) -> list[Report]:
    """How each rule of a report went, with its place among those of its table, or of its `step`,
    as the findings count them."""
    places: dict[str | None, int] = {}
    found = []
    for row in said:
        step = row.get("step")
        places[step] = places.get(step, 0) + 1
        of = {} if step is None else {"step": step}
        found.append({**of, **verdict_shown(places[step], row)})
    return found


def broken_of(report: Mapping[str, Any]) -> tuple[list[Report], Mapping[str, Any]]:
    """The rules of a report that rows break, each with some of those rows; and the report without
    them, so that they go to a page once."""
    said = report.get("verdicts")
    if not isinstance(said, list) or not all(isinstance(row, Mapping) for row in said):
        return [], report
    broken = [v for v in verdicts_shown(said) if not v["passed"] and v["sample"]["rows"]]
    told = [{key: value for key, value in row.items() if key != "sample"} for row in said]
    return broken, {**report, "verdicts": told}


def rows_shown(
    rows: Sequence[Mapping[str, Any]], columns: Sequence[str] = (), *, sampled: bool = False
) -> Report:
    """Some rows of a report as a grid shows them: those of `columns`, then what else they have.
    `sampled`: a dry run's first rows, where long values were cut before they came here."""
    names = list(dict.fromkeys([*columns, *(name for row in rows for name in row)]))[:COLUMNS]
    return {
        "columns": names,
        "rows": [[_cell(row.get(name), sampled) for name in names] for row in rows],
    }


def _cell(value: Any, sampled: bool) -> Cell:
    """A value as a grid's cell; one that is cut says so, and how long it is where that is known."""
    if value is None:
        return None
    text = _text(value)
    if sampled and len(text) == SAMPLE_CHARS + 1 and text.endswith("…"):
        return {"cut": text[:-1], "size": None}
    return text if len(text) <= CELL_MAX else {"cut": text[:CELL_MAX], "size": len(text)}


def cell_shown(value: Any) -> str | None:
    """A value as a page says it in a line: text the server made, no longer than a grid's cell."""
    if value is None:
        return None
    text = _text(value)
    return text if len(text) <= CELL_MAX else text[: CELL_MAX - 1] + "…"


def _text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
