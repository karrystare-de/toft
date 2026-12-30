"""storage.doctor: the temp scopes a discard left, and the lakes whose lake.toml is missing
or out of step with their scope, each a finding with its fix. It only reads."""

from __future__ import annotations

import itertools
import os
import shutil
import sys
import tomllib
import traceback
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.ids import new_id
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import scopes, temp_problems, temp_sweep
from toft.testing import ctrl_c_at, folder_link

from .conftest import err, ok
from .test_temp import (
    RUNTIMES,
    Clock,
    by,
    catalog_rows,
    dispatcher,
    insert_temp_row,
    make,
    make_project,
    projects_folder,
    refusing,
    sweep,
)


def doctor(d: Dispatcher):
    result = d.dispatch("storage.doctor")
    assert result.status is Status.SUCCESS and not result.errors
    return result


def test_storage_names_its_doctor_and_toft_doctor_can_run_it(d):
    (info,) = [o for o in d.operations() if o.name == "storage.doctor"]
    assert (info.safety_tier, info.runs_in, info.hidden, info.child_only) == (
        "S0",
        "main",
        False,
        False,
    )


def test_a_clean_tenant_has_no_findings(d, files):
    clean = doctor(d)
    assert clean.report == {
        "temp_kept": [],
        "temp_linked": [],
        "temp_leftovers": [],
        "temp_backlog": None,
        "temp_locks": [],
        "lake_toml_drift": [],
        "lake_toml_linked": [],
        "project_gaps": [],
        "project_buttons": [],
        "env_in_git": [],
        "env_open": [],
        "env_in_build": [],
        "folders_missing": [],
    }
    assert not clean.warnings
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ok(d.dispatch("storage.create", scope="work"))
    assert not doctor(d).warnings


def test_a_lock_file_no_session_can_use_is_a_finding(d, home):
    ok(d.dispatch("storage.create", scope="work"))
    temp = home / "tenants" / "acme" / "temp"
    (temp / "sessions").mkdir(parents=True, exist_ok=True)
    (temp / "leftovers.lock").mkdir()
    lock = temp / "sessions" / "01GONE.lock"
    lock.touch()
    lock.chmod(0o400)
    found = doctor(d)
    assert found.report["temp_locks"] == [str(temp / "leftovers.lock"), str(lock)]
    assert [w.code for w in found.warnings] == ["TEMP_LOCK_FAILED"] * 2
    names = ("leftovers.lock", "sessions/01GONE.lock")
    for warning, name in zip(found.warnings, names, strict=True):
        assert f"temp/{name}" in warning.message and f"Remove temp/{name}" in str(warning.hint)
    lock.chmod(0o600)


def test_a_lock_its_session_removes_as_the_doctor_looks_is_no_finding(d, home, monkeypatch):
    ok(d.dispatch("storage.create", scope="work"))
    lock = home / "tenants" / "acme" / "temp" / "sessions" / "01CLOSES.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    real = {name: getattr(os, name) for name in ("access", "stat", "lstat")}

    def closes_after(name: str):
        def look(path, *args, **kwargs):
            seen = real[name](path, *args, **kwargs)
            if os.path.basename(os.fspath(path)) == lock.name:
                lock.unlink(missing_ok=True)
            return seen

        return look

    for first in real:  # whichever look the session closes after
        lock.touch()
        with monkeypatch.context() as m:
            m.setattr(os, first, closes_after(first))
            assert not doctor(d).warnings, first
        lock.unlink(missing_ok=True)


def test_a_tenant_with_no_catalog_yet_is_clean_and_gets_none(home):
    catalog = home / "tenants" / "acme" / "catalogs" / "storage.sqlite"
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        assert not doctor(d).warnings
    assert not catalog.exists()


