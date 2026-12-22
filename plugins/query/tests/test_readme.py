"""The Python the README shows runs as it is written."""

from __future__ import annotations

import re
import textwrap
from pathlib import Path
from typing import Any

import toft
from toft.testing import add_profile, python_examples
from toft_query.configs import QueriesConfig

README = Path(__file__).parents[1] / "README.md"


def test_the_readme_s_example_saves_a_query_and_reads_it_whole_and_in_batches(
    s, app_db, monkeypatch
):
    add_profile(s, "shop", "sqlite", settings={"path": str(app_db)})
    monkeypatch.setattr(toft, "init", lambda: s)
    (example,) = re.findall(r"(?s)```python\n(.*?)```", README.read_text(encoding="utf-8"))
    names: dict[str, Any] = {}
    exec(compile(textwrap.dedent(example), str(README), "exec"), names)
    assert names["first"].column("id").to_pylist() == [1, 3]
    assert names["rest"].column("id").to_pylist() == [4] and names["cur"].closed


def test_the_readme_s_config_is_one_toft_takes(s):
    (init,) = python_examples(README)
    with eval(init, {"toft": toft, "QueriesConfig": QueriesConfig}) as session:
        assert "query" in session.groups
