"""uv on a project from main: `storage.uv` for any uv command that stays on the project, and
the package operations (`add`, `remove`, `sync`, `lock`, `upgrade`, `outdated`,
`python_pin`). A fake stands in for uv (`projects.spawn`): it records what it was asked to
run, and can print, fail or write a file as uv would. Nothing here needs the network.

Each test gets its own TOFT_HOME, copied from one made once for the worker: making project
`p` runs git four times and writes the template's files, about three seconds on Windows,
where the copy takes a tenth of that. `test_project_template.py` tests the making."""

from __future__ import annotations

import json
import os
import sys
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.cli import main
from toft.core import locks
from toft.core.redact import REDACTED, Scrubber
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import projects, putback, template
from toft.storage.catalog import ScopeRow, StorageCatalog, now

from .conftest import DATASET, NOTES, Store, err, ok

PY = "3.12"
PYTHONS = b'[{"key": "cpython-3.13.1-windows-x86_64-none", "version": "3.13.1", "path": null}]'


@pytest.fixture
def home(made, create, uv) -> Path:
    """TOFT_HOME with the tenants acme and beta (and personal), and project `p` in acme,
    made as the owner makes them (a copy)."""

    def make() -> None:
        create("acme", "beta")
        with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
            for spec in (STORAGE, ARTIFACTS, NOTES, DATASET):
                d.register(spec)
            ok(d.dispatch("storage.create", scope="p", kind="project"))

    return made.copy("acme-beta-p", make)


@dataclass
class Call:
    argv: list[str]
    cwd: Path
    env: dict[str, str]
    hide: tuple[str, ...]
    keeps: str | None = None  # why it can't be cancelled


@dataclass
class FakeUv:
    """`projects.spawn` for uv: records each call; `exits[command]` is what a command (`add`,
    `pip list`) exits with (0 otherwise), `says[command]` the lines it prints, `writes[command]`
    what it puts on stdout when toft reads it (a Python answers any version asked of
    `python list`), and `does[command](call)` what it changes."""

    calls: list[Call] = field(default_factory=list)
    exits: dict[str, int] = field(default_factory=dict)
    says: dict[str, list[str]] = field(default_factory=dict)
    writes: dict[str, bytes] = field(default_factory=lambda: {"python list": PYTHONS})
    does: dict[str, Callable[[Call], None]] = field(default_factory=dict)

    def __call__(
        self, argv, *, cwd, env, hide=(), tail=None, stdout=None, waits_for=None, show=None
    ) -> int:
        keeps = waits_for.keywords["keeps"]  # of `HandlerContext.waits_for`
        call = Call(list(argv), Path(cwd), dict(env), tuple(hide), keeps)
        self.calls.append(call)
        command = argv[1] if argv[1] not in ("pip", "python") else " ".join(argv[1:3])
        scrubber = Scrubber(hide)  # as spawn shows a line
        for said in self.says.get(command, []):
            line = scrubber.scrub(said)
            sys.stderr.write(line + "\n")
            if tail is not None:
                tail.append(line + "\n")
        if stdout is not None and command in self.writes:
            stdout.write(self.writes[command])
        if command in self.does:
            self.does[command](call)
        return self.exits.get(command, 0)

    @property
    def argvs(self) -> list[list[str]]:
        return [c.argv[1:] for c in self.calls]


@pytest.fixture
def fake(monkeypatch) -> FakeUv:
    recorder = FakeUv()
    monkeypatch.setattr(projects, "spawn", recorder)
    return recorder


@pytest.fixture
def project(files, uv) -> Path:
    """Project `p`: its folder."""
    return files / "p"


def venv_python(root: Path) -> Path:
    """The project's venv's Python, as a sync would make it."""
    python = root / ".venv" / template.venv_python()
    python.parent.mkdir(parents=True, exist_ok=True)
    python.write_bytes(b"")
    return python


def sync(root: Path, python: str = PY, *backends: str) -> list[list[str]]:
    """toft's own sync, the one a task runs first: with main's index variables, everything but
    the project's own packages, then their build backends (`backends`, the template's by
    default); then, without them and offline, the project's own packages."""
    base = ["sync", "--python", python, "--project", str(root)]
    venv = str(root / ".venv" / template.venv_python())
    backend = [*(backends or [template.BUILD_BACKEND]), "editables"]
    return [
        [*base, "--no-install-local"],
        ["pip", "install", "--python", venv, *backend],
        [*base, "--frozen", "--offline", "--no-build-isolation"],
    ]


# -- storage.uv: what it runs --------------------------------------------------------------


def test_uv_runs_a_project_command_with_the_projects_python(d, project, fake):
    report = ok(d.dispatch("storage.uv", scope="p", args=("lock", "--upgrade")))
    (call,) = fake.calls
    assert call.argv[1:] == ["lock", "--python", PY, "--project", str(project), "--upgrade"]
    assert call.cwd == project and call.env["UV_NO_CONFIG"] == "1"
    assert report == {"scope": "p", "command": "lock", "exit_code": 0}


@pytest.mark.parametrize(
    ("args", "added"),
    [
        (("tree", "--depth", "1"), ["tree", "--python", PY, "--project", "{root}", "--depth", "1"]),
        (
            ("add", "./libs/mine"),
            ["add", "--python", PY, "--project", "{root}", "--no-sync", "./libs/mine"],
        ),
        (("add", "git+https://example.com/x/y"), None),
        (("export", "-o", "requirements.txt"), None),
        (("lock", "--cache-dir", ".cache"), None),
        (
            ("version", "--bump", "minor"),
            ["version", "--python", PY, "--project", "{root}", "--no-sync", "--bump", "minor"],
        ),
        (("workspace", "list"), ["workspace", "list", "--project", "{root}"]),
        (("python", "pin", "3.13"), ["python", "pin", "3.13"]),
        (("python", "list"), ["python", "list"]),
        (("help", "lock"), ["help", "lock"]),
    ],
)
def test_uv_runs_what_stays_on_the_project(d, project, fake, args, added):
    ok(d.dispatch("storage.uv", scope="p", args=args))
    if added is not None:
        assert fake.calls[0].argv[1:] == [w.replace("{root}", str(project)) for w in added]


def test_a_python_or_project_given_is_not_given_twice(d, project, fake):
    ok(d.dispatch("storage.uv", scope="p", args=("lock", "-p", "3.13", "--project", ".")))
    assert fake.calls[0].argv[1:] == ["lock", "-p", "3.13", "--project", "."]


def test_uv_pip_acts_on_the_projects_own_venv(d, project, fake):
    python = venv_python(project)
    ok(d.dispatch("storage.uv", scope="p", args=("pip", "show", "-f", "six")))
    assert fake.calls[0].argv[1:] == ["pip", "show", "--python", str(python), "-f", "six"]


def test_uv_pip_without_a_venv_is_venv_missing(d, project, fake):
    e = err(d.dispatch("storage.uv", scope="p", args=("pip", "list")), "VENV_MISSING")
    assert "toft storage sync p" in e.hint and not fake.calls


@pytest.mark.parametrize("args", [(), ("--project", ".", "lock"), ("-q", "sync")])
def test_the_first_word_must_be_a_uv_command(d, project, fake, args):
    e = err(d.dispatch("storage.uv", scope="p", args=args), "INVALID_PARAMS")
    assert "toft storage uv p -- lock --upgrade" in e.hint
    assert not fake.calls


# -- storage.uv: what it refuses, before anything starts -------------------------------------

REFUSED_COMMANDS = [
    ("tool", "install", "ruff"),
    ("self", "update"),
    ("cache", "clean"),
    ("python", "install", "3.13"),
    ("python", "uninstall", "3.12"),
    ("python", "upgrade"),
    ("python", "update-shell"),
    ("run", "python"),
    ("init",),
    ("venv",),
    ("auth", "login", "example.com"),
    ("publish",),
    ("format",),
    ("pip",),
    ("pip", "compile", "requirements.in"),
    ("pip", "sync", "requirements.txt"),
    ("frobnicate",),
]


@pytest.mark.parametrize("args", REFUSED_COMMANDS)
def test_a_command_beyond_the_project_is_refused(d, project, fake, args):
    e = err(d.dispatch("storage.uv", scope="p", args=args), "UV_COMMAND_REFUSED")
    assert "add, remove, lock, tree" in e.hint and "pip (list, show" in e.hint
    assert not fake.calls


def test_a_refused_command_says_what_does_it_instead(d, project, fake):
    e = err(d.dispatch("storage.uv", scope="p", args=("run", "pytest")), "UV_COMMAND_REFUSED")
    assert "toft storage run p TASK" in e.hint
    e = err(d.dispatch("storage.uv", scope="p", args=("venv",)), "UV_COMMAND_REFUSED")
    assert "toft storage sync p" in e.hint


def outside_args(tmp_path: Path) -> list[tuple[str, ...]]:
    elsewhere = str(tmp_path / "elsewhere")
    return [
        ("lock", "--project", "../other"),
        ("lock", f"--project={elsewhere}"),
        ("lock", "--directory", ".."),
        ("lock", "--cache-dir", elsewhere),
        ("lock", "--python", sys.executable),
        ("lock", f"-p{sys.executable}"),
        ("add", "../lib"),
        ("add", elsewhere),
        ("add", "~/lib"),
        ("export", "-o", "../requirements.txt"),
        ("export", "--output-file=../x.txt"),
        ("export", "--output-file", "../dist/x.txt"),
        ("export", "-o", elsewhere),
        ("add", "file:///C:/store/wheels/x.whl"),
        ("add", "x @ file:///C:/store/wheels/x.whl"),
        ("add", "x @ ../x"),
        ("pip", "install", "-e", "../lib"),
        ("pip", "install", "--", "../lib"),
    ]


def test_a_path_outside_the_project_is_refused(d, project, fake, tmp_path):
    venv_python(project)
    for args in outside_args(tmp_path):
        e = err(d.dispatch("storage.uv", scope="p", args=args), "UV_COMMAND_REFUSED")
        assert "outside the project" in e.message or "local file URL" in e.message, args
    assert not fake.calls


def test_a_link_in_the_project_that_leads_out_is_refused(d, project, fake, tmp_path, link):
    outside = tmp_path / "outside"
    outside.mkdir()
    link(project / "libs", outside)
    for args in [("add", "./libs/x"), ("add", "libs"), ("lock", "--cache-dir", "libs")]:
        e = err(d.dispatch("storage.uv", scope="p", args=args), "UV_COMMAND_REFUSED")
        assert "outside the project" in e.message, args
    assert not fake.calls


