"""How a rule went, as every page that shows one says it: a table's contract on Lakes, a dry run's
checks and contracts on Pipelines. Its rows are cells of text the server made, as a grid's are."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from toft.console.rows import CELL_MAX
from toft.console.screens.base import Report

COLUMNS = 5000  # columns of a table a page shows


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


def rows_shown(rows: Sequence[Mapping[str, Any]], columns: Sequence[str] = ()) -> Report:
    """Some rows of a report as a grid shows them: those of `columns`, then what else they have."""
    names = list(dict.fromkeys([*columns, *(name for row in rows for name in row)]))[:COLUMNS]
    return {
        "columns": names,
        "rows": [[cell_shown(row.get(name)) for name in names] for row in rows],
    }


def cell_shown(value: Any) -> str | None:
    """A value as a page shows it: text the server made, no longer than a grid's cell."""
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= CELL_MAX else text[: CELL_MAX - 1] + "…"
