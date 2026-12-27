"""A project's packages and Python with the real uv and the package index: `add`, `remove`,
`lock`, `upgrade`, `outdated` and `python_pin` change `pyproject.toml`, `uv.lock` and
`.python-version` as they say, `storage.uv` runs on the project alone, and an index's
password never shows.

Run it on its own: uv run pytest -m "integration and uv" tests/integration"""

from __future__ import annotations

import base64
import functools
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import tomllib
import zipfile
from collections.abc import Iterator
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


def test_add_writes_main_s_index_down_and_toft_keeps_it(d, root, monkeypatch):
    """uv add writes an index from UV_INDEX or UV_DEFAULT_INDEX into pyproject.toml
    (`[[tool.uv.index]]`); those tables name main's indexes, so toft keeps them."""
    monkeypatch.setenv("UV_INDEX", "corp=https://pypi.org/simple")
    monkeypatch.setenv("UV_DEFAULT_INDEX", "https://pypi.org/simple")
    passes(d.dispatch("storage.add", scope="p", packages=("six",)))
    meta = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))
    tables = meta["tool"]["uv"]["index"]
    assert {table["url"].rstrip("/") for table in tables} == {"https://pypi.org/simple"}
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


# -- a package index on this machine, its path holding a token as a corporate one may ------

TOKEN = "T0KEN"  # too short to look like a credential: uv is let run, and hides it


def wheel(folder: Path, version: str) -> Path:
    """tinypkg `version` as a wheel in `folder`."""
    info = f"tinypkg-{version}.dist-info"
    files = {
        "tinypkg/__init__.py": f"V = {version!r}\n",
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: tinypkg\nVersion: {version}\n",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nGenerator: t\nRoot-Is-Purelib: true\n"
        "Tag: py3-none-any\n",
    }
    record = []
    for name, text in files.items():
        digest = hashlib.sha256(text.encode()).digest()
        b64 = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        record.append(f"{name},sha256={b64},{len(text.encode())}")
    files[f"{info}/RECORD"] = "\n".join([*record, f"{info}/RECORD,,"]) + "\n"
    path = folder / f"tinypkg-{version}-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return path


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


@pytest.fixture
def index(tmp_path) -> Iterator[str]:
    """An index serving tinypkg 0.1, and listing 0.2, whose file is missing: its base URL
    (`http://127.0.0.1:PORT`); the index itself is under `/T0KEN/simple/`."""
    base = tmp_path / "index" / TOKEN
    (base / "simple" / "tinypkg").mkdir(parents=True)
    (base / "files").mkdir()
    made = wheel(base / "files", "0.1")
    sha = hashlib.sha256(made.read_bytes()).hexdigest()
    links = [f'<a href="../../files/{made.name}#sha256={sha}">{made.name}</a>',
             '<a href="../../files/tinypkg-0.2-py3-none-any.whl">tinypkg-0.2</a>']  # fmt: skip
    page = "<html><body>" + "\n".join(links) + "</body></html>"
    (base / "simple" / "tinypkg" / "index.html").write_text(page, encoding="utf-8")
    handler = functools.partial(Quiet, directory=str(tmp_path / "index"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_an_index_s_path_never_shows(d, root, index, monkeypatch, capsys):
    """uv -v names each file it fetches, below the index's path: none of it shows, in the
    terminal or the error (uv 0.13.1 printed the token 7 times)."""
    monkeypatch.setenv("UV_INDEX", f"corp=http://reader:Ind3x-Pa55@{index[7:]}/{TOKEN}/simple")
    capsys.readouterr()
    result = d.dispatch("storage.uv", scope="p", args=("add", "-v", "tinypkg==0.2"))
    assert result.errors[0].code == "UV_FAILED"
    shown = capsys.readouterr().err + json.dumps(result.to_dict())
    assert "tinypkg-0.2-py3-none-any.whl" in shown  # uv said which file it missed
    for secret in (TOKEN, "Ind3x-Pa55"):
        assert secret not in shown, secret


def test_an_index_with_a_token_in_its_path_is_refused_before_uv_starts(d, root, index, monkeypatch):
    monkeypatch.setenv("UV_INDEX_URL", f"{index}/q8Zr2LmX5vNc7TbK4wPa/simple")
    before = (root / "pyproject.toml").read_bytes()
    result = d.dispatch("storage.add", scope="p", packages=("tinypkg",))
    assert result.errors[0].code == "INDEX_TOKEN_IN_PATH"
    assert (root / "pyproject.toml").read_bytes() == before


def test_a_named_index_is_written_down_without_its_login_and_kept(d, root, index, monkeypatch):
    """uv add writes a `name=URL` index into pyproject.toml (`[[tool.uv.index]]`) with the
    package's source; toft passes the name on, keeps that table (it names main's index), and
    neither file holds the login."""
    login = "reader:Ind3x-Pa55"
    monkeypatch.setenv("UV_INDEX", f"corp=http://{login}@{index[7:]}/{TOKEN}/simple")
    passes(d.dispatch("storage.add", scope="p", packages=("tinypkg==0.1",)))
    meta = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))
    tables = meta["tool"]["uv"].get("index", [])
    assert [t["name"] for t in tables] == ["corp"] and "@" not in tables[0]["url"]
    assert in_venv(root, "import tinypkg; print(tinypkg.V)") == "0.1"
    passes(d.dispatch("storage.sync", scope="p"))  # the table names main's index: kept
    passes(d.dispatch("storage.remove", scope="p", packages=("tinypkg",)))
    for name in ("pyproject.toml", "uv.lock"):
        text = (root / name).read_text("utf-8")
        assert "Ind3x-Pa55" not in text and "reader" not in text, name