REFUSED_OPTIONS = [
    ("lock", "--index-url", "https://mirror.example/simple"),
    ("lock", "-i", "https://mirror.example/simple"),
    ("lock", "--extra-index-url=https://mirror.example/simple"),
    ("add", "--index", "corp=https://corp.example/simple", "polars"),
    ("add", "--default-index", "https://corp.example/simple", "polars"),
    ("lock", "--find-links", "wheels"),
    ("lock", "-f", "wheels"),
    ("export", "--emit-index-url"),
    ("export", "--emit-find-links"),
    ("lock", "--keyring-provider", "subprocess"),
    ("lock", "--config-file", "uv.toml"),
    ("lock", "--allow-insecure-host", "mirror.example"),
    ("pip", "install", "--target", "lib", "six"),
    ("pip", "install", "-t", "lib", "six"),
    ("pip", "install", "--prefix", "lib", "six"),
    ("pip", "install", "--system", "six"),
    ("pip", "install", "--user", "six"),
    ("pip", "install", "--break-system-packages", "six"),
    ("pip", "install", "--python", "3.12", "six"),
    ("pip", "install", "-p", "3.12", "six"),
    ("pip", "install", "-r", "requirements.txt"),
    ("add", "-r", "requirements.txt"),
    ("pip", "install", "-c", "constraints.txt", "six"),
    ("add", "--script", "x.py", "six"),
    ("lock", "--active"),
    ("python", "pin", "--global", "3.13"),
    ("lock", "--with", "../x"),
    ("lock", "--frob"),
    ("lock", "-Z"),
    ("lock", "-qZ"),
]


@pytest.mark.parametrize("args", REFUSED_OPTIONS)
def test_an_option_that_reaches_beyond_the_project_is_refused(d, project, fake, args):
    venv_python(project)
    e = err(d.dispatch("storage.uv", scope="p", args=args), "UV_COMMAND_REFUSED")
    assert "option" in e.message and "storage.uv runs uv on the project alone" in e.hint
    assert not fake.calls


REFUSAL_SENTENCES = {
    ("lock", "--directory", ".."): "the path given to --directory leads outside the project's "
    "folder",
    ("add", "../lib"): "a path given to uv leads outside the project's folder",
    ("lock", "--index-url", "x"): "storage.uv does not pass the option --index-url to uv: ",
    ("lock", "--frob"): "storage.uv does not pass an option it does not know to uv",
    ("tool", "list"): "storage.uv does not run uv tool: ",
    ("python", "install", "3.13"): "storage.uv does not run uv python install: ",
    ("frobnicate",): "storage.uv does not run this uv command: ",
}


def test_a_refusal_is_a_sentence(d, project, fake):
    for args, start in REFUSAL_SENTENCES.items():
        e = err(d.dispatch("storage.uv", scope="p", args=args), "UV_COMMAND_REFUSED")
        assert e.message.startswith(start), e.message


TOKEN = "ghp_S3cretT0kenXYZ0123456789abcdef"


@pytest.mark.parametrize(
    "args",
    [(TOKEN,), ("pip", TOKEN), ("python", TOKEN), ("lock", f"--{TOKEN}"), ("lock", f"-{TOKEN}")],
)
def test_a_refusal_never_repeats_a_word_uv_does_not_know(recorded, fake, args):
    """It may be a token pasted in the wrong place: run history keeps the error."""
    d, store = recorded
    e = err(d.dispatch("storage.uv", scope="p", args=args), "UV_COMMAND_REFUSED")
    kept = e.message + e.hint + repr(store.started_runs) + repr(store.results)
    assert "S3cret" not in kept


def test_a_setting_for_one_package_is_no_path(d, project, fake):
    ok(d.dispatch("storage.uv", scope="p", args=("lock", "--config-settings-package", "x:y=z")))
    ok(d.dispatch("storage.uv", scope="p", args=("lock", "-C", "editable_mode=compat")))


EXPANDING = [
    ("add", "outpkg @ ${USERPROFILE}/outpkg"),
    ("add", "outpkg @ $HOME/outpkg"),
    ("add", "outpkg @ %USERPROFILE%/outpkg"),
    ("add", "${HOME}/outpkg"),
    ("pip", "install", "${HOME}/outpkg"),
    ("pip", "install", "-e", "$HOME/outpkg"),
    ("export", "-o", "${TEMP}/x.txt"),
    ("python", "find", "$PY"),
    ("python", "pin", "${PY}"),
    ("lock", "-C", "x=${HOME}"),
    ("lock", "--", "${HOME}"),
]


@pytest.mark.parametrize("args", EXPANDING)
def test_a_word_uv_would_fill_in_from_a_variable_is_refused(d, project, fake, args):
    """uv expands ${NAME} and $NAME in a path (and %NAME% on Windows): it could lead
    anywhere, so it is refused before anything starts."""
    venv_python(project)
    e = err(d.dispatch("storage.uv", scope="p", args=args), "UV_COMMAND_REFUSED")
    assert "variable" in e.message and not fake.calls


def test_a_refused_index_says_where_the_index_comes_from(d, project, fake):
    e = err(
        d.dispatch("storage.uv", scope="p", args=("lock", "--index-url", "https://u:pw@x/s")),
        "UV_COMMAND_REFUSED",
    )
    assert "UV_INDEX_URL" in e.message and "pw" not in e.message + e.hint


def test_a_refused_command_starts_nothing(d, home, project, fake):
    """No process, and no tools folder made in the project's temp."""
    for args in (("tool", "run", "ruff"), ("lock", "--index-url", "x"), ("add", "../x")):
        err(d.dispatch("storage.uv", scope="p", args=args), "UV_COMMAND_REFUSED")
    assert not fake.calls
    assert not list((home / "tenants/acme/temp").glob("projects/*/bin"))


# -- a project's own uv settings -------------------------------------------------------------


OWN_WORKSPACE = "[tool.uv.workspace]\nmembers = []\n"


def add_to_pyproject(root: Path, text: str) -> None:
    """`text` at the end of the project's pyproject.toml; a [tool.uv.workspace] in it takes
    the template's place."""
    path = root / "pyproject.toml"
    before = path.read_text("utf-8")
    if "[tool.uv.workspace]" in text:
        before = drop_own_workspace(before)
    path.write_text(before + "\n" + text, encoding="utf-8", newline="\n")


def drop_own_workspace(text: str) -> str:
    """A pyproject.toml without the template's own [tool.uv.workspace] table."""
    assert OWN_WORKSPACE in text
    return text.replace(OWN_WORKSPACE, "")


def set_dependencies(root: Path, *requirements: str) -> None:
    path = root / "pyproject.toml"
    listed = ", ".join(json.dumps(r) for r in requirements)
    text = path.read_text("utf-8").replace("dependencies = []", f"dependencies = [{listed}]")
    path.write_text(text, encoding="utf-8", newline="\n")


INDEX = "https://mirror.example/simple"  # main's: uv writes it in a table of its own


def uv_writes(root: Path, *requirements: str) -> None:
    """What `uv add` writes in pyproject.toml before it asks the index anything: the requirements,
    in a list it lays out anew, and main's index."""
    path = root / "pyproject.toml"
    listed = "".join(f"    {json.dumps(r)},\n" for r in requirements)
    text = path.read_text("utf-8")
    assert "dependencies = []" in text
    text = text.replace("dependencies = []", f"dependencies = [\n{listed}]")
    index = f'\n[[tool.uv.index]]\nurl = "{INDEX}"\n'
    path.write_text(text + index, encoding="utf-8", newline="\n")


REACHING = [
    ('[tool.uv]\nindex-url = "https://u:S3CRET-1@mirror.example/simple"\n', "tool.uv.index-url"),
    ('[tool.uv]\nextra-index-url = ["https://mirror.example/simple"]\n', "tool.uv.extra-index-url"),
    ('[tool.uv]\nfind-links = ["C:/store/wheels"]\n', "tool.uv.find-links"),
    ('[tool.uv]\ncache-dir = "../cache"\n', "tool.uv.cache-dir"),
    ('[tool.uv]\npython-install-dir = "../pythons"\n', "tool.uv.python-install-dir"),
    ('[tool.uv]\nkeyring-provider = "subprocess"\n', "tool.uv.keyring-provider"),
    ('[[tool.uv.index]]\nname = "corp"\nurl = "https://corp.example/simple"\n', "tool.uv.index"),
    ('[tool.uv.pip]\ntarget = "lib"\n', "tool.uv.pip.target"),
    ('[tool.uv.sources]\nlib = { path = "../lib" }\n', "tool.uv.sources.lib"),
    ('[tool.uv.sources]\nlib = [{ path = "../lib", marker = "sys_platform == \'win32\'" }]\n',
     "tool.uv.sources.lib"),
    ('[tool.uv.sources]\nlib = { git = "file:///C:/repos/lib" }\n', "tool.uv.sources.lib"),
    ('[tool.uv.sources]\nlib = { url = "file:///C:/store/lib.whl" }\n', "tool.uv.sources.lib"),
    ('[tool.uv.workspace]\nmembers = ["../*"]\n', "tool.uv.workspace.members"),
    ('[tool.uv]\ndev-dependencies = ["x @ file:///C:/store/x.whl"]\n', "tool.uv.dev-dependencies"),
    ('[tool.uv]\ndev-dependencies = ["outpkg @ ../outpkg"]\n', "tool.uv.dev-dependencies"),
    ('[tool.uv.sources]\nlib = { path = "${HOME}/lib" }\n', "tool.uv.sources.lib"),
    ('[tool.uv.sources]\nlib = { path = "libs/$LIB" }\n', "tool.uv.sources.lib"),
    ('[tool.uv]\nconstraint-dependencies = ["x==%V%"]\n', "tool.uv.constraint-dependencies"),
    ('[tool.uv.workspace]\nmembers = ["$HOME/x"]\n', "tool.uv.workspace.members"),
    ('[tool.uv.workspace]\nmembers = ["lib*/../../../outpkg"]\n', "tool.uv.workspace.members"),
    ('[tool.uv.workspace]\nmembers = ["libs/../.."]\n', "tool.uv.workspace.members"),
    ('[project.optional-dependencies]\nextra = ["outpkg @ C:/elsewhere/outpkg"]\n',
     "project.optional-dependencies.extra"),
]  # fmt: skip