def test_each_kept_temp_scope_is_a_finding_with_its_problem_and_fix(d, home, monkeypatch):
    d.register(RUNTIMES)
    busy, denied, fine = make(d), make(d), make(d)
    for made in (busy, denied):
        (Path(made["path"]) / "value.arrow").write_bytes(b"ARROW1")
    with monkeypatch.context() as m:
        m.setattr(ScopedPath, "unlink", refusing(32))
        by(d, "runtimes", "storage.temp_discard", scope=busy["scope"])
        m.setattr(ScopedPath, "unlink", refusing(5))
        by(d, "runtimes", "storage.temp_discard", scope=denied["scope"])
    ok(by(d, "runtimes", "storage.temp_discard", scope=fine["scope"]))
    found = doctor(d)
    rows = {r["scope"]: r for r in found.report["temp_kept"]}
    assert sorted(rows) == sorted([busy["scope"], denied["scope"]])
    kept = rows[busy["scope"]]
    assert (kept["path"], kept["made_for"], kept["session_id"], kept["problem"]) == (
        busy["path"],
        "runtimes",
        d.session_id,
        "TEMP_BUSY",
    )
    assert kept["failed_at"] and temp_problems.BUSY_FIX in kept["fix"]
    assert rows[denied["scope"]]["problem"] == "TEMP_ACCESS_DENIED"
    assert "permissions" in rows[denied["scope"]]["fix"]
    by_code = {w.code: w for w in found.warnings}
    assert sorted(by_code) == ["TEMP_ACCESS_DENIED", "TEMP_BUSY"]
    assert busy["scope"] in by_code["TEMP_BUSY"].message
    assert by_code["TEMP_BUSY"].hint == kept["fix"]
    # it only reads: both are still there, rows and folders, for the next sweep
    assert Path(busy["path"]).is_dir() and Path(denied["path"]).is_dir()
    assert len(catalog_rows(home)) == 2


def test_the_list_and_show_say_which_temp_scope_stayed_and_how_it_goes(d, monkeypatch):
    d.register(RUNTIMES)
    busy, fine = make(d), make(d)
    (Path(busy["path"]) / "value.arrow").write_bytes(b"ARROW1")
    with monkeypatch.context() as m:
        m.setattr(ScopedPath, "unlink", refusing(32))
        by(d, "runtimes", "storage.temp_discard", scope=busy["scope"])
    listed = ok(d.dispatch("storage.list", kind="temp"))["scopes"]
    assert {r["name"]: r["discard_problem"] for r in listed} == {
        busy["scope"]: "TEMP_BUSY", fine["scope"]: None,
    }  # fmt: skip
    (kept,) = doctor(d).report["temp_kept"]
    assert ok(d.dispatch("storage.show", scope=busy["scope"]))["fix"] == kept["fix"]
    assert "fix" not in ok(d.dispatch("storage.show", scope=fine["scope"]))
    assert "discard_problem" not in ok(d.dispatch("storage.list", kind="folder"))


def test_a_row_naming_no_folder_has_a_fix_with_its_id_and_no_path(d, home):
    d.register(RUNTIMES)
    make(d)
    ident = insert_temp_row(home, "../outside", None)
    d.session_call("storage.temp_sweep", session=d.session_id)  # marks it TEMP_BAD_NAME
    (row,) = [r for r in doctor(d).report["temp_kept"] if r["scope"] == "../outside"]
    assert (row["problem"], row["path"]) == ("TEMP_BAD_NAME", None)
    assert ident in row["fix"] and "storage.sqlite" in row["fix"]


def test_a_lake_whose_lake_toml_is_missing_or_out_of_step_is_drift(d, files):
    for name in ("gone", "edited", "broken", "fine", "moved"):
        ok(d.dispatch("storage.create", scope=name, kind="lake"))
    (files / "gone" / "lake.toml").unlink()
    (files / "edited" / "lake.toml").write_text('alias = "other"\n', encoding="utf-8")
    (files / "broken" / "lake.toml").write_bytes(b"\xff\xfe not toml")
    os.rename(files / "moved", files / "elsewhere")  # its folder is gone: none to write it into
    found = doctor(d)
    assert found.report["lake_toml_drift"] == [
        {"scope": name, "alias": name} for name in ("broken", "edited", "gone")
    ]
    drift = [w for w in found.warnings if w.code == "LAKE_TOML_DRIFT"]
    assert [w.hint for w in drift] == [
        f"Rewrite it: toft storage mark {name} --alias {name}"
        for name in ("broken", "edited", "gone")
    ]
    assert not (files / "gone" / "lake.toml").exists()  # it only reads
    for name in ("broken", "edited", "gone"):  # the fix it gives fixes it
        ok(d.dispatch("storage.mark", scope=name, alias=name))
    os.rename(files / "elsewhere", files / "moved")
    assert not doctor(d).warnings


