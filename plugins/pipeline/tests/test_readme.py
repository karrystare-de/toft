"""What the README shows runs as it is written: its Python, in order and in one notebook, and its
commands. Its step catalogue has every op, with an example that gives what it says."""

from __future__ import annotations

import doctest
import re
import shlex
from pathlib import Path
from typing import Any

import pyarrow as pa

import toft
from toft.cli import main
from toft.core.params import cli_value, describe
from toft.runtimes.configs import RuntimesConfig
from toft.testing import MemorySecrets
from toft.vault.configs import VaultConfig
from toft_pipeline.ops import OPS
from toft_pipeline.params import RunParams

from .conftest import ok
from .running import ids

README = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
STEPS = README.partition("**The steps.**")[2].partition("**Building a pipeline.**")[0]
TYPED = re.findall(r"(?m)^\| (`[^|]*) \|", README.split("| You type |")[1])[:8]
# what the table says each becomes, on a variable that takes one value
BECOMES = {
    "since=2026-03-01": "2026-03-01",
    "region=EU": "EU",
    "note=a=b": "a=b",
    "least=12": 12,
    "least=-5": -5,
    "share=2.5": 2.5,
    "code=007": "007",
    "rate=2.50": "2.50",
    "size=1e5": "1e5",
    "paid=true": True,
    "paid=false": False,
    'flag="true"': "true",
    'least="12"': "12",
    'note="[1,2]"': "[1,2]",
    "since=null": None,
    "note=": "",
    "few=[1,2]": [1, 2],
}


def blocks(language: str) -> list[str]:
    return re.findall(rf"(?s)```{language}\n(.*?)```", README)


def test_the_readme_s_python_runs(lakes, monkeypatch, capsys):
    vault, offline = VaultConfig(secret_store=MemorySecrets()), RuntimesConfig(auto_create=False)
    names: dict[str, Any] = {}
    printed, built = [], []
    with toft.init(tenant="t", vault=vault, runtimes=offline) as s:
        monkeypatch.setattr(toft, "init", lambda: s)
        for example in blocks("python"):
            exec(compile(example, "README.md", "exec"), names)
            printed.append(capsys.readouterr().out)
            built.append(names.get("p"))
        built[-1].save()
        built[-1].run()
    direct, _, dry, _, document, sliced, renamed = printed
    told = blocks("text")
    assert (direct, document, sliced, renamed) == (told[0], *told[2:])
    assert [line.split()[:3] for line in dry.splitlines()[:4]] == [
        line.split()[:3] for line in told[1].splitlines()[:4]
    ]
    assert names["report"]["dry_run"] and names["again"].document == built[3].document
    assert ids(lakes, "sales.big") == [3, 4, 5]
    assert ids(lakes, "sales.late") == [1, 2, 4]


def test_the_readme_s_commands_run(lakes, monkeypatch, capsys):
    """On a pipeline with two revisions, whose variable has a value."""
    monkeypatch.setenv("TOFT_TENANT", "t")
    document = blocks("json")[0]
    for text in (document, document.replace("amount >= 3", "amount > 3")):
        assert main(["pipeline", "save", "--document", text]) == 0
    (commands,) = [block for block in blocks("sh") if "pipeline new" not in block]
    lines = [shlex.split(line, comments=True) for line in commands.splitlines()]
    assert len(lines) == 11 and all(line[0] == "toft" for line in lines)
    for line in lines:
        code = main(line[1:])
        assert code == 0, (line, capsys.readouterr().err)
    assert sorted(ids(lakes, "sales.big")) == [4, 5]
    assert ok(lakes.dispatch("pipeline.load", name="large_orders"))["rev"] == 2


def test_the_table_of_what_var_makes_of_a_text_is_true():
    typed = [one for cell in TYPED for one in re.findall(r"`([^`]+)`", cell)]
    assert sorted(typed) == sorted(BECOMES)
    (variables,) = [field for field in describe(RunParams) if field.name == "vars"]
    for text, value in BECOMES.items():
        read = cli_value([text], variables.type)
        assert read == {text.partition("=")[0]: value}, text
        assert type(next(iter(read.values()))) is type(value), text


def test_the_readme_lists_every_step_with_its_args_and_an_example():
    listed = dict(re.findall(r"(?m)^\| `(\w+)` \| ([^|]*) \|", STEPS))
    assert set(listed) == set(OPS)
    for name, op in OPS.items():
        for arg in op.args.__dataclass_fields__:
            assert f"`{arg}`" in listed[name], (name, arg)
        assert re.search(rf"(?m)^(?:>>>|\.\.\.) .*\bpl\.{name}\(", STEPS), name


def test_the_readme_s_examples_give_what_it_says(lakes):
    said: list[str] = []
    names = {"pa": pa, "pl": lakes.pipeline}
    example = "".join(re.findall(r"(?s)```pycon\n(.*?)```", STEPS))
    test = doctest.DocTestParser().get_doctest(example, names, "README", "README.md", 0)
    doctest.DocTestRunner(verbose=False).run(test, out=said.append)
    assert test.examples and said == []