@pytest.mark.parametrize(("toml", "key"), REACHING)
def test_a_project_setting_that_reaches_beyond_it_is_refused(d, project, fake, toml, key):
    """Each uv call refuses it, a task's sync included, before anything starts; the error
    names the key, never its value."""
    add_to_pyproject(project, toml)
    for op, params in [("storage.uv", {"args": ("lock",)}), ("storage.sync", {}),
                       ("storage.test", {})]:  # fmt: skip
        e = err(d.dispatch(op, scope="p", **params), "UV_CONFIG_REFUSED")
        assert key in e.message and "S3CRET" not in e.message + e.hint
        assert "UV_INDEX_URL" in e.hint and "toft storage show p" in e.hint
    assert not fake.calls


@pytest.mark.parametrize(
    "requirement",
    [
        "x @ file:///C:/store/x.whl",
        "outpkg @ C:/elsewhere/outpkg",
        "outpkg @ ../outpkg",
        "outpkg@../outpkg",
        "outpkg[extra] @ ./libs/outpkg ; python_version >= '3.12'",
        "outpkg @ ${HOME}/outpkg",
        "outpkg @ git+file:///C:/repos/outpkg",
    ],
)
def test_a_dependency_from_a_folder_or_file_of_this_machine_is_refused(
    d, project, fake, requirement
):
    """A direct reference (PEP 508 `name @ where`) that is not on the network: a package of
    the project's own comes in through [tool.uv.sources], whose path is held to the project."""
    set_dependencies(project, "six", requirement)
    e = err(d.dispatch("storage.lock", scope="p"), "UV_CONFIG_REFUSED")
    assert "project.dependencies" in e.message and not fake.calls


def test_a_dependency_from_the_network_is_kept(d, project, fake):
    set_dependencies(project, "x @ https://example.com/x-1.0-py3-none-any.whl", "y>=1")
    ok(d.dispatch("storage.lock", scope="p"))


def test_a_workspace_member_through_a_link_out_is_refused(d, project, fake, tmp_path, link):
    outside = tmp_path / "outside"
    (outside / "x").mkdir(parents=True)
    (project / "libs").mkdir()
    link(project / "libs" / "a", outside / "x")
    add_to_pyproject(project, '[tool.uv.workspace]\nmembers = ["libs/*"]\n')
    e = err(d.dispatch("storage.sync", scope="p"), "UV_CONFIG_REFUSED")
    assert "tool.uv.workspace.members" in e.message and not fake.calls


def test_the_template_makes_the_project_its_own_workspace(d, files, project, fake):
    """uv then never walks up to a pyproject.toml above the project (uv 0.13.1)."""
    meta = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))
    assert meta["tool"]["uv"]["workspace"] == {"members": []}
    outer = files / "pyproject.toml"
    outer.write_text(OUTER_WORKSPACE, encoding="utf-8")
    ok(d.dispatch("storage.sync", scope="p"))


OUTER_WORKSPACE = (
    '[project]\nname = "outer"\nversion = "0"\n\n[tool.uv.workspace]\nmembers = ["*"]\n'
)


@pytest.mark.parametrize("mark", ["", "\ufeff"], ids=["plain", "with a byte order mark"])
def test_a_workspace_above_a_project_without_its_own_is_refused(d, files, project, fake, mark):
    """uv would take it as the project's workspace, and write the venv and uv.lock there."""
    path = project / "pyproject.toml"
    path.write_text(drop_own_workspace(path.read_text("utf-8")), encoding="utf-8", newline="\n")
    outer = files / "pyproject.toml"
    outer.write_text(mark + OUTER_WORKSPACE, encoding="utf-8")
    for op, params in [("storage.uv", {"args": ("lock",)}), ("storage.sync", {}),
                       ("storage.add", {"packages": ("six",)}), ("storage.test", {})]:  # fmt: skip
        e = err(d.dispatch(op, scope="p", **params), "UV_WORKSPACE_OUTSIDE")
        assert str(outer) in e.hint and "[tool.uv.workspace]" in e.hint
    assert not fake.calls
    outer.write_text('[project]\nname = "outer"\nversion = "0"\n', encoding="utf-8")
    ok(d.dispatch("storage.sync", scope="p"))  # a pyproject.toml without a workspace: no root


def test_a_uv_toml_in_the_project_is_checked_as_tool_uv_is(d, project, fake):
    (project / "uv.toml").write_text('index-url = "https://x.example"\n', encoding="utf-8")
    e = err(d.dispatch("storage.sync", scope="p"), "UV_CONFIG_REFUSED")
    assert "uv.toml index-url" in e.message
    (project / "uv.toml").write_text('resolution = "lowest-direct"\n', encoding="utf-8")
    ok(d.dispatch("storage.sync", scope="p"))
    (project / "uv.toml").write_text("resolution = \n", encoding="utf-8")
    e = err(d.dispatch("storage.sync", scope="p"), "BAD_PROJECT")
    assert "uv.toml" in e.message


@pytest.mark.parametrize(
    "toml",
    [
        '[tool.uv.sources]\nlib = { path = "libs/lib", editable = true }\n',
        '[tool.uv.sources]\nlib = { git = "https://example.com/lib", tag = "v1" }\n',
        "[tool.uv.sources]\nlib = { workspace = true }\n"
        '\n[tool.uv.workspace]\nmembers = ["libs/*"]\n',
        '[tool.uv]\npackage = true\nresolution = "lowest-direct"\n',
    ],
)
def test_a_setting_that_stays_in_the_project_is_kept(d, project, fake, toml):
    add_to_pyproject(project, toml)
    ok(d.dispatch("storage.sync", scope="p"))


def test_a_venv_or_lock_that_is_a_link_out_is_refused(d, project, fake, tmp_path, link):
    """uv would write through it: into another venv, a runtime's say."""
    other = tmp_path / "other-venv"
    other.mkdir()
    link(project / ".venv", other)
    e = err(d.dispatch("storage.sync", scope="p"), "UV_CONFIG_REFUSED")
    assert ".venv" in e.message and not fake.calls


# -- the package operations ------------------------------------------------------------------


def test_add_runs_uv_add_then_toft_s_own_sync(d, project, fake):
    report = ok(d.dispatch("storage.add", scope="p", packages=("polars>=1", "httpx")))
    assert fake.argvs == [
        ["add", "--python", PY, "--project", str(project), "--no-sync", "polars>=1", "httpx"],
        *sync(project),
    ]
    assert report == {"scope": "p", "packages": ["polars>=1", "httpx"], "exit_code": 0}


def test_remove_runs_uv_remove_then_syncs(d, project, fake):
    report = ok(d.dispatch("storage.remove", scope="p", packages=("httpx",)))
    assert fake.argvs == [
        ["remove", "--python", PY, "--project", str(project), "--no-sync", "httpx"],
        *sync(project),
    ]
    assert report["packages"] == ["httpx"] and report["exit_code"] == 0


def test_sync_is_the_same_calls_a_task_makes_first(d, project, fake):
    report = ok(d.dispatch("storage.sync", scope="p"))
    ok(d.dispatch("storage.test", scope="p"))
    synced, task_synced = fake.calls[:3], fake.calls[3:6]
    assert [c.argv[1:] for c in synced] == sync(project)
    for call, task_call in zip(synced, task_synced, strict=True):
        assert (call.argv, call.env, call.hide) == (task_call.argv, task_call.env, task_call.hide)
    assert report == {"scope": "p", "python": PY, "exit_code": 0}


def test_the_project_s_own_code_installs_without_mains_index_variables(
    d, project, fake, monkeypatch
):
    """Its code (a build hook) runs only in the last step, which gets none of main's index
    variables and no network: the steps before, with them, install everything else and the
    build backend."""
    monkeypatch.setenv("UV_INDEX", "corp=https://corp.example/simple")
    monkeypatch.setenv("UV_INDEX_CORP_PASSWORD", "C0rp-Passw0rd")
    ok(d.dispatch("storage.sync", scope="p"))
    with_index, backend, own = fake.calls
    for call in (with_index, backend):
        assert call.env["UV_INDEX"] and call.env["UV_INDEX_CORP_PASSWORD"]
    assert not [name for name in own.env if "INDEX" in name.upper()]
    assert "C0rp-Passw0rd" not in json.dumps(own.env) and "--offline" in own.argv


MEMBER = """\
[project]
name = "a"
version = "0.1.0"

[build-system]
requires = [{}]
build-backend = "uv_build"
"""


def test_the_build_backends_of_the_projects_own_packages_go_in_first(d, project, fake):
    (project / "libs" / "a").mkdir(parents=True)
    member = MEMBER.format('"uv_build>=0.9,<0.10", "hatchling>=1.27,<2"')
    (project / "libs/a/pyproject.toml").write_text(member, encoding="utf-8")
    add_to_pyproject(project, '[tool.uv.workspace]\nmembers = ["libs/*"]\n')
    ok(d.dispatch("storage.sync", scope="p"))
    assert fake.argvs == sync(project, PY, template.BUILD_BACKEND, "uv_build>=0.9,<0.10")


@pytest.mark.parametrize("requirement", ['"uv_build @ ../uv_build"', '"x @ file:///C:/x.whl"'])
def test_a_build_backend_from_this_machine_is_refused(d, project, fake, requirement):
    (project / "libs" / "a").mkdir(parents=True)
    (project / "libs/a/pyproject.toml").write_text(MEMBER.format(requirement), encoding="utf-8")
    add_to_pyproject(project, '[tool.uv.workspace]\nmembers = ["libs/*"]\n')
    e = err(d.dispatch("storage.sync", scope="p"), "UV_CONFIG_REFUSED")
    assert "libs/a/pyproject.toml build-system.requires" in e.message and not fake.calls
    path = project / "pyproject.toml"
    text = path.read_text("utf-8").replace(f'"{template.BUILD_BACKEND}"', requirement)
    path.write_text(text, encoding="utf-8", newline="\n")  # the project's own: refused first
    e = err(d.dispatch("storage.sync", scope="p"), "UV_CONFIG_REFUSED")
    assert e.message.endswith(": build-system.requires") and not fake.calls


# -- the project's own packages: each is held to the project as the project is ----------------


def own_package(root: Path, place: str, toml: str = "", project: str = "") -> None:
    """A package of the project's own in folder `place`: its pyproject.toml, with `project`
    in its [project] table and `toml` after it."""
    folder = root / place
    folder.mkdir(parents=True, exist_ok=True)
    meta = f'[project]\nname = "{folder.name}"\nversion = "0.1.0"\n{project}\n{toml}'
    (folder / "pyproject.toml").write_text(meta, encoding="utf-8", newline="\n")