def test_a_mark_that_is_stopped_leaves_lake_toml_as_the_lakes_scope(d, files, monkeypatch):
    """Ctrl-C comes once the file says the new alias, and before the row that says it is there to
    stay."""
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    before, real = (files / "erp/lake.toml").read_bytes(), scopes.write_lake_toml
    calls = []

    def pressed(tenant, row) -> None:
        real(tenant, row)
        calls.append(row.alias)
        if len(calls) == 1:
            raise KeyboardInterrupt

    monkeypatch.setattr(scopes, "write_lake_toml", pressed)
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.mark", scope="erp", alias="sales")
    assert calls[0] == "sales" and (files / "erp/lake.toml").read_bytes() == before
    assert ok(d.dispatch("storage.show", scope="erp"))["alias"] == "erp"
    assert not doctor(d).warnings


def test_a_press_at_any_step_of_a_mark_leaves_lake_toml_as_the_row_says(d, files):
    """Before the row is there to stay the file says the old alias again, and after that the new
    one: one that comes once the change is made undoes no part of it. The steps before the file
    is written are left out: they are many, and there is nothing to put back."""
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    toml, had, old_ones, new_ones = files / "erp/lake.toml", "erp", 0, 0
    for step in itertools.count():
        steps, alias = itertools.count(), f"a{step}"
        before = os.stat(toml).st_ino

        def at(steps=steps, step=step, before=before) -> bool:
            if os.stat(toml).st_ino == before:
                return False
            stack = (frame.f_code for frame, _ in traceback.walk_stack(sys._getframe(1)))
            return scopes.mark.__code__ in stack and next(steps) == step

        with ctrl_c_at(at) as got:
            d.dispatch("storage.mark", scope="erp", alias=alias)
        now = ok(d.dispatch("storage.show", scope="erp"))["alias"]
        assert now in (had, alias), got.pressed
        said = tomllib.loads(toml.read_text("utf-8"))["alias"]
        assert said == now, got.pressed
        if not got.pressed:
            break
        old_ones, new_ones, had = old_ones + (now == had), new_ones + (now == alias), now
    assert now == alias and old_ones > 5 and new_ones > 5


def test_a_lake_toml_marked_read_only_says_what_the_row_says_all_the_same(d, files):
    """It is toft's own file: a lake that was copied from somewhere may have it so. Windows said
    that another program had it open, and none had."""
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    toml = files / "erp/lake.toml"
    toml.chmod(0o400)
    ok(d.dispatch("storage.mark", scope="erp", alias="sales"))
    assert tomllib.loads(toml.read_text("utf-8"))["alias"] == "sales"
    toml.chmod(0o400)
    trashed = ok(d.dispatch("storage.trash", scope="erp"))["trash_id"]
    ok(d.dispatch("storage.restore", trash_id=trashed, as_="hr"))
    assert not doctor(d).warnings and os.listdir(files / "hr") == ["lake.toml"]


def test_a_lake_toml_that_says_another_classification_or_purpose_is_drift(d, files):
    ok(d.dispatch("storage.create", scope="erp", kind="lake", classification="internal"))
    text = (files / "erp" / "lake.toml").read_text(encoding="utf-8")
    (files / "erp" / "lake.toml").write_text(
        text.replace("internal", "public") + 'purpose = "x"\n', encoding="utf-8"
    )
    assert [w.code for w in doctor(d).warnings] == ["LAKE_TOML_DRIFT"]


