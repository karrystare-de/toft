"""A notebook as promote copies it: its cells, and nothing they put out."""

from __future__ import annotations

import json

import pytest

from toft.tenants.notebooks import without_outputs

BOOK = {
    "cells": [
        {
            "cell_type": "code",
            "execution_count": 7,
            "id": "a1",
            "metadata": {"tags": ["parameters"], "papermill": {"start_time": "x"}},
            "outputs": [{"output_type": "display_data", "data": {"text/plain": ["rows"]}}],
            "source": ["df = 1\n", "df"],
        },
        {
            "attachments": {"a.png": {"image/png": "cm93cw=="}},
            "cell_type": "markdown",
            "metadata": {},
            "source": "Zürich ![a](attachment:a.png)",
        },
    ],
    "metadata": {
        "kernelspec": {"name": "python3"},
        "papermill": {"parameters": {"day": "rows"}, "input_path": "rows"},
        "widgets": {"application/vnd.jupyter.widget-state+json": {"state": "rows"}},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}


def test_what_it_put_out_goes_and_the_cells_stay() -> None:
    text = without_outputs(json.dumps(BOOK))
    assert text is not None and "rows" not in text and "cm93cw" not in text
    assert "Zürich" in text  # as it is written, so that a scan reads it
    book = json.loads(text)
    code, words = book["cells"]
    assert (code["source"], code["id"]) == (["df = 1\n", "df"], "a1")
    assert (code["outputs"], code["execution_count"]) == ([], None)
    assert code["metadata"] == {"tags": ["parameters"]}
    assert words["source"].startswith("Zürich")
    assert book["metadata"] == {"kernelspec": {"name": "python3"}} and book["nbformat"] == 4


def test_one_with_none_is_given_back_with_nothing_lost() -> None:
    clean = without_outputs(json.dumps(BOOK))
    assert clean is not None and without_outputs(clean) == clean


@pytest.mark.parametrize(
    "text",
    ["", "{", "[]", "1", "{}", '{"cells": 1}', '{"cells": ["x"]}', '{"cells": [{"metadata": 1}]}',
     "[" * 200_000],
)  # fmt: skip
def test_what_is_no_notebook_is_told_apart(text: str) -> None:
    assert without_outputs(text) is None
