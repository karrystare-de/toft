"""Looking into the trash: how long each entry is still kept, by the rule gc takes them by; what has
an entry's place now; and gc of the entries that a question named, and of no other."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest

from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import trash as module
from toft.storage.catalog import StorageCatalog
from toft.storage.configs import StorageConfig

from .conftest import as_, err, ok
from .test_restore import restore, slots, trash, work  # noqa: F401
from .test_runtime_scopes import RUNTIMES, make_sealed


def listed(d) -> list[dict]:
    return ok(d.dispatch("storage.trash_list"))["trash"]


def ago(home, trash_id: str, **passed: float) -> None:
    """Make trash entry `trash_id` one that went there so long ago."""
    when = (datetime.now(UTC) - timedelta(**passed)).isoformat(timespec="seconds")
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        cat.execute("UPDATE trash SET deleted_at = ? WHERE id = ?", (when, trash_id))


def place(d, trash_id: str) -> dict:
    return ok(d.read("storage.trash_place", trash_id=trash_id))


# -- how long it is kept ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("passed", "left"),
    [
        ({}, 7),
        ({"hours": 23}, 7),  # a day that has begun counts
        ({"days": 1, "minutes": 1}, 6),
        ({"days": 6, "hours": 23}, 1),
        ({"days": 7, "seconds": 5}, 0),
        ({"days": 40}, 0),
        ({"days": -2}, 9),  # a clock that was wrong: gc keeps it as long
    ],
)
def test_the_days_left_run_out_when_gc_would_take_it(d, home, work, passed, left):  # noqa: F811
    tid = trash(d, path="raw/a.csv")
    ago(home, tid, **passed)
    (entry,) = listed(d)
    assert entry["days_left"] == left
    would_go = ok(d.dispatch("storage.gc", dry_run=True))["items"]
    assert [i["trash_id"] for i in would_go] == ([tid] if left == 0 else [])


def test_the_days_are_the_configs(home, work, d):  # noqa: F811
    tid = trash(d, path="raw/a.csv")
    ago(home, tid, days=2)
    with Dispatcher(TenantContext.at(home, "acme"), {"storage": StorageConfig(trash_days=30)},
                    NullRunStore()) as longer:  # fmt: skip
        longer.register(STORAGE)
        assert [i["days_left"] for i in listed(longer)] == [28]
        assert ok(longer.read("storage.trash_list"))["trash_days"] == 30


def test_the_list_says_which_module_brings_an_entry_back(d, files, work):  # noqa: F811
    d.register(RUNTIMES)
    make_sealed(d, files)
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ok(d.dispatch("dataset.write", scope="erp", relative="orders/part-0.parquet"))
    ok(d.dispatch("notes.write", scope="notes", relative="a.md"))
    trash(d, path="raw/a.csv")
    ok(as_(d, "dataset", "storage.trash", scope="erp", path="orders"))
    trash(d, scope="erp")
    ok(as_(d, "notes", "storage.trash", scope="notes", path="a.md"))
    ok(as_(d, "runtimes", "storage.trash", scope="runtimes/dev"))
    assert [i["lake"] for i in listed(d)] == [None, "erp", None, None, None]
    assert [(i["scope"], i["path"], i["restored_by"]) for i in listed(d)] == [
        ("work/q3", "raw/a.csv", "storage"),
        ("erp", "orders", "dataset"),
        ("erp", None, "storage"),
        ("notes", "a.md", None),
        ("runtimes/dev", None, None),
    ]
    for entry in listed(d):
        if entry["restored_by"] is None:
            err(restore(d, entry["trash_id"]), "SCOPE_OWNED")


# -- a place that is taken -------------------------------------------------------------------------


def test_a_conflict_says_what_is_there_now(d, work):  # noqa: F811
    tid = trash(d, path="raw/a.csv")
    (work / "raw/a.csv").write_bytes(b"x" * 98304)
    at = datetime(2026, 11, 3, 16, 20).astimezone()
    os.utime(work / "raw/a.csv", (at.timestamp(), at.timestamp()))
    e = err(restore(d, tid), "RESTORE_CONFLICT")
    assert e.message == (
        "work/q3:raw/a.csv is taken again, by a file of 96.0 KiB, changed 2026-11-03 16:20"
    )
    there = place(d, tid)
    assert (there["free"], there["scope_trash_id"]) == ("a-2.csv", None)
    ok(restore(d, tid, as_=there["free"]))
    assert (work / "raw/a-2.csv").read_bytes() == b"12345"


def test_a_folder_and_a_link_in_its_place_are_named(d, work, link, link_kind):  # noqa: F811
    tid = trash(d, path="raw")
    (work / "raw").mkdir()
    assert "by a folder, changed " in err(restore(d, tid), "RESTORE_CONFLICT").message
    os.rmdir(work / "raw")
    (work / "other").mkdir()
    link(work / "raw", work / "other", link_kind)
    assert "by a link, changed " in err(restore(d, tid), "RESTORE_CONFLICT").message


def test_a_scope_in_its_place_is_named_by_when_it_was_made(d, work):  # noqa: F811
    tid = trash(d)
    ok(d.dispatch("storage.create", scope="work/q3"))
    made = ok(d.dispatch("storage.show", scope="work/q3"))["created_at"]
    assert place(d, tid)["free"] == "q3-2"
    here = f"{datetime.fromisoformat(made).astimezone():%Y-%m-%d %H:%M}"
    message = err(restore(d, tid), "RESTORE_CONFLICT").message
    assert message == f"scope 'work/q3' is taken again, by a scope, made {here}"


def test_a_folder_in_a_scopes_place_is_named(d, files, work):  # noqa: F811
    tid = trash(d)
    (files / "work/q3").mkdir()
    assert "by a folder, changed " in err(restore(d, tid), "RESTORE_CONFLICT").message


def test_a_free_place_is_told_and_nothing_is_made(d, home, work):  # noqa: F811
    tid = trash(d, path="raw/a.csv")
    os.rmdir(work / "raw")
    assert place(d, tid) == {"trash_id": tid, "free": None, "scope_trash_id": None}
    assert not (work / "raw").exists() and slots(home) == [tid]


def test_a_lake_table_has_no_free_name_as_it_comes_back_under_its_own(d, files):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ok(d.dispatch("dataset.write", scope="erp", relative="orders/part-0.parquet"))
    tid = ok(as_(d, "dataset", "storage.trash", scope="erp", path="orders"))["trash_id"]
    ok(d.dispatch("dataset.write", scope="erp", relative="orders/part-1.parquet"))
    assert place(d, tid)["free"] is None


def test_a_scope_that_a_backup_brought_back_has_no_free_name(d, home, work):  # noqa: F811
    """It is there, and under no name can it be there twice."""
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        row = cat.scope("work/q3")
        tid = trash(d)
        cat.add(row)
    assert "this very scope" in err(restore(d, tid), "RESTORE_CONFLICT").message
    assert place(d, tid)["free"] is None


def test_the_scope_that_went_later_is_named_by_its_trash_id(d, work):  # noqa: F811
    """By the scope's own id: another of that name may be in the trash too."""
    file = trash(d, path="raw/a.csv")
    ours = trash(d)
    ok(d.dispatch("storage.create", scope="work/q3"))
    other = trash(d)
    assert place(d, file)["scope_trash_id"] == ours != other
    e = err(restore(d, file), "SCOPE_NOT_FOUND")
    assert f"toft storage restore {ours}" in e.hint and f"toft storage restore {file}" in e.hint
    ok(restore(d, ours))
    ok(restore(d, file))