def test_a_lake_toml_that_is_a_link_out_of_the_lake_is_its_own_finding_never_read(
    d, files, tmp_path
):
    """`toft storage mark` would not fix it (it never writes through a link): the fix is to
    remove the link, named inside TOFT_HOME, then rewrite the file."""
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    outside = tmp_path / "lake.toml"
    outside.write_text('alias = "erp"\n', encoding="utf-8")  # it would match, if followed
    (files / "erp" / "lake.toml").unlink()
    try:
        (files / "erp" / "lake.toml").symlink_to(outside)
    except OSError:
        pytest.skip("this system makes no file symlinks")
    found = doctor(d)
    (finding,) = found.warnings
    assert finding.code == "LAKE_TOML_LINKED" and found.report["lake_toml_drift"] == []
    assert found.report["lake_toml_linked"] == [{"scope": "erp", "alias": "erp"}]
    assert str(files / "erp" / "lake.toml") in finding.hint and str(tmp_path) not in (
        finding.hint.replace(str(files), "")
    )
    assert "Remove the link" in finding.hint and "toft storage mark erp" in finding.hint
    (files / "erp" / "lake.toml").unlink()  # the fix it gives fixes it
    ok(d.dispatch("storage.mark", scope="erp", alias="erp"))
    assert not doctor(d).warnings and outside.read_text(encoding="utf-8") == 'alias = "erp"\n'


@pytest.mark.parametrize("where", ["temp", "temp/scopes"])
def test_a_temp_folder_that_leads_elsewhere_is_a_finding_that_names_the_link(
    home, link, link_kind, tmp_path, where
):
    """A link at temp/ or temp/scopes/ that leads elsewhere: nothing is deleted through it,
    and the doctor says to remove the link itself, naming it inside TOFT_HOME, never to
    delete a folder that resolves outside."""
    with dispatcher(home) as gone:
        made = make(gone)
        (Path(made["path"]) / "value.arrow").write_bytes(b"ARROW1")
    temp = home / "tenants" / "acme" / "temp"
    moved = temp.joinpath(*where.split("/")[1:])
    outside = tmp_path / "outside"
    shutil.copytree(moved, outside)  # what was there, now outside, behind the link
    shutil.rmtree(moved)
    link(moved, outside, link_kind)
    kept = outside.joinpath(*where.split("/")[2:], *(["scopes"] if where == "temp" else []))
    with dispatcher(home) as d:
        sweep(d)  # nothing is deleted through the link
        found = doctor(d)
    assert (kept / made["scope"] / "value.arrow").is_file()
    assert found.report["temp_linked"] == [str(moved)]
    codes = [w.code for w in found.warnings]
    assert codes == (["TEMP_LINKED"] if where == "temp" else ["PATH_OUTSIDE_SCOPE", "TEMP_LINKED"])
    for w in found.warnings:
        assert f"Remove the link (or junction) at {moved}" in w.hint, w.hint
        assert "by hand" not in w.hint and str(outside) not in w.hint


def test_what_no_row_owns_and_the_sweep_left_is_a_finding(d, home, monkeypatch):
    d.register(RUNTIMES)
    scopes = home / "tenants" / "acme" / "temp" / "scopes"
    make(d)  # its own: not a leftover
    junk = scopes / "junk"
    junk.mkdir()
    (junk / "held.arrow").write_bytes(b"ARROW1")
    with monkeypatch.context() as m:
        m.setattr(ScopedPath, "unlink", refusing(32))  # a file in it is still open
        swept = sweep(d)
    assert [w.code for w in swept.warnings] == ["TEMP_NOT_REMOVED"] and junk.is_dir()
    found = doctor(d)
    assert found.report["temp_leftovers"] == [str(junk)]
    (finding,) = found.warnings
    assert finding.code == "TEMP_LEFTOVER" and "temp/scopes/junk" in finding.message
    assert str(junk) in finding.hint
    assert junk.is_dir()  # it only reads
    sweep(d)  # free now: the next sweep removes it
    assert not doctor(d).warnings and not junk.exists()


def test_the_doctor_runs_in_an_archived_tenant(home):
    with Dispatcher(TenantContext.at(home, "acme", archived=True), {}, NullRunStore()) as d:
        d.register(STORAGE)
        assert not doctor(d).warnings
        err(d.dispatch("storage.create", scope="work"), "TENANT_ARCHIVED")


