"""Each link of a document to a file here, or to a heading of one, leads to something that is there.
A link to the web is not followed: a test needs no network."""

from __future__ import annotations

import re
import subprocess
from functools import cache
from pathlib import Path
from urllib.parse import unquote

import pytest

from .test_every_command import PLANS, ROOT

LINK = re.compile(r"(?<!!)\[[^\]\n]*(?:\n[^\]\n]*)?\]\(([^)\s]+)\)")
CODE = re.compile(r"(?ms)^( *)(`{3,}).*?^\1\2`*\s*$|(?<!`)(`+)(?!`).+?(?<!`)\3(?!`)")


def documents() -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, encoding="utf-8", check=True
    ).stdout.split()
    return [f for f in listed if not f.startswith(PLANS)]


def headings_of(text: str) -> list[tuple[int, str, str]]:
    """Each heading of a document: how deep it is, its words, and the name that GitHub gives it for
    a link."""
    seen: dict[str, int] = {}
    found = []
    text = re.sub(r"(?ms)^( *)(`{3,}).*?^\1\2`*\s*$", "", text)
    for marks, title in re.findall(r"(?m)^(#{1,6}) +(.+?) *#*$", text):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)|[*`]", r"\1", title)
        name = re.sub(r"[^\w\- ]", "", plain.lower()).replace(" ", "-")
        count = seen[name] = seen.get(name, -1) + 1
        found.append((len(marks), title, f"{name}-{count}" if count else name))
    return found


@cache
def headings(document: Path) -> frozenset[str]:
    return frozenset(name for _, _, name in headings_of(document.read_text("utf-8")))


def leads_nowhere(document: Path, link: str) -> bool:
    file, _, heading = unquote(link).partition("#")
    target = (document.parent / file) if file else document
    return not target.exists() or bool(heading and heading not in headings(target))


@pytest.mark.parametrize("document", documents())
def test_each_link_of_a_document_leads_to_something(document):
    file = ROOT / document
    links = LINK.findall(CODE.sub("", file.read_text("utf-8")))
    here = [link for link in links if not re.match(r"[a-z]+:", link)]
    assert [link for link in here if leads_nowhere(file, link)] == []


FOR_BUILDERS = [
    "console",
    "plugins",
    "src/toft/contracts",
    "src/toft/core",
    "src/toft/dispatch",
    "src/toft/worker",
    "toolkit/template",
]


@pytest.mark.parametrize("folder", FOR_BUILDERS)
def test_a_readme_that_a_user_does_not_need_says_so_in_its_first_line(folder):
    title, _, first, *_ = (ROOT / folder / "README.md").read_text("utf-8").splitlines()
    assert title.startswith("# ") and first.startswith("For whoever builds ")


def test_each_part_of_toft_has_a_readme():
    parts = [
        *(ROOT / "src/toft").iterdir(),
        *(ROOT / "plugins").iterdir(),
        *(ROOT / "toolkit/tools").iterdir(),
        *(ROOT / "toolkit/utils").iterdir(),
    ]
    folders = [part for part in parts if any(part.glob("*.py")) or (part / "src").is_dir()]
    assert len(folders) > 200
    assert [part.name for part in folders if not (part / "README.md").is_file()] == []