@pytest.mark.parametrize("how", ["restored as another", "renamed", "moved"])
def test_a_scope_that_has_another_name_now_is_named_by_it(d, work, how):  # noqa: F811
    """And no other scope of its old name is offered, though one is in the trash."""
    file = trash(d, path="raw/a.csv")
    now = "work/q3-old" if how != "moved" else "old/q3"
    if how == "restored as another":
        ok(restore(d, trash(d), as_="q3-old"))
    elif how == "renamed":
        ok(d.dispatch("storage.rename", scope="work/q3", new="q3-old"))
    else:
        ok(d.dispatch("storage.move", scope="work/q3", under="old"))
    ok(d.dispatch("storage.create", scope="work/q3"))
    other = trash(d)
    e = err(restore(d, file), "SCOPE_NOT_FOUND")
    assert e.message == f"the scope work/q3 it came from is called {now} now"
    assert other not in e.hint and "toft storage" in e.hint
    assert place(d, file) == {"trash_id": file, "free": None, "scope_trash_id": None}
    if how != "moved":
        assert "(toft storage rename work/q3-old q3)" in e.hint
        ok(d.dispatch("storage.rename", scope="work/q3-old", new="q3"))
        ok(restore(d, file))


def test_of_the_scopes_of_its_name_the_last_one_is_offered(d, work):  # noqa: F811
    """When the very scope is gone for good."""
    file, ours = trash(d, path="raw/a.csv"), trash(d)
    ok(d.dispatch("storage.gc", older_than="0s", only=(ours,)))
    of_its_name = []
    for _ in range(2):
        ok(d.dispatch("storage.create", scope="work/q3"))
        of_its_name.append(trash(d))
    assert place(d, file)["scope_trash_id"] == of_its_name[1]