# (its [project] lines, what follows them, the key refused): a member in libs/a reaches out
OWN_REACHING = [
    ("", '[tool.uv.sources]\nlib = { path = "../../../lib" }\n', "tool.uv.sources.lib"),
    ("", '[tool.uv.sources]\nlib = { git = "file:///C:/repos/lib" }\n', "tool.uv.sources.lib"),
    ("", '[tool.uv.sources]\nlib = { url = "file:///C:/store/lib.whl" }\n',
     "tool.uv.sources.lib"),
    ("", '[tool.uv.sources]\nlib = { index = "corp" }\n\n[[tool.uv.index]]\nname = "corp"\n'
     'url = "https://corp.example/simple"\nexplicit = true\n', "tool.uv.index"),
    ("", '[[tool.uv.index]]\nurl = "https://corp.example/simple"\ndefault = true\n',
     "tool.uv.index"),
    ("", '[tool.uv]\nindex-url = "https://mirror.example/simple"\n', "tool.uv.index-url"),
    ("", '[tool.uv.workspace]\nmembers = ["../../../*"]\n', "tool.uv.workspace.members"),
    ('dependencies = ["outpkg @ file:///C:/store/outpkg.whl"]', "", "project.dependencies"),
    ('dependencies = ["outpkg @ ../../../outpkg"]', "", "project.dependencies"),
    ("", '[project.optional-dependencies]\nextra = ["outpkg @ C:/elsewhere/outpkg"]\n',
     "project.optional-dependencies.extra"),
    ("", '[dependency-groups]\ndev = ["outpkg @ file:///C:/outpkg"]\n', "dependency-groups.dev"),
    ("", '[tool.uv.sources]\nlib = { path = "${HOME}/lib" }\n', "tool.uv.sources.lib"),
    ('dependencies = ["x @ https://${HOST}/x-1.0-py3-none-any.whl"]', "",
     "project.dependencies"),
    ("", '[tool.uv]\nconstraint-dependencies = ["x==%V%"]\n', "tool.uv.constraint-dependencies"),
]  # fmt: skip


@pytest.mark.parametrize(("lines", "toml", "key"), OWN_REACHING)
@pytest.mark.parametrize(
    "reached",
    ['[tool.uv.workspace]\nmembers = ["libs/*"]\n', '[tool.uv.sources]\na = { path = "libs/a" }\n'],
)
def test_a_package_of_the_project_s_own_that_reaches_beyond_it_is_refused(
    d, project, fake, reached, lines, toml, key
):
    """A workspace member's pyproject.toml, or a path source's, is held to the project as
    the project's is: the error names its file and key, never the value."""
    own_package(project, "libs/a", toml, lines)
    add_to_pyproject(project, reached)
    for op, params in [("storage.uv", {"args": ("lock",)}), ("storage.sync", {})]:
        e = err(d.dispatch(op, scope="p", **params), "UV_CONFIG_REFUSED")
        assert e.message.endswith(f": libs/a/pyproject.toml {key}"), e.message
        assert "corp.example" not in e.message and "outpkg" not in e.message
    assert not fake.calls


def test_a_uv_toml_beside_a_package_of_the_project_s_own_is_refused(d, project, fake):
    own_package(project, "libs/a")
    (project / "libs/a/uv.toml").write_text('index-url = "https://mirror.example/simple"\n')
    add_to_pyproject(project, '[tool.uv.workspace]\nmembers = ["libs/*"]\n')
    e = err(d.dispatch("storage.lock", scope="p"), "UV_CONFIG_REFUSED")
    assert e.message.endswith(": libs/a/uv.toml index-url") and not fake.calls


@pytest.mark.parametrize(
    ("outer", "inner"),
    [
        ('[tool.uv.workspace]\nmembers = ["inner"]\n', "libs/a/inner"),  # a member's member
        ('[tool.uv.sources]\nb = { path = "../b" }\n', "libs/b"),  # a member's sibling
        ('[tool.uv.sources]\nb = { path = "inner" }\n', "libs/a/inner"),  # its path source
    ],
)
def test_a_package_a_package_of_the_project_s_own_reaches_is_held_too(
    d, project, fake, outer, inner
):
    """However deep: a member's member, a member's path source (beside it, inside the
    project), and what those reach in turn."""
    own_package(project, "libs/a", outer)
    own_package(project, inner, project='dependencies = ["outpkg @ file:///C:/outpkg.whl"]')
    add_to_pyproject(project, '[tool.uv.workspace]\nmembers = ["libs/a"]\n')
    e = err(d.dispatch("storage.sync", scope="p"), "UV_CONFIG_REFUSED")
    assert e.message.endswith(f": {inner}/pyproject.toml project.dependencies"), e.message
    assert not fake.calls


def test_a_path_climbing_out_through_a_link_is_held_where_the_system_takes_it(
    d, project, fake, link
):
    """`libs/a` is a link to `deep`, so `../..` from it is the project by its name, but the
    folder above the project where POSIX follows the link first. Windows takes `..` off by
    name before it follows a link: the project, there too."""
    own_package(project, "deep", '[tool.uv.sources]\nup = { path = "../.." }\n')
    (project / "libs").mkdir()
    link(project / "libs" / "a", project / "deep")
    add_to_pyproject(project, '[tool.uv.workspace]\nmembers = ["libs/a"]\n')
    result = d.dispatch("storage.lock", scope="p")
    if os.name == "nt":
        ok(result)
    else:
        e = err(result, "UV_CONFIG_REFUSED")
        assert e.message.endswith(": libs/a/pyproject.toml tool.uv.sources.up")


def test_packages_of_the_project_s_own_that_stay_in_it_are_synced(d, project, fake):
    """Members and path sources that reach each other, and the project itself, in a circle:
    each read once, its build backend put in first."""
    backend = '[build-system]\nrequires = ["uv_build>=0.9,<0.10"]\nbuild-backend = "uv_build"\n'
    sources = '[tool.uv.sources]\nb = { path = "../b" }\np = { path = "../.." }\n'
    own_package(project, "libs/a", sources + "\n" + backend)
    own_package(project, "libs/b", '[tool.uv.sources]\na = { path = "../a" }\n')
    add_to_pyproject(project, '[tool.uv.workspace]\nmembers = ["libs/a"]\n')
    ok(d.dispatch("storage.sync", scope="p"))
    assert fake.argvs == sync(project, PY, template.BUILD_BACKEND, "uv_build>=0.9,<0.10")


@pytest.mark.parametrize(
    ("args", "instead"),
    [(("sync",), "toft storage sync p"), (("sync", "--frozen", "-vv"), "toft storage sync p"),
     (("build",), "toft storage build p"), (("pip", "install", "."), "toft storage sync p"),
     (("pip", "install", "-e", "libs/a"), "toft storage sync p"),
     (("pip", "install", "./dist/x-1.0.tar.gz"), "toft storage sync p")],
)  # fmt: skip
def test_what_would_run_the_project_s_code_with_the_index_is_refused(
    d, project, fake, args, instead
):
    """uv would build the project (or a package of its own) with main's index variables,
    which the project's code must never see."""
    venv_python(project)
    (project / "libs" / "a").mkdir(parents=True)
    e = err(d.dispatch("storage.uv", scope="p", args=args), "UV_COMMAND_REFUSED")
    assert "main's index variables" in e.message and not fake.calls
    if instead:
        assert instead in e.hint


def test_uv_add_through_storage_uv_installs_with_toft_s_own_sync(d, project, fake):
    ok(d.dispatch("storage.uv", scope="p", args=("add", "six")))
    assert fake.argvs == [
        ["add", "--python", PY, "--project", str(project), "--no-sync", "six"],
        *sync(project),
    ]
    fake.calls.clear()
    ok(d.dispatch("storage.uv", scope="p", args=("remove", "six", "--no-sync")))
    assert fake.argvs == [["remove", "--python", PY, "--project", str(project), "six",
                           "--no-sync"]]  # fmt: skip


def test_uv_pip_install_of_a_wheel_or_from_the_index_is_kept(d, project, fake):
    venv_python(project)
    ok(d.dispatch("storage.uv", scope="p", args=("pip", "install", "six")))
    ok(
        d.dispatch(
            "storage.uv", scope="p", args=("pip", "install", "./dist/x-1.0-py3-none-any.whl")
        )
    )


def locked(**versions: str) -> str:
    """A uv.lock holding these packages at these versions."""
    entries = [f'[[package]]\nname = "{name}"\nversion = "{version}"\n'
               for name, version in versions.items()]  # fmt: skip
    return "version = 1\n\n" + "\n".join(entries)


DRY_RUNS = [
    ("storage.add", {"packages": ("polars>=1", "httpx")}, "add",
     ["add", "--python", PY, "--project", "{root}", "--no-sync", "polars>=1", "httpx"]),
    ("storage.remove", {"packages": ("six", "httpx")}, "remove",
     ["remove", "--python", PY, "--project", "{root}", "--no-sync", "six", "httpx"]),
    ("storage.upgrade", {}, "lock", ["lock", "--python", PY, "--project", "{root}", "--upgrade"]),
]  # fmt: skip


@pytest.mark.parametrize(("op", "params", "command", "argv"), DRY_RUNS)
def test_a_dry_run_lists_what_the_lock_would_change_and_changes_nothing(
    d, project, fake, monkeypatch, op, params, command, argv
):
    """uv changes the project's files, then toft puts them back: the report lists the
    change uv made to uv.lock, by package. No sync."""
    monkeypatch.setenv("UV_INDEX_URL", INDEX)
    lock, pyproject = project / "uv.lock", project / "pyproject.toml"
    lock.write_text(locked(p="0.1.0", six="1.16.0", httpx="0.27.0"), encoding="utf-8")
    before = {path: path.read_bytes() for path in (lock, pyproject)}

    def changes(call: Call) -> None:  # as uv would
        if command != "lock":
            uv_writes(project, "httpx>=0.27")
        lock.write_text(locked(p="0.1.0", six="1.17.0", polars="1.2.0"), encoding="utf-8")

    fake.does[command] = changes
    report = ok(d.dispatch(op, scope="p", dry_run=True, **params))
    assert report["dry_run"] is True and report["changes"] == [
        {"name": "httpx", "before": "0.27.0", "after": None},
        {"name": "polars", "before": None, "after": "1.2.0"},
        {"name": "six", "before": "1.16.0", "after": "1.17.0"},
    ]
    assert fake.argvs == [[w.replace("{root}", str(project)) for w in argv]]
    assert {path: path.read_bytes() for path in (lock, pyproject)} == before