HOOK = """\
import json
import os
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class Seen(BuildHookInterface):
    def initialize(self, version, build_data):
        seen = sorted(name for name in os.environ if "INDEX" in name.upper())
        Path(self.root, "seen.json").write_text(json.dumps(seen), encoding="utf-8")
"""


def test_the_project_s_build_code_never_sees_mains_index_variables(d, root, index, monkeypatch):
    """A hatch build hook, the project's own code, writes down the index variables it
    sees: none, though the index gives the packages it installs."""
    monkeypatch.setenv("UV_INDEX", f"corp={index}/{TOKEN}/simple")
    monkeypatch.setenv("UV_INDEX_CORP_PASSWORD", "Ind3x-Pa55")
    (root / "hatch_build.py").write_text(HOOK, encoding="utf-8")
    pyproject = root / "pyproject.toml"
    text = pyproject.read_text("utf-8") + "\n[tool.hatch.build.hooks.custom]\n"
    pyproject.write_text(text, encoding="utf-8", newline="\n")
    seen = root / "seen.json"
    passes(d.dispatch("storage.add", scope="p", packages=("tinypkg==0.1",)))
    assert json.loads(seen.read_text("utf-8")) == []  # the hook ran, and saw nothing
    assert in_venv(root, "import tinypkg; print(tinypkg.V)") == "0.1"
    seen.unlink()
    passes(d.dispatch("storage.test", scope="p"))  # a task's sync: the same
    assert not seen.exists() or json.loads(seen.read_text("utf-8")) == []


def test_a_dry_run_lists_the_lock_s_change_and_changes_nothing(d, root):
    passes(d.dispatch("storage.sync", scope="p"))
    files = {name: (root / name).read_bytes() for name in ("pyproject.toml", "uv.lock")}
    report = passes(d.dispatch("storage.add", scope="p", packages=("six<1.17",), dry_run=True))
    (six,) = [c for c in report["changes"] if c["name"] == "six"]
    assert six["before"] is None and six["after"].startswith("1.16")
    assert {name: (root / name).read_bytes() for name in files} == files
    assert in_venv(root, "import importlib.util as u; print(u.find_spec('six'))") == "None"


DIES = """\
import os
from toft.artifacts import MODULE as ARTIFACTS
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE, putback
assert callable(putback.put_back)  # a name that moved away would kill nothing
putback.put_back = lambda *args: os._exit(9)  # it dies after uv's run, before the put-back
with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
    d.register(STORAGE)
    d.register(ARTIFACTS)
    d.dispatch("storage.add", scope="p", packages=("six<1.17",), dry_run=True)
"""


def test_a_dry_run_killed_before_its_put_back_is_put_back_by_the_next_operation(d, root):
    """A dry run in a process that dies between uv's run and the put-back leaves the files
    as uv changed them, and its copies: the next operation puts them back first."""
    passes(d.dispatch("storage.sync", scope="p"))
    files = {name: (root / name).read_bytes() for name in ("pyproject.toml", "uv.lock")}
    died = subprocess.run([sys.executable, "-c", DIES], capture_output=True, check=False)
    assert died.returncode == 9, died.stderr
    assert dependencies(root) == ["six<1.17"]  # left as uv changed it
    passes(d.dispatch("storage.lock", scope="p"))
    assert {name: (root / name).read_bytes() for name in files} == files


# -- the project's own packages: each held to the project as the project is ----------------

OUTPKG = '[project]\nname = "outpkg"\nversion = "0.1.0"\n'


@pytest.fixture
def outside(tmp_path) -> Path:
    """A package outside the project, which uv locks when a route there is left open."""
    folder = tmp_path / "outside" / "outpkg"
    folder.mkdir(parents=True)
    (folder / "pyproject.toml").write_text(OUTPKG, encoding="utf-8")
    return folder


