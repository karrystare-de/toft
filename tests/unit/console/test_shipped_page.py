"""The built page that ships with toft (`src/toft/console/web`, built from `console/`): all it
loads is there, served by the console itself, and nothing of it needs what the console's
Content-Security-Policy refuses. CI's `console front end` job builds it again and compares."""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path

from toft.console.pages import WEB, Pages

CONSOLE = Path(__file__).parents[3] / "console"


class Loaded(HTMLParser):
    """What a page loads by itself, and what of it is written inside the page."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.files: list[str] = []
        self.inline: list[str] = []
        self._in: str | None = None
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        self.inline += [n for n in given if n == "style" or n.startswith("on")]
        if tag in ("script", "link"):
            self.files.append(given.get("src") or given.get("href") or "")
        self._in = tag if tag in ("script", "style") else None

    def handle_data(self, data: str) -> None:
        if self._in and data.strip():
            self.inline.append(data)


def test_the_page_loads_only_files_the_console_serves():
    pages = Pages.read()
    index = Loaded(pages.index[0].decode("utf-8"))
    assert index.inline == []
    assert len(index.files) >= 3  # its script, its styles, its icon
    assert set(index.files) <= set(pages.files)
    assert [kind for _, kind in pages.files.values() if kind == "text/javascript"]


def test_it_has_one_place_for_its_look_before_all_it_loads():
    """The console writes the look there (`test_look.py`), so no page shows white first."""
    page = Pages.read().index[0].decode("utf-8")
    assert page.count('content="light dark"') == 1
    assert page.index('<meta name="color-scheme" content="light dark"') < page.index("<link")
    for look in ("light", "dark"):
        served = Pages.read().page_in(look)[0].decode("utf-8")
        assert served == page.replace('content="light dark"', f'content="{look}"')


def test_the_licences_of_the_packages_in_it_ship_with_it():
    """MIT asks for its notice in every copy, and the build's own files hold none."""
    notice = (WEB / "licences.md").read_text(encoding="utf-8")
    uses = json.loads((CONSOLE / "package.json").read_text(encoding="utf-8"))["dependencies"]
    editor = {"commands", "language", "legacy-modes", "search", "state", "view"}
    parts = {f"@codemirror/{part}" for part in editor} | {"@lezer/highlight", "@lezer/markdown"}
    diagrams = {"flowchart", "sequence", "er", "state"}
    drawing = {f"@mermaid-js/diagram-{kind}" for kind in diagrams} | {"@mermaid-js/mermaid-base"}
    known = {"cytoscape", "vue", "vue-router"} | parts | drawing
    assert set(uses) == known, "is the new package's notice there?"
    # vue itself is a list of its parts' names, and what is built holds those parts
    mermaid = uses["@mermaid-js/mermaid-base"]  # which comes in parts of its own too
    within = {"@vue/runtime-dom": uses["vue"], "@mermaid-js/core": mermaid}
    for name, version in ({**uses, **within, "@mermaid-js/shared": mermaid}).items():
        if name != "vue":
            assert f"## {name} - {version} (MIT)" in notice
    for of_one in notice.split("\n## ")[1:]:
        assert "Permission is hereby granted, free of charge" in of_one, of_one.splitlines()[0]
    assert "Copyright (c) 2017 Braintree" in notice  # of code that Mermaid took over
    assert "Copyright (c) 2018-present, Yuxi (Evan) You" in notice
    assert "Copyright (c) 2019-present Eduardo San Martin Morote" in notice


def test_no_file_of_it_names_another_site():
    """But for the names of XML's vocabularies, where Vue's messages point a reader, and the
    address that stands for any in Mermaid's message on how a link is written."""
    known = {b"http://www.w3.org", b"https://vuejs.org"}
    for name, (body, _) in Pages.read().files.items():
        found = set(re.findall(rb"(?:https?:|wss?:|[\"'(])//[\w.-]+", body))
        example = {b"https://example.com"} if name.startswith("/assets/worker-") else set()
        assert found <= known | example, name