def test_a_dry_run_that_fails_changes_nothing_either(d, project, fake):
    lock = project / "uv.lock"
    assert not lock.exists()
    fake.does["add"] = lambda call: lock.write_text(locked(x="1"), encoding="utf-8")
    fake.exits["add"] = 1
    result = d.dispatch("storage.add", scope="p", packages=("x",), dry_run=True)
    err(result, "UV_FAILED")
    assert not lock.exists() and result.report["exit_code"] == 1


class Died(BaseException):
    """The process dying: nothing after it runs, as nothing runs after a kill."""


def test_a_dry_run_that_died_before_its_put_back_is_put_back_by_the_next_operation(
    d, project, fake, monkeypatch
):
    """The dry run keeps copies of the files, and a marker, in the project's temp folder
    before uv starts. A dry run that died leaves them: the next operation on the project
    puts the files back before it reads them, unless that dry run still runs."""
    monkeypatch.setenv("UV_INDEX_URL", INDEX)
    lock, pyproject = project / "uv.lock", project / "pyproject.toml"
    lock.write_text(locked(p="0.1.0", six="1.16.0"), encoding="utf-8")
    before = {path: path.read_bytes() for path in (lock, pyproject)}

    def changes(call: Call) -> None:  # as uv would
        uv_writes(project, "six>=1.17")
        lock.write_text(locked(p="0.1.0", six="1.17.0"), encoding="utf-8")

    def dies(*args: Any) -> None:  # between uv's run and the put-back
        monkeypatch.setattr(putback, "put_back", put_back)
        monkeypatch.setattr(putback.Before, "put_back", lambda self: None)  # nor does this
        raise Died

    put_back = putback.put_back
    monkeypatch.setattr(putback, "put_back", dies)
    fake.does["add"] = changes
    with pytest.raises(Died):
        d.dispatch("storage.add", scope="p", packages=("six",), dry_run=True)
    assert lock.read_bytes() != before[lock]  # left as uv changed it
    (marker,) = Path(os.environ["TOFT_HOME"]).glob("tenants/*/temp/projects/*/dry-run/kept")
    ok(d.read("storage.project_look", scope="p"))
    assert marker.exists() and lock.read_bytes() != before[lock]  # a look changes nothing

    held = locks.try_lock(marker.parent / "lock")  # as if that dry run still ran
    assert held is not None
    try:
        e = err(d.dispatch("storage.lock", scope="p"), "DRY_RUN_RUNNING")
        assert "storage.add" not in e.message and lock.read_bytes() != before[lock]
    finally:
        locks.unlock(held)
    seen: dict[Path, bytes] = {}
    fake.does["lock"] = lambda call: seen.update({p: p.read_bytes() for p in (lock, pyproject)})
    ok(d.dispatch("storage.lock", scope="p"))
    assert seen == before and not marker.exists()
    assert {path: path.read_bytes() for path in (lock, pyproject)} == before


def test_an_edit_saved_during_a_dry_run_stays(d, project, fake, monkeypatch):
    """The dry run has uv write in the project's own file, so it tells the two apart: what the
    owner saved meanwhile is no change of uv's."""
    monkeypatch.setenv("UV_INDEX_URL", INDEX)
    pyproject = project / "pyproject.toml"

    def changes(call: Call) -> None:
        uv_writes(project, "httpx>=0.27")
        add_to_pyproject(project, "[tool.mine]\nkey = 1\n")

    fake.does["add"] = changes
    asked = {"scope": "p", "packages": ("httpx",), "dry_run": True}
    e = err(d.dispatch("storage.add", **asked), "EDITED_MEANWHILE")
    assert "httpx" in e.hint and "[tool.mine]" in pyproject.read_text("utf-8")
    fake.does.clear()
    ok(d.dispatch("storage.lock", scope="p"))  # said once, and nothing is put back later
    assert "[tool.mine]" in pyproject.read_text("utf-8")


# -- a call that is ended part way (Cancel, Ctrl-C) ------------------------------------------

STATE = ("pyproject.toml", "uv.lock", ".python-version")


def state(root: Path) -> dict[str, bytes | None]:
    return {n: (root / n).read_bytes() if (root / n).is_file() else None for n in STATE}


def ends(*changes: Callable[[], Any]) -> Callable[[Call], None]:
    """uv makes `changes`, and is ended."""

    def does(call: Call) -> None:
        for change in changes:
            change()
        raise KeyboardInterrupt

    return does


@pytest.mark.parametrize("at", ["the index", "the sync"])
@pytest.mark.parametrize(
    ("op", "params"),
    [("storage.add", {"packages": ("httpx>=0.27", "six")}),
     ("storage.uv", {"args": ("add", "--group", "dev", "httpx", "six")}),
     ("storage.upgrade", {}), ("storage.lock", {})],
)  # fmt: skip
def test_a_call_ended_part_way_leaves_the_projects_files_as_they_were(
    d, project, fake, monkeypatch, capsys, op, params, at
):
    monkeypatch.setenv("UV_INDEX_URL", INDEX)
    (project / "uv.lock").write_text(locked(p="0.1.0"), encoding="utf-8")
    before = state(project)
    command = "lock" if op in ("storage.upgrade", "storage.lock") else "add"

    def writes() -> None:
        if command == "add":
            uv_writes(project, "httpx>=0.27", "six")
        (project / "uv.lock").write_text(locked(p="0.1.0", httpx="0.28.0"), encoding="utf-8")

    if at == "the index" or op == "storage.lock":
        fake.does[command] = ends(writes)
    else:
        fake.does[command] = lambda call: writes()
        fake.does["sync"] = ends()
    with pytest.raises(KeyboardInterrupt):
        d.dispatch(op, scope="p", **params)
    assert state(project) == before
    assert "uv.lock" in capsys.readouterr().err


def test_a_remove_ended_part_way_puts_the_package_back(d, project, fake):
    set_dependencies(project, "httpx>=0.27", "six")
    before = state(project)
    pyproject = project / "pyproject.toml"
    text = pyproject.read_text("utf-8").replace('"httpx>=0.27", ', "")
    fake.does["remove"] = ends(lambda: pyproject.write_text(text, encoding="utf-8", newline="\n"))
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.remove", scope="p", packages=("httpx",))
    assert state(project) == before


@pytest.mark.parametrize("at", ["python pin", "sync"])
def test_a_pin_ended_part_way_puts_the_old_one_back(d, project, fake, at):
    before = state(project)
    fake.does["python pin"] = pin
    if at == "sync":
        fake.does["sync"] = ends()
    else:
        fake.does["python pin"] = lambda call: (pin(call), ends()(call))
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.python_pin", scope="p", python="3.13")
    assert state(project) == before


@pytest.mark.parametrize(
    "edit",
    ["\n[tool.mine]\nkey = 1\n", "\n# mine\n", None, "broken ="],
    ids=["a table", "a comment", "another package", "half typed"],
)
def test_what_the_owner_saved_meanwhile_stays_and_is_said(
    d, project, fake, monkeypatch, capsys, edit
):
    monkeypatch.setenv("UV_INDEX_URL", INDEX)
    pyproject = project / "pyproject.toml"

    def edits() -> None:
        text = pyproject.read_text("utf-8")
        text = text + edit if edit else text.replace('"httpx"', '"httpx",\n    "polars"')
        pyproject.write_text(text, encoding="utf-8", newline="\n")

    fake.does["add"] = ends(lambda: uv_writes(project, "httpx"), edits)
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.add", scope="p", packages=("httpx",))
    text = pyproject.read_text("utf-8")
    assert (edit or '"polars"') in text and '"httpx"' in text
    assert "pyproject.toml is not put back" in capsys.readouterr().err


def test_a_pin_the_owner_changed_meanwhile_stays(d, project, fake):
    version = project / ".python-version"
    mine = ends(lambda: version.write_text("3.14\n", encoding="utf-8"))
    fake.does["python pin"] = lambda call: (pin(call), mine(call))
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.python_pin", scope="p", python="3.13")
    assert version.read_text("utf-8") == "3.14\n"


def test_whose_a_change_of_pyproject_is():
    was = b"[project]\ndependencies = []\n"
    index = b'\n[[tool.uv.index]]\nurl = "https://elsewhere.example/simple"\n'
    assert putback.uvs_own(was, b'[project]\ndependencies = ["six>=1"]\n', ["Six"])
    marked = b"\xef\xbb\xbf" + was  # with a byte order mark, which uv reads past
    assert putback.uvs_own(marked, b'\xef\xbb\xbf[project]\ndependencies = ["six"]\n', ["six"])
    assert not putback.uvs_own(was, was + index, ["six"])  # main names no such index
    assert not putback.uvs_own(None, was, ["six"]) and not putback.uvs_own(was, None, ["six"])
    noted = b'[project]\ndependencies = [\n    "six",  # for the parser\n]\n'
    assert putback.uvs_own(noted, was, ["six"]) and not putback.uvs_own(noted, was, ["httpx"])


def site_packages(root: Path) -> Path:
    lib = "Lib" if sys.platform == "win32" else "lib/python3.12"
    folder = root / ".venv" / lib / "site-packages"
    folder.mkdir(parents=True)
    return folder


def installed(packages: Path, name: str) -> Path:
    """A package as an install leaves it: its file, and the RECORD that lists what it has."""
    info = packages / f"{name}-1.0.dist-info"
    info.mkdir()
    (packages / name).mkdir()
    (packages / name / "__init__.py").write_bytes(b"x = 1\n")
    record = f"{name}/__init__.py,sha256=x,6\n{info.name}/RECORD,,\n"
    (info / "RECORD").write_text(record, encoding="utf-8", newline="\n")
    return info


def test_a_package_half_installed_goes_in_anew(d, project, fake, capsys):
    """uv goes by a package's `.dist-info` alone: a sync that was ended as it installed one would
    leave that broken for good, as the next sync finds it installed."""
    packages = site_packages(project)
    whole, missing, cut = (installed(packages, name) for name in ("whole", "missing", "cut"))
    unlisted = packages / "unlisted-1.0.dist-info"

    def cuts() -> None:
        (packages / "missing/__init__.py").unlink()
        (packages / "cut/__init__.py").write_bytes(b"x")
        unlisted.mkdir()

    fake.does["sync"] = ends(cuts)
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.sync", scope="p")
    assert whole.is_dir()
    assert not missing.exists() and not cut.exists() and not unlisted.exists()
    assert "missing-1.0 was half installed" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("op", "params", "command", "goes_on"),
    [("storage.add", {"packages": ("x",)}, "add", False), ("storage.sync", {}, "sync", False),
     ("storage.uv", {"args": ("version", "--bump", "patch")}, "version", True),
     ("storage.uv", {"args": ("tree",)}, "tree", False)],
)  # fmt: skip
def test_only_what_can_be_put_back_can_be_cancelled(d, project, fake, op, params, command, goes_on):
    ok(d.dispatch(op, scope="p", **params))
    (said,) = {c.keeps for c in fake.calls if c.argv[1] == command}
    assert (said is not None) == goes_on


