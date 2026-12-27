"""The file of a notebook that toft writes: its cells in the format JupyterLab writes itself
(nbformat 4.5, the kernel it starts here), so opening and saving one changes nothing in it. It
needs no Jupyter package: a toft without the `notebook` extra writes one too."""

from __future__ import annotations

import json
import platform
from collections.abc import Mapping, Sequence
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError

KINDS = {"text": "markdown", "code": "code"}  # what a cell holds, and Jupyter's word for it


def written(cells: Sequence[Any]) -> bytes:
    """The notebook with these `cells`, each `{"text": ...}` or `{"code": ...}`, none of them run:
    INVALID_PARAMS for any other."""
    book = {
        "cells": [_cell(n, cell) for n, cell in enumerate(cells, 1)],
        "metadata": {
            "kernelspec": {
                "display_name": "Python 3 (ipykernel)",
                "language": "python",
                "name": "python3",
            },
            # word for word what the kernel says of itself as it starts: JupyterLab puts it here
            "language_info": {
                "codemirror_mode": {"name": "ipython", "version": 3},
                "file_extension": ".py",
                "mimetype": "text/x-python",
                "name": "python",
                "nbconvert_exporter": "python",
                "pygments_lexer": "ipython3",
                "version": platform.python_version(),
            },
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    text = json.dumps(book, indent=1, sort_keys=True, ensure_ascii=False)
    return f"{text}\n".encode()


def _cell(n: int, cell: Any) -> dict[str, Any]:
    kind, text = next(iter(cell.items())) if _is_one(cell) else (None, None)
    if kind not in KINDS or not isinstance(text, str):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"cell {n} is neither a text nor code",
            'Give each cell as {"text": "..."} or {"code": "..."}.',
        )
    made = {"cell_type": KINDS[kind], "id": f"cell-{n}", "metadata": {}, "source": _lines(text)}
    return made if kind == "text" else {**made, "execution_count": None, "outputs": []}


def _is_one(cell: Any) -> bool:
    return isinstance(cell, Mapping) and len(cell) == 1


def _lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)
