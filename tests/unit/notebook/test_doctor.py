"""`notebook.doctor`, which `toft doctor` runs: each of main's packages whose installed version
is not the lock's, or that the lock does not hold (a `!pip install` from a cell), is a
PACKAGE_DRIFT finding whose fix is the `uv sync` command that puts main back. A missing
`code` command is a note, never a finding."""

from __future__ import annotations

import pytest

from toft.cli import main
from toft.core import drift, jupyter
from toft.dispatch import Dispatcher, NullRunStore
from toft.notebook import MODULE as NOTEBOOK

from .conftest import ok

LOCKED = {"toft": "0.1.0", "pyarrow": "18.1.0", "jupyterlab": "4.7.0", "pytest": "8.3.4"}
LOCK = drift.Lock(
    versions={name: frozenset({version}) for name, version in LOCKED.items()},
    members=frozenset({"toft"}),
    extras={"main": frozenset(), "notebook": frozenset({"jupyterlab"})},
    dev=frozenset({"pytest"}),
)


@pytest.fixture
def main_has(monkeypatch, tmp_path) -> dict[str, str]:
    """Main's installed packages, as the lock holds them until a test changes them; `code`
    is installed."""
    packages = dict(LOCKED)
    checkout = tmp_path / "checkout"
    monkeypatch.setattr(drift, "checkout", lambda: checkout)
    monkeypatch.setattr(drift, "read_lock", lambda path: LOCK)
    monkeypatch.setattr(drift, "installed", lambda: dict(packages))
    monkeypatch.setattr(jupyter, "find_code", lambda: "/opt/vscode/bin/code")
    return packages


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
    fix = "In toft's checkout, run: uv sync --all-extras"  # both extras are installed
    assert pandas.hint == pyarrow.hint == fix
    assert report["drifted"] == [
        {"name": "pandas", "installed": "2.2.3", "locked": []},
        {"name": "pyarrow", "installed": "19.0.0", "locked": ["18.1.0"]},
    ]
    assert str(drift.checkout()) not in str(result.to_dict())  # no path outside TOFT_HOME


def test_without_the_code_command_it_notes_it_and_counts_nothing(main_has, monkeypatch):
    monkeypatch.setattr(jupyter, "find_code", lambda: None)
    result = doctor()
    (note,) = ok(result)["notes"]
    assert note["code"] == "VSCODE_NOT_INSTALLED" and "PATH" in note["hint"]
    assert result.warnings == ()


def test_main_installed_from_no_checkout_is_a_note(main_has, monkeypatch):
    monkeypatch.setattr(drift, "checkout", lambda: None)
    result = doctor()
    (note,) = ok(result)["notes"]
    assert note["code"] == "NOT_A_CHECKOUT" and result.warnings == ()


def test_toft_doctor_shows_the_note_without_counting_it(main_has, monkeypatch, capsys):
    monkeypatch.setattr(jupyter, "find_code", lambda: None)
    assert main(["doctor"]) == 0
    out = capsys.readouterr()
    assert "VSCODE_NOT_INSTALLED" in out.out + out.err


def test_toft_doctor_counts_drift(main_has, capsys):
    main_has["pandas"] = "2.2.3"
    assert main(["doctor"]) == 5
    out = capsys.readouterr()
    assert "PACKAGE_DRIFT" in out.out and "uv sync" in out.out