def test_lock_runs_uv_lock(d, project, fake):
    assert ok(d.dispatch("storage.lock", scope="p"))["exit_code"] == 0
    assert fake.argvs == [["lock", "--python", PY, "--project", str(project)]]


def test_upgrade_upgrades_every_package_or_the_named_ones_then_syncs(d, project, fake):
    ok(d.dispatch("storage.upgrade", scope="p"))
    assert fake.argvs == [["lock", "--python", PY, "--project", str(project), "--upgrade"],
                          *sync(project)]  # fmt: skip
    fake.calls.clear()
    report = ok(d.dispatch("storage.upgrade", scope="p", packages=("polars", "httpx")))
    assert fake.argvs[0] == [
        "lock", "--python", PY, "--project", str(project),
        "--upgrade-package", "polars", "--upgrade-package", "httpx",
    ]  # fmt: skip
    assert fake.argvs[1:] == sync(project) and report["packages"] == ["polars", "httpx"]


def pin(call: Call) -> None:
    """`uv python pin VERSION`, as uv does it."""
    (call.cwd / ".python-version").write_text(call.argv[3] + "\n", encoding="utf-8")


def test_python_pin_pins_with_uv_then_syncs_on_the_new_python(d, project, fake):
    fake.does["python pin"] = pin
    report = ok(d.dispatch("storage.python_pin", scope="p", python="3.13"))
    assert fake.argvs == [
        ["python", "list", "3.13", "--output-format", "json"],
        ["python", "pin", "3.13"],
        *sync(project, "3.13"),
    ]
    assert (project / ".python-version").read_text("utf-8") == "3.13\n"
    assert report == {"scope": "p", "python": "3.13", "exit_code": 0}


@pytest.mark.parametrize("version", ["3", "python3.13", "3.13.1.2", "--global", "3.x"])
def test_python_pin_takes_a_version_only(d, project, fake, version):
    e = err(d.dispatch("storage.python_pin", scope="p", python=version), "INVALID_PARAMS")
    assert "3.12" in e.hint and not fake.calls


def test_a_pin_uv_refuses_leaves_the_python_and_syncs_nothing(d, project, fake):
    fake.exits["python pin"] = 2
    fake.says["python pin"] = ["error: The requested Python version `3.11` is incompatible"]
    e = err(d.dispatch("storage.python_pin", scope="p", python="3.11"), "UV_FAILED")
    assert "exit code 2" in e.message and "incompatible" in e.message
    assert fake.argvs[1:] == [["python", "pin", "3.11"]]
    assert (project / ".python-version").read_text("utf-8") == "3.12\n"


def test_python_pin_refuses_a_version_no_python_answers(d, project, fake):
    """uv would pin it, then fail to sync on it: the project would be left on a pin
    nothing answers."""
    fake.writes["python list"] = b"[]"
    e = err(d.dispatch("storage.python_pin", scope="p", python="3.12.99"), "PYTHON_NOT_FOUND")
    assert "3.12.99" in e.message and "toft storage uv p -- python list" in e.hint
    assert fake.argvs == [["python", "list", "3.12.99", "--output-format", "json"]]
    assert (project / ".python-version").read_text("utf-8") == "3.12\n"


def test_a_pin_whose_sync_fails_puts_the_old_pin_back(d, project, fake):
    fake.does["python pin"] = pin
    fake.exits["sync"] = 1
    result = d.dispatch("storage.python_pin", scope="p", python="3.13")
    e = err(result, "SYNC_FAILED")
    assert (project / ".python-version").read_text("utf-8") == "3.12\n"
    assert "3.12" in e.hint and result.report["exit_code"] == 1


@pytest.mark.parametrize(
    ("op", "params", "command"),
    [("storage.uv", {"args": ("lock",)}, "lock"), ("storage.add", {"packages": ("x",)}, "add"),
     ("storage.remove", {"packages": ("x",)}, "remove"), ("storage.sync", {}, "sync"),
     ("storage.lock", {}, "lock"), ("storage.upgrade", {}, "lock"),
     ("storage.outdated", {}, "pip list"), ("storage.python_pin", {"python": "3.13"}, "sync")],
)  # fmt: skip
def test_a_failed_uv_call_reports_its_exit_code_too(d, project, fake, op, params, command):
    venv_python(project)
    fake.exits[command] = 7
    result = d.dispatch(op, scope="p", **params)
    assert result.errors[0].code in ("UV_FAILED", "SYNC_FAILED")
    assert result.report["exit_code"] == 7 and result.report["scope"] == "p"


OUTDATED = [
    {"name": "six", "version": "1.16.0", "latest_version": "1.17.0", "latest_filetype": "wheel"},
    {"name": "httpx", "version": "0.27.0", "latest_version": "0.28.1", "latest_filetype": "wheel"},
]


def test_outdated_lists_installed_and_newest_versions(d, project, fake):
    python = venv_python(project)
    fake.writes["pip list"] = json.dumps(OUTDATED).encode()
    report = ok(d.dispatch("storage.outdated", scope="p"))
    assert fake.argvs == [
        ["pip", "list", "--python", str(python), "--outdated", "--exclude-editable", "--format"]
        + ["json"]
    ]
    assert report == {
        "scope": "p",
        "packages": [
            {"name": "httpx", "installed": "0.27.0", "newest": "0.28.1"},
            {"name": "six", "installed": "1.16.0", "newest": "1.17.0"},
        ],
        "exit_code": 0,
    }


def test_outdated_needs_the_venv_and_reads_uv_s_answer(d, project, fake):
    err(d.dispatch("storage.outdated", scope="p"), "VENV_MISSING")
    venv_python(project)
    fake.writes["pip list"] = b"not json"
    e = err(d.dispatch("storage.outdated", scope="p"), "UV_OUTPUT_UNREADABLE")
    assert "uv --version" in e.hint


@pytest.mark.parametrize("op", ["storage.add", "storage.remove", "storage.upgrade"])
@pytest.mark.parametrize(
    "package",
    ["../lib", "C:/lib", "pkg @ https://x/p.whl", "--index-url=x", "toft", "toft-db", "x==${V}",
     "x==$V", "x==%V%"],
)  # fmt: skip
def test_a_package_is_a_plain_requirement_from_the_index(d, project, fake, op, package):
    e = err(d.dispatch(op, scope="p", packages=("polars", package)), "INVALID_PARAMS")
    assert e.message.startswith("package #2 is") and not fake.calls


@pytest.mark.parametrize("op", ["storage.add", "storage.remove"])
def test_add_and_remove_need_a_package(d, project, fake, op):
    e = err(d.dispatch(op, scope="p", packages=()), "INVALID_PARAMS")
    assert f"toft storage {op.split('.')[1]} p polars" in e.hint and not fake.calls


@pytest.mark.parametrize(
    ("op", "params", "command"),
    [
        ("storage.add", {"packages": ("nope",)}, "add"),
        ("storage.remove", {"packages": ("nope",)}, "remove"),
        ("storage.lock", {}, "lock"),
        ("storage.upgrade", {}, "lock"),
        ("storage.uv", {"args": ("tree",)}, "tree"),
    ],
)
def test_a_uv_command_that_fails_fails_the_run_with_its_code_and_reason(
    d, project, fake, op, params, command
):
    fake.exits[command] = 2
    fake.says[command] = [
        "Resolving dependencies...",
        "error: Because nope was not found in the package registry, the requirements are "
        "unsatisfiable.",
    ]
    e = err(d.dispatch(op, scope="p", **params), "UV_FAILED")
    assert "exit code 2" in e.message and "nope was not found" in e.message
    assert "above" in e.hint
    assert [c.argv[1] for c in fake.calls] == [command]  # no sync after a failure


def test_a_sync_that_fails_is_sync_failed_with_uv_s_reason(d, project, fake):
    fake.exits["sync"] = 1
    fake.says["sync"] = ["error: No interpreter found for Python 3.12"]
    e = err(d.dispatch("storage.sync", scope="p"), "SYNC_FAILED")
    assert "exit code 1" in e.message and "No interpreter found" in e.message
    e = err(d.dispatch("storage.test", scope="p"), "SYNC_FAILED")  # a task's: the same
    assert "No interpreter found" in e.message


# -- secrets: the proxy and index variables never show -------------------------------------

NETWORK = {
    "HTTPS_PROXY": "http://proxy-user:Pr0xy-S3cret@proxy.example:3128",
    "HTTP_PROXY": "proxy-user:Pr0xy-S3cret@proxy.example:3128",
    "UV_INDEX_URL": "https://tok:1ndex-S3cret@mirror.example/simple",
    "UV_INDEX": "corp=https://me:C0rp-S3cret@corp.example/T0ken-S3cret/simple",
}
SECRETS = ("Pr0xy-S3cret", "1ndex-S3cret", "C0rp-S3cret", "T0ken-S3cret")


@pytest.fixture
def recorded(home, project) -> Iterator[tuple[Dispatcher, Store]]:
    store = Store(max_log_bytes=1 << 20)
    with Dispatcher(TenantContext.at(home, "acme"), {}, store) as d:
        d.register(STORAGE)
        yield d, store


SAYS = """\
import os, re
for name in ("HTTPS_PROXY", "HTTP_PROXY", "UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_INDEX"):
    print(name, os.environ.get(name, "-"))
url = (os.environ.get("UV_INDEX") or os.environ["UV_EXTRA_INDEX_URL"]).split("=", 1)[-1]
login_free = re.sub("//[^/@]+@", "//", url)
print("GET " + login_free + "/polars/")  # as uv shows one: no login
# a file's URL, under the index's path (uv 0.13.1 -v: 7 such lines for one wheel)
wheel = login_free.rsplit("/", 1)[0] + "/files/polars-1.0-py3-none-any.whl"
print("Downloading " + wheel)
print("error: Failed to fetch: " + url)
print("  Caused by: " + wheel + " was not found")
print("  Caused by: proxy " + os.environ["HTTP_PROXY"] + " refused the password Pr0xy-S3cret")
raise SystemExit(3)
"""


