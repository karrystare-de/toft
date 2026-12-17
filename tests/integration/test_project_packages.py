"""A project's packages and Python with the real uv and the package index: `add`, `remove`,
`lock`, `upgrade`, `outdated` and `python_pin` change `pyproject.toml`, `uv.lock` and
`.python-version` as they say, `storage.uv` runs on the project alone, and an index's
password never shows.

Run it on its own: uv run pytest -m "integration and uv" tests/integration"""

from __future__ import annotations

import json
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import template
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


@pytest.fixture
def root(d) -> Path:
    """Project `p`, made and synced."""
    report = passes(d.dispatch("storage.create", scope="p", kind="project"))
    return Path(report["path"])


def passes(result) -> dict:
    assert result.ok, result.errors
    return dict(result.report)


def dependencies(root: Path) -> list[str]:
    meta = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))
    return meta["project"]["dependencies"]


def locked(root: Path) -> dict[str, str]:
    lock = tomllib.loads((root / "uv.lock").read_text("utf-8"))
    return {p["name"]: p.get("version", "") for p in lock["package"]}


def in_venv(root: Path, code: str) -> str:
    python = root / ".venv" / template.venv_python()
    done = subprocess.run(
        [str(python), "-c", code], capture_output=True, text=True, encoding="utf-8", check=True
    )
    return done.stdout.strip()


def test_add_then_remove_shows_in_pyproject_lock_and_venv(d, root):
    passes(d.dispatch("storage.add", scope="p", packages=("six<1.17",)))
    assert dependencies(root) == ["six<1.17"]
    assert locked(root)["six"].startswith("1.16")
    assert in_venv(root, "import six; print(six.__version__)").startswith("1.16")

    outdated = passes(d.dispatch("storage.outdated", scope="p"))["packages"]
    (six,) = [p for p in outdated if p["name"] == "six"]
    assert six["installed"].startswith("1.16") and six["newest"] > six["installed"]

    passes(d.dispatch("storage.remove", scope="p", packages=("six",)))
    assert dependencies(root) == [] and "six" not in locked(root)
    assert in_venv(root, "import importlib.util as u; print(u.find_spec('six'))") == "None"


def test_upgrade_moves_the_lock_to_the_newest_allowed_release(d, root):
    passes(d.dispatch("storage.add", scope="p", packages=("six<1.17",)))
    pyproject = root / "pyproject.toml"
    text = pyproject.read_text("utf-8").replace('"six<1.17"', '"six"')
    pyproject.write_text(text, encoding="utf-8", newline="\n")
    passes(d.dispatch("storage.lock", scope="p"))
    assert locked(root)["six"].startswith("1.16")  # a lock keeps what still fits
    passes(d.dispatch("storage.upgrade", scope="p", packages=("six",)))
    assert not locked(root)["six"].startswith("1.16")
    assert in_venv(root, "import six; print(six.__version__)") == locked(root)["six"]


def test_python_pin_changes_the_venv_s_python(d, root):
    report = passes(d.dispatch("storage.python_pin", scope="p", python="3.13"))
    assert report["python"] == "3.13"
    assert (root / ".python-version").read_text("utf-8").strip() == "3.13"
    assert in_venv(root, "import sys; print(sys.version_info[:2])") == "(3, 13)"


def test_a_pin_requires_python_refuses_changes_nothing(d, root):
    result = d.dispatch("storage.python_pin", scope="p", python="3.11")
    assert result.errors[0].code == "UV_FAILED"
    assert "exit code" in result.errors[0].message
    assert (root / ".python-version").read_text("utf-8").strip() == "3.12"


def test_uv_runs_on_the_project_and_refuses_beyond_it(d, root, capsys):
    passes(d.dispatch("storage.add", scope="p", packages=("six",)))
    capsys.readouterr()
    passes(d.dispatch("storage.uv", scope="p", args=("tree", "--depth", "1")))
    assert "six" in capsys.readouterr().err
    passes(d.dispatch("storage.uv", scope="p", args=("pip", "show", "six")))
    exported = passes(d.dispatch("storage.uv", scope="p", args=("export", "-o", "req.txt")))
    assert exported["exit_code"] == 0 and "six==" in (root / "req.txt").read_text("utf-8")
    for args in (("tool", "list"), ("lock", "--project", str(root.parent))):
        assert d.dispatch("storage.uv", scope="p", args=args).errors[0].code == (
            "UV_COMMAND_REFUSED"
        )


def test_an_index_s_password_never_shows(d, root, monkeypatch, capsys):
    """An index nothing answers on (a closed port on this machine): uv fails, quoting it."""
    monkeypatch.setenv("UV_INDEX_URL", "http://tok:Fake-Pa55word@127.0.0.1:9/T0ken/simple")
    capsys.readouterr()
    result = d.dispatch("storage.add", scope="p", packages=("six",))
    assert result.errors[0].code == "UV_FAILED"
    shown = capsys.readouterr().err + json.dumps(result.to_dict())
    assert "<redacted>" in shown or "<connection string>" in shown
    for secret in ("Fake-Pa55word", "T0ken", "127.0.0.1"):
        assert secret not in shown, secret
    assert "six" not in dependencies(root)  # uv add changes nothing it can't lock


def test_add_never_writes_main_s_index_into_the_project(d, root, monkeypatch):
    """uv add writes an index from UV_INDEX or UV_DEFAULT_INDEX into pyproject.toml; toft's
    gives it the same one in variables it never writes down, so the project stays clean."""
    monkeypatch.setenv("UV_INDEX", "corp=https://pypi.org/simple")
    monkeypatch.setenv("UV_DEFAULT_INDEX", "https://pypi.org/simple")
    passes(d.dispatch("storage.add", scope="p", packages=("six",)))
    text = (root / "pyproject.toml").read_text("utf-8")
    assert "pypi.org" not in text and "tool.uv.index" not in text
    passes(d.dispatch("storage.sync", scope="p"))


OUTER = '[project]\nname = "outer"\nversion = "0"\n\n[tool.uv.workspace]\nmembers = ["p"]\n'


def test_a_workspace_above_the_project_never_takes_its_venv_or_lock(d, root):
    """The template makes the project its own workspace: uv writes nothing above it. One
    whose pyproject.toml lost that table is refused before uv starts."""
    above = root.parent
    (above / "pyproject.toml").write_text(OUTER, encoding="utf-8")
    passes(d.dispatch("storage.sync", scope="p"))
    assert (root / ".venv").is_dir() and (root / "uv.lock").is_file()
    assert not (above / ".venv").exists() and not (above / "uv.lock").exists()
    pyproject = root / "pyproject.toml"
    text = pyproject.read_text("utf-8").replace("[tool.uv.workspace]\nmembers = []\n", "")
    pyproject.write_text(text, encoding="utf-8", newline="\n")
    result = d.dispatch("storage.sync", scope="p")
    assert result.errors[0].code == "UV_WORKSPACE_OUTSIDE"
    assert not (above / ".venv").exists() and not (above / "uv.lock").exists()