def test_a_scope_that_is_gone_for_good_is_made_again(d, work):  # noqa: F811
    file, scope = trash(d, path="raw/a.csv"), trash(d)
    ok(d.dispatch("storage.gc", older_than="0s", only=(scope,)))
    assert place(d, file)["scope_trash_id"] is None
    assert "toft storage create work/q3" in err(restore(d, file), "SCOPE_NOT_FOUND").hint


def test_a_place_is_told_of_no_entry_that_is_gone(d, work):  # noqa: F811
    tid = trash(d, path="raw/a.csv")
    ok(restore(d, tid))
    e = err(d.read("storage.trash_place", trash_id=tid), "TRASH_NOT_FOUND")
    assert "toft storage trash" in e.hint


# -- gc of what a question named -------------------------------------------------------------------


def test_gc_takes_only_the_entries_it_is_given(d, home, work):  # noqa: F811
    (work / "raw/b.csv").write_bytes(b"b")
    first, second = trash(d, path="raw/a.csv"), trash(d, path="raw/b.csv")
    late = trash(d, path="raw")  # it came in while the question stood there
    done = ok(d.dispatch("storage.gc", older_than="0s", only=(first, second)))
    assert [i["trash_id"] for i in done["emptied"]] == [first, second]
    assert (done["total_bytes"], done["skipped"], slots(home)) == (6, 0, [late])


def test_gc_leaves_a_given_entry_that_is_not_old_enough_or_was_restored(d, home, work):  # noqa: F811
    (work / "raw/b.csv").write_bytes(b"b")
    old, new = trash(d, path="raw/a.csv"), trash(d, path="raw/b.csv")
    ago(home, old, days=8)
    back = trash(d, path="raw")
    ok(restore(d, back))
    done = ok(d.dispatch("storage.gc", only=(old, new, back)))
    assert [i["trash_id"] for i in done["emptied"]] == [old] and done["skipped"] == 2
    assert slots(home) == [new] and (work / "raw").is_dir()


def test_a_dry_run_lists_only_the_entries_it_is_given(d, home, work):  # noqa: F811
    first, second = trash(d, path="raw/a.csv"), trash(d, path="raw")
    would_go = ok(d.dispatch("storage.gc", older_than="0s", only=(first,), dry_run=True))
    assert [i["trash_id"] for i in would_go["items"]] == [first]
    assert (would_go["total_bytes"], would_go["skipped"]) == (5, 0)
    assert slots(home) == sorted([first, second])


def test_an_id_in_small_letters_is_the_same_entry(d, home, work):  # noqa: F811
    first, second = trash(d, path="raw/a.csv"), trash(d, path="raw")
    done = d.dispatch("storage.gc", older_than="0s", only=(first.lower(), first))
    assert [i["trash_id"] for i in ok(done)["emptied"]] == [first]
    assert (done.report["skipped"], done.warnings, slots(home)) == (0, (), [second])