@pytest.mark.parametrize("op", ["storage.uv", "storage.add", "storage.sync", "storage.test"])
def test_the_network_settings_never_show(recorded, monkeypatch, capsys, op):
    """A real process stands in for uv: it prints the proxy and index variables it got, then
    fails quoting them. They show nowhere: not in the terminal, the error, run history or the
    run's log."""
    d, store = recorded
    for name, value in NETWORK.items():
        monkeypatch.setenv(name, value)
    real_spawn = projects.spawn

    def uv(argv, *, cwd, env, **kwargs):
        return real_spawn([sys.executable, "-c", SAYS], cwd=cwd, env=env, **kwargs)

    monkeypatch.setattr(projects, "spawn", uv)
    params: dict[str, Any] = {
        "storage.uv": {"args": ("lock",)},
        "storage.add": {"packages": ("polars",)},
    }.get(op, {})
    capsys.readouterr()
    result = d.dispatch(op, scope="p", **params)
    code = "SYNC_FAILED" if op in ("storage.sync", "storage.test") else "UV_FAILED"
    e = err(result, code)
    shown = capsys.readouterr().err
    assert "exit code 3" in e.message and "Failed to fetch" in e.message
    assert "HTTPS_PROXY <" in shown and f"GET {REDACTED}/polars/" in shown
    assert f"Downloading {REDACTED}/files/polars-1.0" in shown  # the index's path is hidden
    assert "UV_INDEX corp=<" in shown or "UV_EXTRA_INDEX_URL <" in shown
    everything = shown + json.dumps(result.to_dict()) + repr(store.started_runs)
    everything += repr(store.results) + repr([log.text for log in store.logs if log])
    assert store.logs[-1] is not None and "Caused by" in store.logs[-1].text
    for secret in SECRETS:
        assert secret not in everything, secret


def test_the_network_settings_never_show_in_a_task_or_git_either(d, project, monkeypatch):
    """Proxies reach a task (uv's index does not): spawn hides them from its output too, and
    a path segment that looks like a credential on its own."""
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(
        projects, "spawn", lambda argv, **kw: calls.append(tuple(kw.get("hide", ()))) or 0
    )
    monkeypatch.setenv("HTTPS_PROXY", NETWORK["HTTPS_PROXY"] + "/" + GITHUB_TOKEN + "/x")
    ok(d.dispatch("storage.test", scope="p"))
    ok(d.dispatch("storage.git", scope="p", args=("status",)))
    for hide in calls:
        assert "Pr0xy-S3cret" in hide and GITHUB_TOKEN in hide


GITHUB_TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" * 2  # core knows its shape
RANDOM_TOKEN = "q8Zr2LmX5vNc7TbK4wPa"  # long, letters and digits: no word of a path


@pytest.mark.parametrize("token", [GITHUB_TOKEN, RANDOM_TOKEN])
@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("UV_INDEX", "corp=https://corp.example/{}/simple"),
        ("UV_INDEX_URL", "https://u:pw@mirror.example/pypi/{}/simple"),
        ("UV_EXTRA_INDEX_URL", "https://a.example/simple https://b.example/{}/simple/"),
        ("UV_DEFAULT_INDEX", "https://mirror.example/{}"),
    ],
)
def test_an_index_url_with_a_credential_in_its_path_is_refused(
    d, project, fake, monkeypatch, token, name, value
):
    """uv writes an index's URL, path and all, into uv.lock (only the login is dropped):
    a token in its path would end up in git. Refused before anything starts, naming the
    variable, never its value."""
    monkeypatch.setenv(name, value.format(token))
    for op, params in [("storage.uv", {"args": ("lock",)}), ("storage.sync", {}),
                       ("storage.test", {})]:  # fmt: skip
        e = err(d.dispatch(op, scope="p", **params), "INDEX_TOKEN_IN_PATH")
        assert name in e.message and token not in e.message + e.hint
        assert "UV_INDEX_<NAME>_PASSWORD" in e.hint
    assert not fake.calls


@pytest.mark.parametrize(
    "path",
    [
        "/simple",
        "/artifactory/api/pypi/pypi-remote/simple",
        "/api/v4/projects/12345678/packages/pypi/simple",
        "/org/_packaging/3f2a5c1e-8b7d-4e6f-9a0b-1c2d3e4f5a6b/pypi/simple",
        "/repository/pypi-group-2024/simple",
    ],
)
def test_an_index_path_of_plain_words_and_ids_is_kept(d, project, fake, monkeypatch, path):
    monkeypatch.setenv("UV_INDEX_URL", "https://mirror.example" + path)
    ok(d.dispatch("storage.sync", scope="p"))


def test_an_index_login_given_by_name_reaches_uv_hidden(d, project, fake, monkeypatch):
    """`UV_INDEX_<NAME>_USERNAME` and `_PASSWORD`, the login of a `name=URL` entry, reach
    uv as the index does, and its output hides them."""
    monkeypatch.setenv("UV_INDEX", "corp=https://corp.example/simple")
    monkeypatch.setenv("UV_INDEX_CORP_USERNAME", "corp-reader")
    monkeypatch.setenv("UV_INDEX_CORP_PASSWORD", "C0rp-Passw0rd")
    ok(d.dispatch("storage.sync", scope="p"))
    call = fake.calls[0]  # the sync's first step: the one that reaches the index
    assert call.env["UV_INDEX_CORP_PASSWORD"] == "C0rp-Passw0rd"
    assert "C0rp-Passw0rd" in call.hide and "corp-reader" in call.hide


@pytest.mark.parametrize("op", ["storage.uv", "storage.sync"])
def test_a_credential_uv_writes_into_the_project_is_taken_back(d, project, fake, monkeypatch, op):
    """A backstop for what toft can't see coming: after each uv call, pyproject.toml and
    uv.lock are searched for the index's login; found, both go back as they were."""
    monkeypatch.setenv("UV_INDEX_URL", "https://reader:Ind3x-Passw0rd@mirror.example/simple")
    pyproject = project / "pyproject.toml"
    before = pyproject.read_bytes()
    lock = project / "uv.lock"
    assert not lock.exists()

    def writes_the_login(call: Call) -> None:
        url = call.env["UV_INDEX_URL"]
        lock.write_text(f'[[package]]\nsource = {{ registry = "{url}" }}\n', encoding="utf-8")
        pyproject.write_bytes(before + f"\n# {url}\n".encode())

    command = "lock" if op == "storage.uv" else "sync"
    fake.does[command] = writes_the_login
    params = {"args": ("lock",)} if op == "storage.uv" else {}
    e = err(d.dispatch(op, scope="p", **params), "UV_WROTE_SECRET")
    assert "pyproject.toml" in e.message and "uv.lock" in e.message
    assert "back as they were" in e.message
    assert "Ind3x-Passw0rd" not in e.message + e.hint
    assert pyproject.read_bytes() == before and not lock.exists()


def test_a_lock_uv_writes_with_no_credential_is_kept(d, project, fake, monkeypatch):
    monkeypatch.setenv("UV_INDEX_URL", "https://reader:Ind3x-Passw0rd@mirror.example/simple")
    lock = project / "uv.lock"
    fake.does["lock"] = lambda call: lock.write_text(
        '[[package]]\nsource = { registry = "https://mirror.example/simple" }\n',
        encoding="utf-8",
    )
    ok(d.dispatch("storage.uv", scope="p", args=("lock",)))
    assert "mirror.example" in lock.read_text("utf-8")


MAIN_INDEXES = {
    "UV_DEFAULT_INDEX": "https://reader:D3fault-Pw@default.example/simple",
    "UV_INDEX": "corp=https://reader:C0rp-Pw@corp.example/T0KEN/simple https://more.example/s",
    "UV_EXTRA_INDEX_URL": "https://extra.example/simple",
}


@pytest.mark.parametrize(
    ("op", "params"),
    [("storage.add", {"packages": ("polars",)}), ("storage.uv", {"args": ("add", "x")})],
)
def test_uv_add_gets_mains_index_variables_as_they_are(d, project, fake, monkeypatch, op, params):
    """A named index (`corp=URL`) keeps its name, so `[tool.uv.sources] x = { index =
    "corp" }` finds it. uv writes such an index, and UV_DEFAULT_INDEX, into pyproject.toml
    without their login (uv 0.13.1); toft keeps that table when it names main's index."""
    for name, value in MAIN_INDEXES.items():
        monkeypatch.setenv(name, value)
    ok(d.dispatch(op, scope="p", **params))
    *reaching, own = fake.calls  # the add and the sync's first steps; then its last
    for call in reaching:
        index = {k: v for k, v in call.env.items() if k.startswith("UV_") and "INDEX" in k}
        assert index == MAIN_INDEXES
    assert not [k for k in own.env if "INDEX" in k]


@pytest.mark.parametrize(
    "toml",
    [
        '[[tool.uv.index]]\nname = "corp"\nurl = "https://corp.example/T0KEN/simple"\n'
        '\n[tool.uv.sources]\ntinypkg = { index = "corp" }\n',
        '[[tool.uv.index]]\nurl = "https://default.example/simple/"\ndefault = true\n',
        '[[tool.uv.index]]\nname = "corp"\nurl = "https://corp.example/T0KEN/simple"\n'
        'explicit = true\n\n[[tool.uv.index]]\nurl = "https://more.example/s"\n',
    ],
)
def test_an_index_table_that_names_mains_index_is_kept(d, project, fake, monkeypatch, toml):
    for name, value in MAIN_INDEXES.items():
        monkeypatch.setenv(name, value)
    add_to_pyproject(project, toml)
    ok(d.dispatch("storage.sync", scope="p"))


def test_an_index_main_gives_twice_is_kept_by_either_name(d, project, fake, monkeypatch):
    """UV_INDEX and UV_DEFAULT_INDEX on the same URL: uv add writes a table for each."""
    monkeypatch.setenv("UV_INDEX", "corp=https://corp.example/simple")
    monkeypatch.setenv("UV_DEFAULT_INDEX", "https://corp.example/simple")
    add_to_pyproject(
        project,
        '[[tool.uv.index]]\nname = "corp"\nurl = "https://corp.example/simple"\n'
        '\n[[tool.uv.index]]\nurl = "https://corp.example/simple"\ndefault = true\n',
    )
    ok(d.dispatch("storage.sync", scope="p"))


