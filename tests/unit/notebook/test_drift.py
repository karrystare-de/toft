"""Main's packages against the repository's lock (`toft.core.drift`): which differ from it or
are not in it, and the `uv sync` command that puts main back as it was installed."""

from __future__ import annotations

from pathlib import Path

import pytest

from toft.core import drift

LOCK = """\
version = 1
requires-python = "==3.12.*"

[manifest]
members = ["toft", "toft-echo"]

[[package]]
name = "toft"
version = "0.1.0"
source = { editable = "." }
dependencies = [{ name = "pyarrow" }]

[package.optional-dependencies]
notebook = [{ name = "jupyterlab" }]
oracle = [{ name = "oracledb" }, { name = "colorama", marker = "sys_platform == 'win32'" }]

[package.dev-dependencies]
dev = [{ name = "pytest" }, { name = "ruff" }]

[package.metadata]
provides-extras = ["main", "notebook", "oracle"]

[[package]]
name = "toft-echo"
version = "0.1.0"
source = { editable = "plugins/echo" }

[[package]]
name = "pyarrow"
version = "18.1.0"

[[package]]
name = "jupyterlab"
version = "4.7.0"

[[package]]
name = "oracledb"
version = "3.1.0"

[[package]]
name = "Typing_Extensions"
version = "4.12.2"

[[package]]
name = "numpy"
version = "1.26.4"

[[package]]
name = "numpy"
version = "2.2.1"

[[package]]
name = "pytest"
version = "8.3.4"

[[package]]
name = "ruff"
version = "0.8.4"
"""

EVERYTHING = {
    "toft": "0.1.0",
    "toft-echo": "0.1.0",
    "pyarrow": "18.1.0",
    "jupyterlab": "4.7.0",
    "oracledb": "3.1.0",
    "typing-extensions": "4.12.2",
    "numpy": "2.2.1",
    "pytest": "8.3.4",
    "ruff": "0.8.4",
}


@pytest.fixture
def lock(tmp_path) -> drift.Lock:
    file = tmp_path / "uv.lock"
    file.write_text(LOCK, encoding="utf-8")
    return drift.read_lock(file)


def test_a_clean_install_drifts_nowhere(lock):
    assert drift.drifted(EVERYTHING, lock) == []


def test_a_version_the_lock_does_not_hold_drifts(lock):
    pandas = {**EVERYTHING, "pyarrow": "19.0.0", "numpy": "1.26.4"}
    assert drift.drifted(pandas, lock) == [drift.Drift("pyarrow", "19.0.0", ("18.1.0",))]


def test_a_package_the_lock_does_not_hold_drifts_and_names_compare_canonically(lock):
    pip = {**EVERYTHING, "pandas": "2.2.3", "typing-extensions": "4.12.2"}
    assert drift.drifted(pip, lock) == [drift.Drift("pandas", "2.2.3", ())]


@pytest.mark.parametrize(
    ("missing", "command"),
    [
        ((), "uv sync --all-packages --all-extras"),
        (("toft-echo",), "uv sync --all-extras"),
        (("oracledb",), "uv sync --all-packages --extra main --extra notebook"),
        (("oracledb", "jupyterlab", "toft-echo"), "uv sync --extra main"),
        (("pytest",), "uv sync --all-packages --all-extras --no-dev"),
    ],
)
def test_the_sync_command_puts_back_what_was_installed(lock, missing, command):
    installed = {k: v for k, v in EVERYTHING.items() if k not in missing}
    assert drift.sync_command(installed, lock) == command


def test_installed_reads_main_with_canonical_names():
    found = drift.installed()
    assert found["toft"] and found["pyarrow"]
    assert all(name == drift.canonical(name) for name in found)


def test_the_checkout_is_found_from_the_source(tmp_path):
    root = drift.checkout()
    assert root is not None and (root / "uv.lock").is_file()
    assert drift.checkout(tmp_path / "src/toft/core/drift.py") is None  # no checkout there


def test_this_checkouts_lock_is_read():
    root = drift.checkout()
    assert root is not None
    lock = drift.read_lock(root / "uv.lock")
    assert "toft" in lock.versions and {"main", "notebook"} <= set(lock.extras)
    assert Path(root / "pyproject.toml").is_file()