def test_a_sweep_that_ran_out_of_time_is_a_finding_until_one_finishes(d, home, monkeypatch):
    with dispatcher(home) as gone:  # a session that ended, leaving a big temp scope
        folder = Path(make(gone)["path"])
        for i in range(30):
            (folder / f"part-{i}.arrow").write_bytes(b"ARROW1")
    monkeypatch.setattr(temp_sweep, "clock", Clock(0.1))
    assert ok(sweep(d))["backlog"] is True  # the sweep when a session opens: about a second
    found = doctor(d)
    (finding,) = found.warnings
    assert finding.code == "TEMP_BACKLOG" and found.report["temp_backlog"]
    assert "when it closes" in finding.hint and folder.is_dir()
    assert ok(sweep(d, closing=True))["backlog"] is False  # no limit when it closes
    found = doctor(d)
    assert not found.warnings and found.report["temp_backlog"] is None


def test_a_project_s_temp_folder_the_sweep_left_is_a_finding(d, home, monkeypatch):
    live = make_project(d, home, monkeypatch)
    gone = projects_folder(home) / new_id()  # its project is gone
    gone.mkdir()
    (gone / "held.bin").write_bytes(b"x")
    with monkeypatch.context() as m:
        m.setattr(ScopedPath, "unlink", refusing(32))  # a file in it is still open
        swept = sweep(d)
    assert [w.code for w in swept.warnings] == ["TEMP_NOT_REMOVED"] and gone.is_dir()
    found = doctor(d)
    assert found.report["temp_leftovers"] == [str(gone)]
    (finding,) = found.warnings
    assert finding.code == "TEMP_LEFTOVER" and f"temp/projects/{gone.name}" in finding.message
    assert "no project" in finding.message and str(gone) in finding.hint
    sweep(d)  # free now: the next sweep removes it
    assert not doctor(d).warnings and not gone.exists() and live.is_dir()


def test_a_link_at_temp_envs_is_a_finding(d, home, link, link_kind, tmp_path):
    """temp/envs is uv's temp folder for runtimes, and env_test's logs: a link there is
    named, as one at temp/scopes is."""
    outside = tmp_path / "outside"
    outside.mkdir()
    at = home / "tenants" / "acme" / "temp" / "envs"
    at.parent.mkdir(exist_ok=True)
    link(at, outside, link_kind)
    ok(d.dispatch("storage.create", scope="work"))  # a catalog: the doctor reads it
    found = doctor(d)
    assert found.report["temp_linked"] == [str(at)]
    (finding,) = found.warnings
    assert finding.code == "TEMP_LINKED" and "temp/envs" in finding.message.replace("\\", "/")
    assert "runtimes" in finding.message
    assert f"Remove the link (or junction) at {at}" in finding.hint


def test_a_link_at_temp_projects_is_a_finding_and_nothing_goes_through_it(
    d, home, link, link_kind, tmp_path
):
    outside = tmp_path / "outside" / new_id()  # no project's: the sweep would remove it
    outside.mkdir(parents=True)
    (outside / "keep.txt").write_text("x", encoding="utf-8")
    at = projects_folder(home)
    at.parent.mkdir(exist_ok=True)
    link(at, outside.parent, link_kind)
    ok(d.dispatch("storage.create", scope="work"))  # a catalog: the doctor reads it
    swept = sweep(d)
    assert [w.code for w in swept.warnings] == ["TEMP_NOT_REMOVED"]
    assert (outside / "keep.txt").is_file()
    found = doctor(d)
    assert found.report["temp_linked"] == [str(at)] and found.report["temp_leftovers"] == []
    (finding,) = found.warnings
    assert (
        finding.code == "TEMP_LINKED" and f"Remove the link (or junction) at {at}" in finding.hint
    )
    assert str(outside) not in finding.hint and str(outside) not in swept.warnings[0].hint


# -- a scope whose folder is gone --------------------------------------------------------------


def codes(res) -> list[str]:
    return [w.code for w in res.warnings]


def test_a_scope_whose_folder_was_moved_by_hand_is_named(d, files, tmp_path):
    for name in ("work/q3", "fine"):
        ok(d.dispatch("storage.create", scope=name))
    os.rename(files / "work/q3", tmp_path / "q3")
    res = doctor(d)
    assert res.report["folders_missing"] == [{"scope": "work/q3", "kind": "folder", "at": None}]
    (finding,) = res.warnings
    assert finding.code == "SCOPE_FOLDER_MISSING" and "'work/q3'" in finding.message
    assert "toft storage show work/q3" in finding.hint
    assert "toft storage trash work/q3" in finding.hint
    assert not (files / "work/q3").exists()  # it only looks
    os.rename(tmp_path / "q3", files / "work/q3")
    assert doctor(d).report["folders_missing"] == [] and not doctor(d).warnings


