"""storage.doctor: the temp scopes a discard left, and the lakes whose lake.toml is missing
or out of step with their scope, each a finding with its fix. It only reads."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import temp

from .conftest import err, ok
from .test_temp import RUNTIMES, by, catalog_rows, insert_temp_row, make, refusing


def doctor(d: Dispatcher):
    result = d.dispatch("storage.doctor")
    assert result.status is Status.SUCCESS and not result.errors
    return result


def test_storage_names_its_doctor_and_toft_doctor_can_run_it(d):
    assert STORAGE.doctor == "storage.doctor"
    (info,) = [o for o in d.operations() if o.name == "storage.doctor"]
    assert (info.safety_tier, info.runs_in, info.hidden, info.child_only) == (
        "S0",
        "main",
        False,
        False,
    )


def test_a_clean_tenant_has_no_findings(d, files):
    clean = doctor(d)
    assert clean.report == {"temp_kept": [], "lake_toml_drift": []} and not clean.warnings
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ok(d.dispatch("storage.create", scope="work"))
    assert not doctor(d).warnings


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
    assert kept["failed_at"] and temp.BUSY_FIX in kept["fix"]
    assert rows[denied["scope"]]["problem"] == "TEMP_ACCESS_DENIED"
    assert "permissions" in rows[denied["scope"]]["fix"]
    by_code = {w.code: w for w in found.warnings}
    assert sorted(by_code) == ["TEMP_ACCESS_DENIED", "TEMP_BUSY"]
    assert busy["scope"] in by_code["TEMP_BUSY"].message
    assert by_code["TEMP_BUSY"].hint == kept["fix"]
    # it only reads: both are still there, rows and folders, for the next sweep
    assert Path(busy["path"]).is_dir() and Path(denied["path"]).is_dir()
    assert len(catalog_rows(home)) == 2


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
    os.rename(files / "moved", files / "elsewhere")  # its folder is gone: nothing to fix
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
    assert not doctor(d).warnings


def test_a_lake_toml_that_says_another_classification_or_purpose_is_drift(d, files):
    ok(d.dispatch("storage.create", scope="erp", kind="lake", classification="internal"))
    text = (files / "erp" / "lake.toml").read_text(encoding="utf-8")
    (files / "erp" / "lake.toml").write_text(
        text.replace("internal", "public") + 'purpose = "x"\n', encoding="utf-8"
    )
    assert [w.code for w in doctor(d).warnings] == ["LAKE_TOML_DRIFT"]


def test_a_lake_toml_that_is_a_link_out_of_the_lake_is_drift_never_read(d, files, tmp_path):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    outside = tmp_path / "lake.toml"
    outside.write_text('alias = "erp"\n', encoding="utf-8")  # it would match, if followed
    (files / "erp" / "lake.toml").unlink()
    try:
        (files / "erp" / "lake.toml").symlink_to(outside)
    except OSError:
        pytest.skip("this system makes no file symlinks")
    assert [w.code for w in doctor(d).warnings] == ["LAKE_TOML_DRIFT"]


def test_the_doctor_runs_in_an_archived_tenant(home):
    with Dispatcher(TenantContext.at(home, "acme", archived=True), {}, NullRunStore()) as d:
        d.register(STORAGE)
        assert doctor(d).report == {"temp_kept": [], "lake_toml_drift": []}
        err(d.dispatch("storage.create", scope="work"), "TENANT_ARCHIVED")
