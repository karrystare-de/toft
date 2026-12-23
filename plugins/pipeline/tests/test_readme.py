"""The step catalogue in the README: it has every op, and its examples give what it says."""

from __future__ import annotations

import doctest
import re
from pathlib import Path

import pyarrow as pa

from toft_pipeline.document import PipelineDocument
from toft_pipeline.ops import OPS

README = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
STEPS = README.partition("**The steps.**")[2].partition("**Building a pipeline.**")[0]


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


def test_the_readme_s_document_validates():
    (text,) = re.findall(r"(?s)```json\n(\{\n  \"schema_version\".*?)```", README)
    PipelineDocument.from_json(text).validate()
