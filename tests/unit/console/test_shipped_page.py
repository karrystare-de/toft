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


def test_the_licences_of_the_packages_in_it_ship_with_it():
    """MIT asks for its notice in every copy, and the build's own files hold none."""
    notice = (WEB / "licences.md").read_text(encoding="utf-8")
    uses = json.loads((CONSOLE / "package.json").read_text(encoding="utf-8"))["dependencies"]
    editor = {"commands", "language", "search", "state", "view"}
    parts = {f"@codemirror/{part}" for part in editor} | {"@lezer/highlight", "@lezer/markdown"}
    known = {"cytoscape", "vue", "vue-router"} | parts
    assert set(uses) == known, "is the new package's notice there?"
    # vue itself is a list of its parts' names, and what is built holds those parts
    for name, version in ({**uses, "@vue/runtime-dom": uses["vue"]}).items():
        if name != "vue":
            assert f"## {name} - {version} (MIT)" in notice
    assert notice.count("## ") == notice.count("Permission is hereby granted, free of charge")
    assert "Copyright (c) 2018-present, Yuxi (Evan) You" in notice
    assert "Copyright (c) 2019-present Eduardo San Martin Morote" in notice


def test_no_file_of_it_names_another_site():
    """But for the names of XML's vocabularies, and where Vue's messages point a reader."""
    for name, (body, _) in Pages.read().files.items():
        found = set(re.findall(rb"(?:https?:|wss?:|[\"'(])//[\w.-]+", body))
        assert found <= {b"http://www.w3.org", b"https://vuejs.org"}, name
