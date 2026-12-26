"""What a level's scopes come to in the global view."""

from __future__ import annotations

from typing import Any

from toft.dispatch import Dispatcher
from toft.storage import scopes, tally
from toft.testing import ok


def report(d: Dispatcher, *, sizes: bool = False) -> dict[str, Any]:
    asked = {"since": "2026-12-01", "until": "2026-12-02", "sizes": sizes}
    (mine,) = (told for told in d.tallies(asked) if told.module == "storage")
    return ok(mine.result).report


def told(d: Dispatcher, *, sizes: bool = False) -> dict[str, int]:
    return report(d, sizes=sizes)["held"]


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
    found = report(d, sizes=True)
    assert found["held"]["bytes"] == size_of(d, "files")
    assert found["held"]["unread_folders"] == 2 and found["held"]["lake_bytes"] == 0
    assert found["unread"] == "SCOPE_FOLDER_MISSING"
    assert report(d)["unread"] is None  # nobody asked for the sizes


def test_what_a_level_takes_is_not_known_when_none_of_its_folders_is_there(d, files):
    for scope, kind in {"files": "folder", "sales": "lake"}.items():
        ok(d.dispatch("storage.create", scope=scope, kind=kind))
    files.rename(files.with_name("elsewhere"))
    found = report(d, sizes=True)
    assert found["held"] == {
        "scopes": 2, "projects": 0, "bytes": None, "lake_bytes": None, "unread_folders": 2,
    }  # fmt: skip
    assert found["unread"] == "SCOPE_FOLDER_MISSING"


def test_a_lake_that_can_t_be_read_whole_leaves_what_the_lakes_take_unknown(d, files, monkeypatch):
    for scope, kind in {"files": "folder", "sales": "lake", "small": "lake"}.items():
        ok(d.dispatch("storage.create", scope=scope, kind=kind))
        (files / scope / "a.bin").write_bytes(b"x" * 1000)
    sized = scopes.sized

    def refused(tenant: Any, row: scopes.ScopeRow) -> Any:
        size, said = sized(tenant, row)
        return ({**size, "unread": 1}, said) if row.name == "sales" else (size, said)

    monkeypatch.setattr(tally, "sized", refused)
    found = report(d, sizes=True)
    assert found["held"]["bytes"] >= 3000 and found["held"]["lake_bytes"] is None
    assert found["unread"] == "FOLDER_UNREADABLE"
