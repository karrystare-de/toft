"""The Python the README shows runs as it is written."""

from __future__ import annotations

from pathlib import Path

import toft
from toft.testing import ok, python_examples
from toft_transfer.configs import TransferConfig

from .fakes import Node

README = Path(__file__).parents[1] / "README.md"


def test_the_python_in_the_readme_runs(s, server, bank):
    server.files["out/orders_1.csv"] = Node(b"id\n1\n")
    ok(s.dispatch("storage.create", scope="raw"))
    download, init = python_examples(README)
    assert eval(download, {"s": s}).matched == 1
    with eval(init, {"toft": toft, "TransferConfig": TransferConfig}) as session:
        assert "transfer" in session.groups