def own_package(root: Path, place: str, toml: str) -> None:
    folder = root / place
    folder.mkdir(parents=True, exist_ok=True)
    meta = f'[project]\nname = "{folder.name}"\nversion = "0.1.0"\n{toml}'
    (folder / "pyproject.toml").write_text(meta, encoding="utf-8", newline="\n")


def reach(root: Path, toml: str) -> None:
    """The project reaches its own packages as `toml` (a [tool.uv.workspace] or sources)."""
    path = root / "pyproject.toml"
    text = path.read_text("utf-8").replace("[tool.uv.workspace]\nmembers = []\n", "")
    path.write_text(text + "\n" + toml, encoding="utf-8", newline="\n")


# what a member in libs/a says, given the outside package (its file URL, its path from the
# member), and the key refused: each route uv takes out of the project from a member
SOURCE = 'dependencies = ["outpkg"]\n[tool.uv.sources]\noutpkg = {{{{ {} }}}}\n'
MEMBER_ROUTES = {
    "a path source": (SOURCE.format('path = "{rel}"'), "tool.uv.sources.outpkg"),
    "a git source": (SOURCE.format('git = "{uri}"'), "tool.uv.sources.outpkg"),
    "a url source": (SOURCE.format('url = "{uri}"'), "tool.uv.sources.outpkg"),
    "an index source": (SOURCE.format('index = "o"') + '\n[[tool.uv.index]]\nname = "o"\n'
                        'url = "http://127.0.0.1:9/simple"\nexplicit = true\n', "tool.uv.index"),
    "an index": ('[[tool.uv.index]]\nurl = "http://127.0.0.1:9/simple"\ndefault = true\n',
                 "tool.uv.index"),
    "a workspace": ('[tool.uv.workspace]\nmembers = ["{rel}"]\n', "tool.uv.workspace.members"),
    "a dependency": ('dependencies = ["outpkg @ {uri}"]\n', "project.dependencies"),
    "an extra": ('[project.optional-dependencies]\nx = ["outpkg @ {uri}"]\n',
                 "project.optional-dependencies.x"),
    "a dependency group": ('[dependency-groups]\ndev = ["outpkg @ {uri}"]\n',
                           "dependency-groups.dev"),
    "a variable": ('dependencies = ["outpkg @ file:///${{PROJECT_ROOT}}/{rel}"]\n',
                   "project.dependencies"),
}  # fmt: skip


@pytest.mark.parametrize("route", MEMBER_ROUTES)
def test_a_member_s_route_out_of_the_project_is_refused_before_uv_starts(d, root, outside, route):
    toml, key = MEMBER_ROUTES[route]
    rel = Path(os.path.relpath(outside, root / "libs" / "a")).as_posix()
    own_package(root, "libs/a", toml.format(rel=rel, uri=outside.as_uri()))
    reach(root, '[tool.uv.workspace]\nmembers = ["libs/*"]\n')
    result = d.dispatch("storage.lock", scope="p")
    assert result.errors and result.errors[0].code == "UV_CONFIG_REFUSED", result.report
    assert result.errors[0].message.endswith(f": libs/a/pyproject.toml {key}")
    assert not (root / "uv.lock").exists()  # uv never ran


def test_a_uv_toml_beside_a_member_is_refused(d, root):
    own_package(root, "libs/a", "")
    (root / "libs/a/uv.toml").write_text('index-url = "http://127.0.0.1:9/simple"\n')
    reach(root, '[tool.uv.workspace]\nmembers = ["libs/*"]\n')
    result = d.dispatch("storage.lock", scope="p")
    assert result.errors and result.errors[0].code == "UV_CONFIG_REFUSED", result.report
    assert result.errors[0].message.endswith(": libs/a/uv.toml index-url")


@pytest.mark.parametrize(
    ("reached", "inner"),
    [
        ('[tool.uv.sources]\na = { path = "libs/a" }\n', "libs/a"),  # a path source's own
        ('[tool.uv.workspace]\nmembers = ["libs/a"]\n', "libs/a/inner"),  # a member's member
    ],
)
def test_a_route_out_from_deeper_in_is_refused(d, root, outside, reached, inner):
    if inner != "libs/a":
        own_package(root, "libs/a", '[tool.uv.workspace]\nmembers = ["inner"]\n')
    own_package(root, inner, f'dependencies = ["outpkg @ {outside.as_uri()}"]\n')
    reach(root, reached)
    result = d.dispatch("storage.lock", scope="p")
    assert result.errors and result.errors[0].code == "UV_CONFIG_REFUSED", result.report
    assert result.errors[0].message.endswith(f": {inner}/pyproject.toml project.dependencies")
    assert not (root / "uv.lock").exists()