@pytest.mark.parametrize(
    "toml",
    [
        '[[tool.uv.index]]\nname = "corp"\nurl = "https://elsewhere.example/simple"\n',
        '[[tool.uv.index]]\nname = "corp"\nurl = "https://reader:C0rp-Pw@corp.example/T0KEN/simple"\n',
        '[[tool.uv.index]]\nname = "other"\nurl = "https://corp.example/T0KEN/simple"\n',
        '[[tool.uv.index]]\nname = "corp"\nurl = "https://corp.example/T0KEN/simple"\n'
        'format = "flat"\n',
        '[[tool.uv.index]]\nurl = "file:///C:/store/simple"\n',
        "[tool.uv]\nindex = 3\n",
    ],
)
def test_an_index_table_main_does_not_give_is_refused(d, project, fake, monkeypatch, toml):
    """Another URL, a login, another name, a setting beyond name, url, default and
    explicit: refused, the value never repeated."""
    for name, value in MAIN_INDEXES.items():
        monkeypatch.setenv(name, value)
    add_to_pyproject(project, toml)
    e = err(d.dispatch("storage.sync", scope="p"), "UV_CONFIG_REFUSED")
    assert "tool.uv.index" in e.message and "C0rp-Pw" not in e.message + e.hint
    assert "names an index main's variables give" in e.hint
    assert not fake.calls


def test_history_keeps_the_command_and_exit_code_never_the_words(recorded, fake):
    d, store = recorded
    ok(d.dispatch("storage.uv", scope="p", args=("add", "s3cret-name")))
    fake.exits["lock"] = 5
    err(d.dispatch("storage.uv", scope="p", args=("lock", "--upgrade-package", "x")), "UV_FAILED")
    ok(d.dispatch("storage.add", scope="p", packages=("polars",)))
    first, second, third = store.started_runs
    assert first.params["args"] == "<2 not recorded>"
    passed, failed, added = store.results
    assert dict(passed.report) == {"command": "add", "exit_code": 0}
    assert "exit code 5" in failed.errors[0].message
    assert dict(failed.report) == {"command": "lock", "exit_code": 5}
    assert dict(added.report) == {"exit_code": 0}
    assert "s3cret" not in repr(store.started_runs) + repr(store.results)


# -- refusals every operation shares ---------------------------------------------------------

OPERATIONS = [
    ("storage.uv", {"args": ("lock",)}),
    ("storage.add", {"packages": ("polars",)}),
    ("storage.remove", {"packages": ("polars",)}),
    ("storage.sync", {}),
    ("storage.lock", {}),
    ("storage.upgrade", {}),
    ("storage.outdated", {}),
    ("storage.python_pin", {"python": "3.13"}),
]


def add_runtime_row(home: Path, name: str) -> None:
    moment = now()
    row = ScopeRow(
        id="r1", name=name, kind="runtime", status="open", alias=None, classification=None,
        purpose=None, owner="runtimes", created_at=moment, updated_at=moment,
    )  # fmt: skip
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat, cat.transaction():
        cat.add(row)


@pytest.mark.parametrize(("operation", "params"), OPERATIONS)
def test_every_operation_refuses_a_scope_that_is_not_a_project(
    d, home, files, uv, fake, operation, params
):
    ok(d.dispatch("storage.create", scope="f"))
    add_runtime_row(home, "py312")
    for scope in ("f", "py312"):
        e = err(d.dispatch(operation, scope=scope, **params), "NOT_A_PROJECT")
        assert scope in e.message and "toft storage create NAME --kind project" in e.hint
    err(d.dispatch(operation, scope="nope", **params), "SCOPE_NOT_FOUND")
    assert not fake.calls


@pytest.mark.parametrize(("operation", "params"), OPERATIONS)
def test_without_uv_each_is_not_installed(d, project, fake, monkeypatch, operation, params):
    venv_python(project)
    monkeypatch.setattr(projects, "find_uv", lambda: None)
    e = err(d.dispatch(operation, scope="p", **params), "NOT_INSTALLED")
    assert "docs.astral.sh/uv" in e.hint


@pytest.mark.parametrize(
    ("operation", "params"), [op for op in OPERATIONS if op[0] != "storage.outdated"]
)
def test_an_archived_tenant_changes_nothing_in_a_project(home, project, fake, operation, params):
    tenant = TenantContext.at(home, "acme", archived=True)
    with Dispatcher(tenant, {}, NullRunStore()) as archived:
        archived.register(STORAGE)
        err(archived.dispatch(operation, scope="p", **params), "TENANT_ARCHIVED")
    assert not fake.calls


def test_the_tiers_are_the_designs():
    tiers = {h.name: h.safety_tier for h in STORAGE.handlers}
    assert tiers["storage.outdated"] == "S0"
    for op in ("uv", "add", "remove", "sync", "lock", "upgrade", "python_pin"):
        assert tiers[f"storage.{op}"] == "S1", op


# -- in a terminal ---------------------------------------------------------------------------


@pytest.fixture
def cli(capsys, monkeypatch, made, create, uv, fake):
    """`cli(*argv)`: the CLI's exit code, stdout and stderr in tenant acme, which holds
    project `p` and folder `f` (a copy); nothing is a terminal unless the test says so."""
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)

    def make() -> None:
        create("acme")
        assert main(["storage", "create", "p", "--kind", "project"]) == 0
        assert main(["storage", "create", "f"]) == 0

    made.copy("acme-p-f", make)
    capsys.readouterr()

    def call(*argv: str) -> tuple[int, str, str]:
        code = main(list(argv))
        out, err = capsys.readouterr()
        return code, out, err

    return call


COMMANDS = [
    (("storage", "uv", "p", "lock", "--", "--upgrade"), ["lock", "--upgrade"]),
    (("storage", "uv", "p", "--", "tree", "--depth", "1"), ["tree", "--depth", "1"]),
    (("storage", "add", "p", "polars", "httpx>=0.27"), ["polars", "httpx>=0.27"]),
    (("storage", "remove", "p", "httpx"), ["httpx"]),
    (("storage", "sync", "p"), ["sync"]),
    (("storage", "lock", "p"), ["lock"]),
    (("storage", "upgrade", "p", "polars"), ["--upgrade-package", "polars"]),
    (("storage", "python-pin", "p", "3.12"), ["python", "pin", "3.12"]),
]


@pytest.mark.parametrize(("argv", "words"), COMMANDS)
def test_every_command_takes_json(cli, fake, argv, words):
    code, out, err = cli("--json", *argv)
    assert code == 0, (out, err)
    result = json.loads(out)
    assert result["status"] == "success" and result["operation"] == "storage." + argv[1].replace(
        "-", "_"
    )
    ran = [w for c in fake.calls for w in c.argv[1:]]
    assert all(w in ran for w in words), ran


def test_outdated_prints_its_packages_as_json(cli, fake):
    root = Path(json.loads(cli("--json", "storage", "path", "p")[1])["report"]["path"])
    venv_python(root)
    fake.writes["pip list"] = json.dumps(OUTDATED[:1]).encode()
    code, out, err = cli("--json", "storage", "outdated", "p")
    assert code == 0, err
    packages = json.loads(out)["report"]["packages"]
    assert packages == [{"name": "six", "installed": "1.16.0", "newest": "1.17.0"}]


def test_a_terminal_asks_for_the_package_to_add(cli, fake, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    asked: list[str] = []
    monkeypatch.setattr("builtins.input", lambda prompt="": asked.append(prompt) or "polars")
    code, out, err = cli("storage", "add", "p")
    assert code == 0, err
    assert asked and asked[0].startswith("packages")
    assert fake.calls[0].argv[-1] == "polars"


def test_off_a_terminal_a_missing_package_is_invalid_params(cli, fake):
    code, out, err = cli("storage", "add", "p")
    assert code == 2 and "INVALID_PARAMS" in err and not fake.calls


def test_the_shell_completes_projects_for_each_operation(cli):
    for op in ("uv", "add", "remove", "sync", "lock", "upgrade", "outdated", "python-pin"):
        code, out, err = cli("_complete", "storage", op, "")
        assert code == 0 and out.split() == ["p", "@last"], op  # a folder is no project


def test_at_last_adds_to_the_last_project_touched(cli, fake):
    """The artifacts module fills @last in a project field: `q`, made after `p` (and folder
    `f`, which is no project)."""
    assert cli("storage", "create", "q", "--kind", "project")[0] == 0
    code, out, err = cli("--json", "storage", "add", "@last", "six")
    assert code == 0, err
    assert json.loads(out)["report"]["scope"] == "q"
    add = fake.calls[0]
    assert add.argv[1] == "add" and add.cwd.name == "q" and add.argv[-1] == "six"


def test_the_help_of_each_operation_says_what_it_does(cli, capsys):
    def help_of(op: str) -> str:
        with pytest.raises(SystemExit) as e:
            main(["storage", op, "--help"])
        assert e.value.code == 0
        return " ".join(capsys.readouterr().out.split())

    assert "Run a uv command on the project" in help_of("uv")
    assert "Add packages from the index to the project" in help_of("add")
    assert "Remove packages from the project" in help_of("remove")
    assert "Make or update the project's venv" in help_of("sync")
    assert "Update the project's uv.lock" in help_of("lock")
    assert "Upgrade the packages in the project's uv.lock" in help_of("upgrade")
    assert "newer releases" in help_of("outdated")
    assert "Pin the project's Python" in help_of("python-pin")


# -- VS Code's buttons -----------------------------------------------------------------------


def test_each_button_runs_an_operation_there_is(d, project):
    tasks = json.loads((project / ".vscode/tasks.json").read_text("utf-8"))
    operations = {h.name for h in STORAGE.handlers}
    labels = []
    for task in tasks["tasks"]:
        args = task["args"]
        op = args[args.index("storage") + 1]
        assert f"storage.{op}" in operations, args
        labels.append(task["label"])
    assert labels == [f"toft: {op}" for op in template.BUTTONS]
    assert {"sync", "lock", "add", "debug"} <= set(template.BUTTONS)


def test_the_add_button_asks_for_the_package(d, project):
    tasks = json.loads((project / ".vscode/tasks.json").read_text("utf-8"))
    (add,) = [t for t in tasks["tasks"] if t["label"] == "toft: add"]
    assert add["args"][-2:] == ["p", "${input:package}"]
    (asks,) = [i for i in tasks["inputs"] if i["id"] == "package"]
    assert asks["type"] == "promptString"
    assert "polars" in asks["description"]
