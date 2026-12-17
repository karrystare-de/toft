from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]

TOOLKIT_DIR = Path(__file__).resolve().parent
TEMPLATE = TOOLKIT_DIR / "template" / "kit_common.py"

DEFAULT_KIT = {
    "title": "Demo",
    "summary": "A demo tool.",
    "engine": "demo",
    "tags": [],
}


def _toml_value(value: object) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    return '"' + str(value) + '"'


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def make_kit(tmp_path):
    """A minimal kit folder in ``tmp_path/tools``: ``.env``, the script and ``pyproject.toml``
    (``[tool.kit]`` from ``kit``), plus ``files`` (name -> text)."""

    def make(
        name: str = "demo", files: dict[str, str] | None = None, kit: dict | None = None
    ) -> Path:
        meta = {**DEFAULT_KIT, "script": f"{name}.py", **(kit or {})}
        path = tmp_path / "tools" / name
        path.mkdir(parents=True)
        body = "\n".join(f"{k} = {_toml_value(v)}" for k, v in meta.items())
        _write(
            path / "pyproject.toml",
            f'[project]\nname = "kit-{name}"\nversion = "0.1.0"\n'
            f'requires-python = ">=3.12,<3.13"\ndependencies = []\n\n'
            f"[tool.uv]\npackage = false\n\n[tool.kit]\n{body}\n",
        )
        _write(path / ".env", "# A value\nDEMO_VALUE=<value>\n")
        _write(path / meta["script"], "print('demo')\n")
        for rel, text in (files or {}).items():
            _write(path / rel, text)
        return path

    return make


@pytest.fixture
def oracle_kit(tmp_path):
    """A stand-in for the oracle tool: it declares Oracle Instant Client, has a README, and
    its script is the shared block, so it reads .env like a real tool."""
    from toft_kit.catalog import KitSource, get_kit

    path = tmp_path / "kits" / "oracle"
    path.mkdir(parents=True)
    _write(
        path / ".env",
        "# Oracle connection check settings.\n\n# User to log in as.\nORACLE_USER=<user>\n"
        "# Password; leave it empty and add --ask.\nORACLE_PASSWORD=\n",
    )
    shutil.copyfile(TEMPLATE, path / "oracle.py")
    _write(
        path / "pyproject.toml",
        '[project]\nname = "kit-oracle"\nversion = "0.1.0"\n'
        'requires-python = ">=3.12,<3.13"\ndependencies = ["oracledb>=3.4,<4"]\n\n'
        "[tool.uv]\npackage = false\n\n[tool.kit]\n"
        'title = "Oracle connection check"\nsummary = "Log in to Oracle."\n'
        'engine = "oracle"\nscript = "oracle.py"\ntags = ["database"]\n'
        'client = "oracle-instantclient"\n',
    )
    _write(path / "README.md", "# Oracle connection check\n")
    return get_kit(KitSource(path.parent, "override"), "oracle")


@pytest.fixture
def make_kit_in_git_repo(tmp_path, make_kit):
    from toft_kit.catalog import KitSource, get_kit

    if shutil.which("git") is None:
        pytest.skip("git is not installed")

    def make():
        path = make_kit()
        git = ["git", "-C", str(tmp_path)]
        subprocess.run([*git, "init", "-q", "--object-format=sha256"], check=True)
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run(
            [*git, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "t"],
            check=True,
        )
        return get_kit(KitSource(path.parent, "override"), path.name)

    return make


@pytest.fixture(autouse=True)
def _no_proxy_env(monkeypatch):
    """Kits read the proxy from environment variables; tests must not depend on the runner's."""
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setattr("urllib.request.getproxies_registry", lambda: {}, raising=False)


@pytest.fixture(autouse=True)
def _own_kit_cache(tmp_path, monkeypatch):
    """Every test gets its own download cache, so none touches the owner's real one."""
    monkeypatch.setenv("TOFT_KIT_CACHE", str(tmp_path / "kit-cache"))