@pytest.mark.parametrize("dry_run", [False, True])
def test_an_id_that_the_trash_does_not_hold_is_said_with_the_closest(d, home, work, dry_run):  # noqa: F811
    tid = trash(d, path="raw/a.csv")
    typed = tid[:-1] + ("0" if tid[-1] != "0" else "1")
    done = d.dispatch("storage.gc", older_than="0s", only=(typed, "no id"), dry_run=dry_run)
    assert ok(done)["skipped"] == 2 and slots(home) == [tid]
    (warning,) = done.warnings
    assert warning.code == "TRASH_NOT_FOUND"
    assert warning.message == "nothing in the trash has 2 of the 2 ids given"
    assert f"Did you mean `{tid}` (work/q3 raw/a.csv)?" in warning.hint
    assert "toft storage trash" in warning.hint


def test_the_closest_is_never_an_entry_that_is_only_as_old(d, home, work):  # noqa: F811
    """What `gc` is given goes for good: a hint names no other entry than the one that was meant."""
    gone, other = trash(d, path="raw/a.csv"), trash(d, path="raw")
    ok(restore(d, other))
    ok(restore(d, gone))
    trash(d, path="raw")
    (warning,) = d.dispatch("storage.gc", older_than="0s", only=(gone,)).warnings
    assert warning.message == "nothing in the trash has the id given"
    assert "Did you mean" not in warning.hint


def test_an_entry_that_is_not_old_enough_is_said_with_what_takes_it(d, home, work):  # noqa: F811
    tid = trash(d, path="raw/a.csv")
    done = d.dispatch("storage.gc", only=(tid,))
    assert ok(done)["skipped"] == 1 and slots(home) == [tid]
    (warning,) = done.warnings
    assert warning.code == "TRASH_KEPT" and "1 entry given" in warning.message
    assert "what is 7d old" in warning.hint and "--older-than 0s" in warning.hint


def test_gc_of_no_entry_takes_none(d, home, work):  # noqa: F811
    tid = trash(d, path="raw/a.csv")
    assert ok(d.dispatch("storage.gc", older_than="0s", only=()))["emptied"] == []
    assert slots(home) == [tid]


def test_gc_of_given_entries_leaves_what_another_gc_began_with_but_not_its_leavings(
    d, home, work  # noqa: F811
):  # fmt: skip
    """One that is still listed was in no question; one that is listed no more was in an earlier."""
    (work / "raw/b.csv").write_bytes(b"b")
    named, begun = trash(d, path="raw/a.csv"), trash(d, path="raw/b.csv")
    folder = home / "tenants/acme/temp/trash"
    os.rename(folder / begun, folder / f"{begun}.deleting")
    left = folder / f"{'0' * 26}.deleting"
    left.mkdir()
    ok(d.dispatch("storage.gc", older_than="0s", only=(named,)))
    assert slots(home) == [f"{begun}.deleting"]


def test_an_entry_that_was_restored_as_gc_began_is_not_counted(d, home, work, monkeypatch):  # noqa: F811
    tid = trash(d, path="raw/a.csv")
    real = module.temp_folders.folder

    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as other:
        other.register(STORAGE)

        def restored_first(tenant, name):
            monkeypatch.setattr(module.temp_folders, "folder", real)
            ok(restore(other, tid))
            return real(tenant, name)

        monkeypatch.setattr(module.temp_folders, "folder", restored_first)
        done = ok(d.dispatch("storage.gc", older_than="0s"))
    assert done["emptied"] == [] and done["total_bytes"] == 0
    assert (work / "raw/a.csv").read_bytes() == b"12345"


def test_looking_leaves_no_run(home, create):
    from toft.testing import inline_session

    with inline_session("acme") as s:
        ok(s.dispatch("storage.create", scope="w"))
        tid = ok(s.dispatch("storage.trash", scope="w"))["trash_id"]
        assert ok(s.dispatch("storage.trash_list"))["trash"]
        ok(s.dispatch("storage.trash_place", trash_id=tid))
        ran = [r["operation"] for r in ok(s.dispatch("runs.list"))["runs"]]
    assert "storage.trash" in ran and not {"storage.trash_list", "storage.trash_place"} & set(ran)
