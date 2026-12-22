"""The Python the README shows runs as it is written."""

from __future__ import annotations

from pathlib import Path

import toft
from toft.testing import http_answer as answer
from toft.testing import python_examples
from toft_httpapi.configs import HttpApiConfig

README = Path(__file__).parents[1] / "README.md"


def test_the_python_in_the_readme_runs(s, server, crm):
    server.on("/base/orders", answer({"data": {"items": [{"id": 1}, {"id": 2}]}}))
    fetch, init = python_examples(README)
    assert eval(fetch, {"s": s}).num_rows == 2
    with eval(init, {"toft": toft, "HttpApiConfig": HttpApiConfig}) as session:
        assert "httpapi" in session.groups
