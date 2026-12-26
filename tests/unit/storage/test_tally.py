"""What a level's scopes come to in the global view."""

from __future__ import annotations

from toft.dispatch import Dispatcher
from toft.testing import ok


def told(d: Dispatcher, *, sizes: bool = False) -> dict[str, int]:
    asked = {"since": "2026-12-01", "until": "2026-12-02", "sizes": sizes}
    (mine,) = (told for told in d.tallies(asked) if told.module == "storage")
    return ok(mine.result).report["held"]


def size_of(d: Dispatcher, scope: str) -> int:
    return ok(d.dispatch("storage.show", scope=scope, size=True)).report["bytes"]


def test_a_level_with_no_catalog_has_no_scope(d):
    assert told(d) == {"scopes": 0, "projects": 0}


def test_it_counts_the_scopes_a_list_shows_and_the_projects_that_are_not_archived(d):
    for scope, kind in {"files": "folder", "sales": "lake", "work/a": "project"}.items():
        ok(d.dispatch("storage.create", scope=scope, kind=kind))
    ok(d.dispatch("storage.create", scope="work/b", kind="project"))
    ok(d.dispatch("storage.mark", scope="work/b", status="archived"))
    listed = ok(d.dispatch("storage.list")).report["scopes"]
    held = told(d)
    assert held == {"scopes": len(listed), "projects": 1}


def test_what_the_scopes_take_is_read_when_asked_for(d, files):
    for scope, kind in {"files": "folder", "sales": "lake"}.items():
        ok(d.dispatch("storage.create", scope=scope, kind=kind))
        (files / scope / "a.bin").write_bytes(b"x" * 1000)
    held = told(d, sizes=True)
    each = {name: size_of(d, name) for name in ("files", "sales")}
    assert held["bytes"] == sum(each.values()) > 2000 and held["unread_folders"] == 0
    assert held["lake_bytes"] == each["sales"]


def test_a_scope_that_cannot_be_read_costs_its_own_bytes_alone(d, files, link):
    for scope in ("files", "gone", "linked"):
        ok(d.dispatch("storage.create", scope=scope, kind="folder"))
        (files / scope / "a.bin").write_bytes(b"x" * 1000)
    (files / "gone").rename(files.parent / "elsewhere")
    (files / "linked").rename(files.parent / "outside")
    link(files / "linked", files.parent / "outside")
    held = told(d, sizes=True)
    assert held["bytes"] == size_of(d, "files")
    assert held["unread_folders"] == 2
