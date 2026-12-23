"""`notebook.doctor`, which `toft doctor` runs: each of main's packages out of step with the
lock (a version it does not hold, a package it does not hold, one it needs that is missing)
is a PACKAGE_DRIFT finding whose fix is the `uv sync` command that puts main back; a
JupyterLab running for an archived tenant is a finding too. A missing `code` command is a
note, never a finding. The machine is the fake every unit test has."""

from __future__ import annotations

import pytest

from toft.cli import main
from toft.dispatch import Dispatcher, NullRunStore
from toft.notebook import MODULE as NOTEBOOK

from .conftest import ok

LOCK = {
    "manifest": {"members": ["toft"]},
    "package": [
        {
            "name": "toft",
            "version": "0.1.0",
            "dependencies": [{"name": "pyarrow"}],
            "optional-dependencies": {"notebook": [{"name": "jupyterlab"}]},
            "metadata": {"provides-extras": ["main", "notebook"]},
        },
        {"name": "pyarrow", "version": "18.1.0"},
        {"name": "jupyterlab", "version": "4.7.0"},
    ],
}


@pytest.fixture
def main_has(notebook_machine) -> dict[str, str]:
    """Main's installed packages, as the lock holds them until a test changes them."""
    notebook_machine.lock_data = LOCK
    notebook_machine.installed = {"toft": "0.1.0", "pyarrow": "18.1.0", "jupyterlab": "4.7.0"}
    return notebook_machine.installed


def doctor():
    with Dispatcher(None, {}, NullRunStore()) as d:  # it needs no tenant
        d.register(NOTEBOOK)
        return d.dispatch("notebook.doctor")


def test_a_clean_install_reports_nothing(main_has):
    result = doctor()
    assert ok(result) == {"drifted": [], "notes": []} and result.warnings == ()


def test_each_drifted_package_is_a_finding_whose_fix_is_the_uv_sync_command(main_has):
    main_has |= {"pyarrow": "19.0.0", "pandas": "2.2.3"}
    result = doctor()
    report = ok(result)
    assert [w.code for w in result.warnings] == ["PACKAGE_DRIFT", "PACKAGE_DRIFT"]
    pandas, pyarrow = result.warnings
    assert "pandas 2.2.3" in pandas.message and "the lock does not hold it" in pandas.message
    assert "pyarrow 19.0.0" in pyarrow.message and "18.1.0" in pyarrow.message
    fix = "In toft's checkout, run: uv sync --extra main --extra notebook"  # both are installed
    assert pandas.hint == pyarrow.hint == fix
    assert report["drifted"] == [
        {"name": "pandas", "installed": "2.2.3", "locked": []},
        {"name": "pyarrow", "installed": "19.0.0", "locked": ["18.1.0"]},
    ]


def test_a_package_uninstalled_from_main_is_a_finding(main_has):
    del main_has["pyarrow"]
    (finding,) = doctor().warnings
    assert finding.code == "PACKAGE_DRIFT" and "pyarrow is not installed" in finding.message
    assert finding.hint == "In toft's checkout, run: uv sync --extra main --extra notebook"


def test_without_the_code_command_it_notes_it_and_counts_nothing(main_has, notebook_machine):
    notebook_machine.code.path = None
    result = doctor()
    (note,) = ok(result)["notes"]
    assert note["code"] == "VSCODE_NOT_INSTALLED" and "PATH" in note["hint"]
    assert result.warnings == ()


def test_main_installed_from_no_checkout_is_a_note(main_has, notebook_machine):
    notebook_machine.lock_data = None
    result = doctor()
    (note,) = ok(result)["notes"]
    assert note["code"] == "NOT_A_CHECKOUT" and result.warnings == ()


def test_a_server_running_for_an_archived_tenant_is_a_finding(main_has, lab, capsys):
    assert main(["tenant", "create", "acme"]) == 0
    assert main(["--tenant", "acme", "notebook", "start"]) == 0
    assert main(["tenant", "archive", "acme"]) == 0
    (finding,) = doctor().warnings
    assert finding.code == "NOTEBOOK_IN_ARCHIVED_TENANT" and "acme" in finding.message
    assert finding.hint == "Stop it: toft --tenant acme notebook stop"
    assert main(["--tenant", "acme", "notebook", "stop"]) == 0  # never refused
    assert lab.stopped == [77] and doctor().warnings == ()


def test_toft_doctor_shows_the_note_without_counting_it(main_has, notebook_machine, capsys):
    notebook_machine.code.path = None
    assert main(["doctor"]) == 0
    out = capsys.readouterr()
    assert "VSCODE_NOT_INSTALLED" in out.out + out.err


def test_toft_doctor_counts_drift(main_has, capsys):
    main_has["pandas"] = "2.2.3"
    assert main(["doctor"]) == 5
    out = capsys.readouterr()
    assert "PACKAGE_DRIFT" in out.out and "uv sync" in out.out