def test_a_project_whose_folder_is_gone_lacks_no_part_of_the_template(d, files, tmp_path):
    ok(d.dispatch("storage.create", scope="p", kind="project"))
    os.rename(files / "p", tmp_path / "p")
    res = doctor(d)
    assert codes(res) == ["SCOPE_FOLDER_MISSING"] and res.report["project_gaps"] == []


def test_a_module_s_own_scope_comes_back_with_its_next_write(d, files):
    ok(d.dispatch("notes.write", scope="notes", relative="a.txt"))
    os.rename(files / "notes", files / "away")
    (finding,) = doctor(d).warnings
    assert finding.code == "SCOPE_FOLDER_MISSING"
    assert "storage trash" not in finding.hint  # it is the module's, which nobody else trashes
    assert "the notes module makes an empty one" in finding.hint


def test_a_lake_s_folder_that_lies_elsewhere_is_found(d, files):
    for name in ("sales", "work/hr"):
        ok(d.dispatch("storage.create", scope=name, kind="lake"))
    ok(d.dispatch("storage.create", scope="work/a3"))
    (files / "work/a3/sales").mkdir()  # a scope's own folder is nobody else's to look in
    (files / "work/a3/sales/lake.toml").write_text('alias = "sales"\n', encoding="utf-8")
    (files / "work/other").mkdir()
    os.rename(files / "sales", files / "work/other/lake 2")
    res = doctor(d)
    assert res.report["folders_missing"] == [
        {"scope": "sales", "kind": "lake", "at": "work/other/lake 2"}
    ]
    (finding,) = res.warnings
    assert finding.code == "LAKE_FOLDER_MOVED"
    assert "lake sales" in finding.message and "'work/other/lake 2'" in finding.message
    assert str(files / "work/other/lake 2") in finding.hint and str(files / "sales") in finding.hint
    os.rename(files / "work/other/lake 2", files / "sales")  # as its hint says
    assert not doctor(d).warnings


def test_a_lake_that_lies_nowhere_is_told_by_the_dataset_doctor_alone(d, files, tmp_path):
    """So `toft doctor`, which runs both, says it once."""
    ok(d.dispatch("storage.create", scope="sales", kind="lake"))
    os.rename(files / "sales", tmp_path / "away")
    res = doctor(d)
    assert res.report["folders_missing"] == [{"scope": "sales", "kind": "lake", "at": None}]
    assert codes(res) == []


def test_nothing_is_looked_for_through_a_link(d, files, tmp_path, link_kind):
    ok(d.dispatch("storage.create", scope="sales", kind="lake"))
    os.rename(files / "sales", tmp_path / "away")
    folder_link(files / "linked", tmp_path / "away", link_kind)
    (tmp_path / "outside").mkdir()
    folder_link(files / "group", tmp_path, link_kind)
    (row,) = doctor(d).report["folders_missing"]
    assert row["at"] is None


def test_a_lake_toml_that_can_t_be_read_hides_no_other(d, files):
    """Nor does one that lies in `files/` itself, which is no lake's folder."""
    ok(d.dispatch("storage.create", scope="sales", kind="lake"))
    shutil.copy(files / "sales/lake.toml", files)
    os.rename(files / "sales", files / "zz")
    for name, data in {"a": b"\xff\xfe", "b": b"alias = [", "c": b"alias = 3"}.items():
        (files / name).mkdir()
        (files / name / "lake.toml").write_bytes(data)
    (row,) = doctor(d).report["folders_missing"]
    assert row["at"] == "zz"


def test_a_folder_with_very_many_in_it_is_not_looked_through_for_ever(d, files, monkeypatch):
    from toft.storage import doctor as module

    monkeypatch.setattr(module, "MOST_FOLDERS", 5)
    ok(d.dispatch("storage.create", scope="sales", kind="lake"))
    os.rename(files / "sales", files / "zz")
    for n in range(8):
        (files / f"a{n}").mkdir()
    (row,) = doctor(d).report["folders_missing"]
    assert row["at"] is None
