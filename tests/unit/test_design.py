"""The design (docs/superpowers/specs/2026-12-13-toft-design.md): its table of contents has its
headings, and what it leaves for the later phase is in no part of toft."""

from __future__ import annotations

import os
import re

from toft import modules

from .test_every_link import ROOT, headings_of

DESIGN = ROOT / "docs/superpowers/specs/2026-12-13-toft-design.md"
BEGIN, END = "<!-- contents: begin", "<!-- contents: end -->"
LATER = {"Sources": "sources", "Dictionaries": "dictionaries"}


def contents(text: str) -> str:
    """A line for each heading of two or three #, with a link to it."""
    lines = []
    for level, title, name in headings_of(text):
        if level in (2, 3) and title != "Contents":
            plain = re.sub(r" *\*\([^)]*\)\*$", "", title)  # who decided it stands in the text
            lines.append(f"{'  ' * (level - 2)}- [{plain}](#{name})")
    return "\n".join(lines) + "\n"


def test_the_table_of_contents_has_each_heading():
    text = DESIGN.read_text("utf-8")
    start = text.index("\n", text.index(BEGIN)) + 1
    end = text.index(END)
    if os.environ.get("TOFT_WRITE_CONTENTS"):
        DESIGN.write_text(text[:start] + contents(text) + text[end:], "utf-8", newline="\n")
        return
    assert text[start:end] == contents(text), "write it again with TOFT_WRITE_CONTENTS=1"


def test_sources_and_dictionaries_are_the_later_phase_and_nothing_else_is():
    names = {spec.name for spec in modules.MODULES}
    assert names.isdisjoint({*LATER.values(), "source", "dictionary"})
    screens = (ROOT / "console/src/screens.ts").read_text("utf-8")
    assert re.findall(r"\blater\(\d+, '(\w+)', '(\w+)'", screens) == list(LATER.items())
    status = DESIGN.read_text("utf-8").partition("## Contents")[0]
    assert all(name in status for name in LATER)
