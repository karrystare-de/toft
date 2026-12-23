"""The commands and the Python the README shows run as they are written."""

from __future__ import annotations

import io
import re
import shlex
import sys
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


def test_each_command_the_readme_shows_runs(cli, monkeypatch, tmp_path):
    text = README.read_text(encoding="utf-8")
    (shown,) = re.findall(r"(?s)```sh\n(.*?)```", text)
    lines = [line.strip() for line in shown.strip().splitlines()]
    assert len(lines) > 12 and all("toft docs" in line for line in lines)
    said = [part for line in lines for part in line.split("#")[1:] if "toft " in part]
    others = re.findall(r"`(toft [^`]+ [^`]+ [^`]+)`", " ".join(text.split()))
    editor = tmp_path / "editor.py"
    editor.write_text("import sys\nopen(sys.argv[1], 'a').write('typed')\n", encoding="utf-8")
    monkeypatch.setenv("VISUAL", f'"{sys.executable}" "{editor}"')
    monkeypatch.setattr("toft_docs.editing.at_terminal", lambda: True)
    monkeypatch.chdir(tmp_path)
    Path("kafka.md").write_text("Topics: domain.event, and the reload hours\n", encoding="utf-8")
    for line in [*lines, *(part[part.index("toft ") :] for part in said), *others]:
        first, _, piped = line.partition(" | ")
        if piped:
            data = Path(shlex.split(first)[1]).read_bytes()
            monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data)))
        words = shlex.split(piped or first, comments=True)
        assert words[0] == "toft"
        code, out, err = cli(*words[1:])
        assert code == 0, (line, out, err)


def test_the_readme_s_config_is_one_toft_takes(s):
    (init,) = python_examples(README)
    with eval(init, {"toft": toft, "DocsConfig": DocsConfig}) as session:
        assert "docs" in session.groups
