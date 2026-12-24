"""A notebook's cells without what they put out, for a copy of it in personal: an output holds
rows, which are data, and a picture of them can't be looked through."""

from __future__ import annotations

import json
from typing import Any

# what tools keep in the metadata of a notebook, or a cell, of the times it ran: when, where, with
# which parameters, and the state of its controls
_OF_A_RUN = ("widgets", "execution", "ExecuteTime", "outputId", "colab", "papermill")


def without_outputs(text: str) -> str | None:
    """The notebook `text` with no output, no count of its runs and no picture; None when it is
    no notebook that can be read."""
    try:
        book = json.loads(text)
        for one in (book, *book["cells"]):
            _strip(one)
    except (ValueError, RecursionError, KeyError, TypeError, AttributeError):
        return None
    return json.dumps(book, indent=1, ensure_ascii=False) + "\n"


def _strip(one: dict[str, Any]) -> None:
    """Take what a run left out of a notebook, or one of its cells."""
    if one.get("cell_type") == "code":
        one["outputs"], one["execution_count"] = [], None
    one.pop("attachments", None)
    for key in _OF_A_RUN:
        one.get("metadata", {}).pop(key, None)
