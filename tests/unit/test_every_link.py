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


@cache
def headings(document: Path) -> frozenset[str]:
    """The names that GitHub gives a document's headings, for a link to one."""
    seen: dict[str, int] = {}
    names = set()
    text = re.sub(r"(?ms)^( *)(`{3,}).*?^\1\2`*\s*$", "", document.read_text("utf-8"))
    for title in re.findall(r"(?m)^#{1,6} +(.+?) *#*$", text):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)|[*`]", r"\1", title)
        name = re.sub(r"[^\w\- ]", "", plain.lower()).replace(" ", "-")
        count = seen[name] = seen.get(name, -1) + 1
        names.add(f"{name}-{count}" if count else name)
    return frozenset(names)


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
