"""Main's packages against the repository's lock (`toft.notebook.drift`): which differ from
it, are not in it, or are missing from main, and the `uv sync` command that puts main back
as it was installed."""

from __future__ import annotations

import tomllib

import pytest

from toft.core import checkout
from toft.notebook import drift

LOCK = """\
version = 1
requires-python = "==3.12.*"

[manifest]
members = ["toft", "toft-echo"]

[[package]]
name = "toft"
version = "0.1.0"
source = { editable = "." }
dependencies = [{ name = "pyarrow" }, { name = "tzdata", marker = "sys_platform == 'win32'" }]

[package.optional-dependencies]
notebook = [{ name = "jupyterlab" }, { name = "ipykernel" }]
oracle = [{ name = "oracledb" }]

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
dependencies = [{ name = "numpy" }]

[[package]]
name = "tzdata"
version = "2024.2"

[[package]]
name = "jupyterlab"
version = "4.7.0"
dependencies = [{ name = "Typing_Extensions" }]

[[package]]
name = "ipykernel"
version = "7.4.0"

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
    "ipykernel": "7.4.0",
    "oracledb": "3.1.0",
    "typing-extensions": "4.12.2",
    "numpy": "2.2.1",
    "pytest": "8.3.4",
    "ruff": "0.8.4",
}


@pytest.fixture
def lock() -> drift.Lock:
    return drift.Lock.read(tomllib.loads(LOCK))


def test_a_clean_install_drifts_nowhere(lock):
    assert drift.drifted(EVERYTHING, lock) == []


def test_a_version_the_lock_does_not_hold_drifts(lock):
    changed = {**EVERYTHING, "pyarrow": "19.0.0", "numpy": "1.26.4"}
    assert drift.drifted(changed, lock) == [drift.Drift("pyarrow", "19.0.0", ("18.1.0",))]


def test_a_package_the_lock_does_not_hold_drifts(lock):
    pip = {**EVERYTHING, "pandas": "2.2.3"}
    assert drift.drifted(pip, lock) == [drift.Drift("pandas", "2.2.3", ())]


def test_names_are_compared_canonically():
    assert drift.named({"Typing_Extensions": "4.12.2"}) == {"typing-extensions": "4.12.2"}


@pytest.mark.parametrize(
    ("gone", "locked"),
    [
        ("pyarrow", ("18.1.0",)),  # toft needs it
        ("typing-extensions", ("4.12.2",)),  # jupyterlab needs it, as the notebook extra is in
        ("ruff", ("0.8.4",)),  # the dev group is in
    ],
)
def test_a_package_main_needs_that_is_missing_drifts(lock, gone, locked):
    uninstalled = {k: v for k, v in EVERYTHING.items() if k != gone}
    assert drift.drifted(uninstalled, lock) == [drift.Drift(gone, None, locked)]
    assert "not installed" in drift.drifted(uninstalled, lock)[0].text()


def test_what_one_platform_needs_is_not_counted_and_a_forked_package_is(lock):
    """tzdata is needed on one platform only (a marker): never missing. numpy is locked in
    two versions (a fork), and pyarrow needs it everywhere: missing, with both versions."""
    assert "tzdata" not in EVERYTHING and drift.drifted(EVERYTHING, lock) == []
    no_numpy = {k: v for k, v in EVERYTHING.items() if k != "numpy"}
    assert drift.drifted(no_numpy, lock) == [drift.Drift("numpy", None, ("1.26.4", "2.2.1"))]


# never --all-extras: the toolkit plugin has an extra for each kit, and main needs none of them
EVERY = "--extra main --extra notebook --extra oracle"


@pytest.mark.parametrize(
    ("missing", "command"),
    [
        ((), f"uv sync --all-packages {EVERY}"),
        (("toft-echo",), f"uv sync {EVERY}"),
        (("oracledb",), "uv sync --all-packages --extra main --extra notebook"),
        (("jupyterlab",), f"uv sync --all-packages {EVERY}"),  # ipykernel is still there
        (("oracledb", "jupyterlab", "ipykernel", "toft-echo"), "uv sync --extra main"),
        (("pytest", "ruff"), f"uv sync --all-packages {EVERY} --no-dev"),
    ],
)
def test_the_sync_command_puts_back_what_was_installed(lock, missing, command):
    installed = {k: v for k, v in EVERYTHING.items() if k not in missing}
    assert drift.sync_command(installed, lock) == command


def test_the_extra_that_names_the_others_stands_for_them_all():
    """`all` holds main's extras and every plugin's features, which main installs none of: it
    was installed when a package only it brings is there, never because main is."""
    text = LOCK.replace(
        'oracle = [{ name = "oracledb" }]',
        'main = [{ name = "toft-echo" }]\nall = [{ name = "jupyterlab" }, { name = "ipykernel" }, '
        '{ name = "toft-echo", extra = ["db"] }]',
    ).replace('"notebook", "oracle"]', '"notebook", "all"]')
    text = text.replace(
        'source = { editable = "plugins/echo" }\n',
        'source = { editable = "plugins/echo" }\n\n[package.optional-dependencies]\n'
        'db = [{ name = "oracledb" }]\n',
    )
    lock = drift.Lock.read(tomllib.loads(text))

    assert drift.sync_command(EVERYTHING, lock) == "uv sync --all-packages --extra all"
    light = {k: v for k, v in EVERYTHING.items() if k != "oracledb"}
    assert drift.sync_command(light, lock) == (
        "uv sync --all-packages --extra main --extra notebook"
    )
    assert drift.drifted(light, lock) == []  # no package of a feature main never had is missing


def test_the_checkout_and_its_lock_are_found_from_the_source(tmp_path):
    root = checkout.checkout()
    assert root is not None and (root / "uv.lock").is_file()
    assert checkout.checkout(tmp_path / "src/toft/core/checkout.py") is None
    lock = drift.Lock.read(checkout.lock(root) or {})
    assert "toft" in lock.versions and {"main", "notebook"} <= set(lock.extras)
