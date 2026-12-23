"""The Python the README shows runs as it is written."""

from __future__ import annotations

import re
import textwrap
from pathlib import Path
from typing import Any

import toft
from toft.testing import python_examples
from toft_docs.configs import DocsConfig

from .conftest import show

README = Path(__file__).parents[1] / "README.md"


def test_the_readme_s_example_makes_a_document_and_compares_its_versions(s, monkeypatch):
    monkeypatch.setattr(toft, "init", lambda: s)
    (example,) = re.findall(r"(?s)```python\n(.*?)```", README.read_text(encoding="utf-8"))
    names: dict[str, Any] = {}
    exec(compile(textwrap.dedent(example), str(README), "exec"), names)
    assert "-Topics are named by domain." in names["diff"]
    assert "+Topics are named by domain and event." in names["diff"]
    assert show(s, "Kafka naming")["kind"] == "decision"


def test_the_readme_s_config_is_one_toft_takes(s):
    (init,) = python_examples(README)
    with eval(init, {"toft": toft, "DocsConfig": DocsConfig}) as session:
        assert "docs" in session.groups
