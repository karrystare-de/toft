"""A new project, made and run with the real uv and the package index: its lint,
`format --check` and test pass straight away, and a task in it can't import toft.

Run it on its own: uv run pytest -m "integration and uv" tests/integration"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.tenants import MODULE as TENANTS

pytestmark = [
    pytest.mark.integration,
    pytest.mark.uv,
    pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv on PATH"),
]


@pytest.fixture
def d():
    """A Dispatcher on tenant acme (made as the owner makes it) with storage, and the
    artifacts module storage registers each scope with."""
    with Dispatcher(None, {}, NullRunStore()) as tenants:
        tenants.register(TENANTS)
        assert tenants.dispatch("tenant.create", name="acme").ok
    with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        d.register(ARTIFACTS)
        yield d


def passes(result) -> dict:
    assert result.ok, result.errors
    return dict(result.report)


@pytest.mark.parametrize("kind", ["library", "script", "benchmark"])
def test_a_new_project_passes_its_own_checks_straight_away(d, kind, capsys):
    report = passes(
        d.dispatch("storage.create", scope="new", kind="project", project={"kind": kind})
    )
    assert report["first_commit"]
    passes(d.dispatch("storage.lint", scope="new"))
    assert "Creating virtual environment" in capsys.readouterr().err
    passes(d.dispatch("storage.format", scope="new", check_=True))
    shown = capsys.readouterr().err  # the sync before it changed nothing: uv's own words for that
    assert "packages in" not in shown and "file://" not in shown  # are held back
    passes(d.dispatch("storage.test", scope="new"))
    if kind == "benchmark":
        passes(d.dispatch("storage.run", scope="new", task="bench"))
    venv = Path(report["path"]) / ".venv"
    assert venv.is_dir() and not list(venv.rglob("toft*.dist-info"))


@pytest.mark.parametrize("python", ["3.12", "3.13"])
def test_the_venv_runs_the_python_the_project_asks_for(d, python):
    """UV_NO_CONFIG=1 makes uv skip `.python-version`: toft passes it on itself."""
    want = tuple(int(n) for n in python.split("."))
    check = f'python -c "import sys; assert sys.version_info[:2] == {want!r}, sys.version"'
    project = {"python": python, "tasks": {"version": check}}
    passes(d.dispatch("storage.create", scope="new", kind="project", project=project))
    passes(d.dispatch("storage.run", scope="new", task="version"))


def test_a_renamed_project_passes_its_own_checks(d, capsys):
    """uv's programs in a venv hold the venv's folder: the next task makes it again, once."""
    passes(d.dispatch("storage.create", scope="new", kind="project"))
    passes(d.dispatch("storage.test", scope="new"))
    passes(d.dispatch("storage.rename", scope="new", new="other"))
    capsys.readouterr()
    passes(d.dispatch("storage.test", scope="other"))
    assert "the venv of other was made for another folder" in capsys.readouterr().err
    passes(d.dispatch("storage.test", scope="other"))
    assert "another folder" not in capsys.readouterr().err


def test_a_task_in_the_project_cannot_import_toft(d):
    tasks = {"reach": 'python -c "import toft"', "near": 'python -c "import new"'}
    passes(d.dispatch("storage.create", scope="new", kind="project", project={"tasks": tasks}))
    passes(d.dispatch("storage.run", scope="new", task="near"))  # its own package: found
    result = d.dispatch("storage.run", scope="new", task="reach")
    assert result.errors[0].code == "TASK_FAILED"  # ModuleNotFoundError: no toft in its venv
