"""What the console's Runtimes screen reads without a run (ticket 50): `runtimes.overview`, every
runtime with what the doctor finds wrong with it, and `runtimes.show`, which changes nothing."""

from __future__ import annotations

from pathlib import Path

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.errors import ErrorCategory
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.runtimes import MODULE as RUNTIMES
from toft.storage import MODULE as STORAGE

from .conftest import STORE, _Definition, ago, err, failure, ok, rows, set_row


def overview(d) -> dict[str, dict]:
    return {r["name"]: r for r in ok(d.read("runtimes.overview"))["runtimes"]}


def test_the_overview_has_each_runtime_with_what_the_doctor_finds(d, storage):
    for name in ("default", "dev", "old", "fine"):
        ok(d.dispatch("runtimes.create", name=name, features=["db"]))
    storage.stale["runtimes/dev"] = {"plugins/db/pyproject.toml": {"runtime": "a", "main": "b"}}
    set_row("old", status="expired", expires_at=ago(2))
    storage.sizes[STORE] = 3 * 1024**3
    found = overview(d)
    assert list(found) == ["default", "dev", "fine", "old"]
    assert found["dev"]["features"] == ["db"] and found["dev"]["status"] == "ready"
    assert ok(d.read("runtimes.overview", name="dev"))["runtimes"] == [found["dev"]]
    assert ok(d.read("runtimes.overview", name="nope"))["runtimes"] == []
    assert found["default"]["is_default"] and not found["dev"]["is_default"]
    by_doctor = ok(d.dispatch("runtimes.doctor"))["findings"]
    mine = [f for r in found.values() for f in r["findings"]]
    assert mine == [f for f in by_doctor if f["runtime"]] and len(mine) == 2


def test_the_overview_counts_no_size_and_changes_nothing(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    before, start = rows(), len(storage.calls)
    overview(d)
    assert rows() == before
    assert {op for op, _, _ in storage.calls[start:]} == {"storage.env_status"}


def test_the_overview_is_no_run_whoever_asks_for_it(d):
    ok(d.dispatch("runtimes.create", name="dev"))
    ok(d.dispatch("runtimes.overview"))  # with recording on, as the command line calls it
    ran = [run["operation"] for run in ok(d.read("runs.list"))["runs"]]
    assert "runtimes.create" in ran and "runtimes.overview" not in ran


def test_the_overview_says_of_a_runtime_that_it_could_not_be_looked_at(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    storage.fail["storage.env_status"] = failure("LOCK_UNREADABLE", ErrorCategory.EXTERNAL)
    (finding,) = overview(d)["dev"]["findings"]
    assert finding["code"] == "LOCK_UNREADABLE" and finding["fix"]


def test_a_pipelines_own_runtime_says_whose_it_is(d, storage):
    gone = new_id()
    for name in ("draft", "gone", "dev"):
        ok(d.dispatch("runtimes.create", name=name))
    set_row("draft", made_by="pipeline", made_for="draft:sales")
    set_row("gone", made_by="pipeline", made_for=f"pipeline:{gone}")
    found = overview(d)
    assert found["draft"]["owner"] == {"name": "sales", "state": "draft"}
    assert found["gone"]["owner"] == {"name": gone, "state": "gone"}
    assert found["dev"]["owner"] is None


def files_of(level: Path) -> set[str]:
    return {p.relative_to(level).as_posix() for p in level.rglob("*")}


def test_looking_makes_no_catalog_where_there_is_none(create):
    create("acme")
    level = toft_home() / "tenants/acme"
    before = files_of(level)
    with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
        for spec in (STORAGE, ARTIFACTS, RUNTIMES):
            d.register(spec)
        said = ok(d.read("runtimes.overview"))
        assert said == {"runtimes": [], "store_large_at": 2 * 1024**3}
        err(d.read("runtimes.show", name="dev"), "RUNTIME_NOT_FOUND")
    assert files_of(level) == before


def test_showing_one_changes_nothing(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    ok(d.dispatch("runtimes.create", name="default"))
    before, start = rows(), len(storage.calls)
    shown = ok(d.read("runtimes.show", name="dev"))
    assert shown["owner"] is None and shown["is_default"] is False
    assert ok(d.read("runtimes.show", name="default"))["is_default"] is True
    assert rows() == before
    assert shown["definition"].endswith("# runtimes/dev/runtime.toml\n")
    seen = {op for op, _, _ in storage.calls[start:]}
    assert seen == {"storage.env_status", "storage.read_path"}


def test_one_whose_definition_cant_be_read_shows_the_rest(d, storage, monkeypatch):
    ok(d.dispatch("runtimes.create", name="dev"))
    with monkeypatch.context() as patched:  # one that an editor saved in another encoding
        patched.setattr(_Definition, "read_text", lambda self: b"\xff\xfe#".decode("utf-8"))
        shown = ok(d.read("runtimes.show", name="dev"))
    assert shown["definition"] is None and shown["installed"]
    storage.fail["storage.read_path"] = failure("FILE_NOT_FOUND", ErrorCategory.NOT_FOUND)
    shown = ok(d.read("runtimes.show", name="dev"))
    assert shown["definition"] is None and shown["installed"]


# -- where one is ----------------------------------------------------------------------------------


def test_a_runtime_that_is_removed_is_gone_from_recent_and_marked_among_the_pins(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))

    def gone() -> list[list[bool]]:
        both = ok(d.dispatch("artifacts.pages", by_day=True))
        return [[one["gone"] for one in both[of]] for of in ("pins", "recent")]

    for action in ("visit", "pin"):
        ok(d.dispatch("artifacts.views", action=action, page="runtimes/dev"))
    assert gone() == [[False], [False]]
    where = ok(d.dispatch("runtimes.whereabouts", names=["dev", "old"]))["names"]
    assert [where[name]["state"] for name in ("dev", "old")] == ["there", "gone"]
    ok(d.dispatch("runtimes.remove", name="dev"))
    assert gone() == [[True], []]
