"""Storage's environment operations for runtimes (`env_*`). A `FakeUv` stands in for uv
(`projects.spawn`): it records every call and answers as uv would, from a tiny index of fake
wheels. Nothing here needs the network; `tests/integration/test_env_ops.py` runs the real uv
offline."""

from __future__ import annotations

import ctypes
import dataclasses
import errno
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import tomllib
import venv
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from packaging.markers import Marker, default_environment

from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ExecutionResult, Status
from toft.core import checkout as checkout_module
from toft.core import locks
from toft.core.config import ModuleConfig
from toft.core.paths import shown_home
from toft.core.processes import kernel32
from toft.core.redact import Scrubber
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, Outcome, Request
from toft.storage import MODULE as STORAGE
from toft.storage import envdef, envhandlers, envs, envuv, procs, projects, template, wheels
from toft.storage.envdef import RuntimeDef, pin_at, pinned, read_runtime_toml, write_runtime_toml

from .conftest import DATASET, CallParams, err, ok

CHECKOUT = Path(envdef.__file__).resolve().parents[3]
STORE = "runtimes/store"
DEV = "runtimes/dev"
PYTEST = next(
    p["version"]
    for p in tomllib.loads((CHECKOUT / "uv.lock").read_text(encoding="utf-8"))["package"]
    if p["name"] == "pytest"
)

# uv's own words (uv 0.13, copied from real runs against a throwaway project)
CONFLICT = """error: Failed to add dependencies
  cause: No solution found when resolving dependencies
  cause: Because all versions of tinyb depend on tinyc==2.0 and all versions of tinya depend \
on tinyc==1.0, we can conclude that all versions of tinya and all versions of tinyb are \
incompatible.
hint: If you want to add the package regardless of the failed resolution, provide the \
`--frozen` flag to skip locking and syncing
"""
NOT_IN_STORE = """error: No solution found when resolving dependencies
  cause: Because {name} was not found in the provided package locations and you require \
{name}, we can conclude that your requirements are unsatisfiable.
"""
MISSING_WHEEL = """error: No solution found when resolving dependencies
  cause: Because pyarrow was not found in the provided package locations and toft depends \
on pyarrow, we can conclude that your project's requirements are unsatisfiable.
"""
NETWORK = """error: Request failed after 3 retries
  Caused by: Failed to fetch: `https://bob:t0ken@mirror.example/simple/requests/`
  Caused by: error sending request for url (https://bob:t0ken@mirror.example/simple/requests/)
  Caused by: client error (Connect) via http://alice:s3cret@proxy.example:8080
  Caused by: tcp connect error: also tried https://carol:hunter2@other.example/simple
"""
LONG_PATH = """error: Failed to install: pyarrow-26.0.1-cp312-cp312-win_amd64.whl \
(pyarrow==26.0.1)
  Caused by: failed to create directory \
`C:\\very\\deep\\.venv\\Lib\\site-packages\\pyarrow\\include`: \
The filename or extension is too long. (os error 206)
"""
LONG_PROGRAM = """error: Failed to query Python interpreter at `C:\\very\\deep\\python.exe`
  Caused by: failed to spawn Python child process
  Caused by: The filename or extension is too long. (os error 206)
"""
NO_VERSIONS = """error: No solution found when resolving dependencies
  cause: Because there are no versions of tzdata and toft depends on tzdata, we can conclude \
that your requirements are unsatisfiable.
"""
PIP_HASHES = """ERROR: THESE PACKAGES DO NOT MATCH THE HASHES FROM THE REQUIREMENTS FILE. If you \
have updated the package versions, please update the hashes. Otherwise, examine the package \
contents carefully; someone may have tampered with them.
    {spec} from https://files.example/{wheel}:
        Expected sha256 {expected}
             Got        {got}

"""
MARKERS = ("s3cret", "t0ken", "hunter2")


# -- a fake uv ------------------------------------------------------------------------------


def blob(name: str, version: str) -> bytes:
    return f"wheel {name} {version}".encode()


def digest(name: str, version: str) -> str:
    return hashlib.sha256(blob(name, version)).hexdigest()


def wheel_file(name: str, version: str) -> str:
    return f"{name.replace('-', '_')}-{version}-py3-none-any.whl"


def listed(find_links: Path) -> list[str]:
    """The wheels uv finds at `find_links`: the links of an index page, or a folder's files."""
    if find_links.is_dir():
        return [p.name for p in find_links.glob("*.whl")]
    if not find_links.is_file():
        return []
    return re.findall(r'href="[^"#]*/([^"/#]+\.whl)#sha256=', find_links.read_text("utf-8"))


def site_packages(root: Path) -> Path:
    """Where the packages of the venv in `root` are, on this system."""
    within = "Lib" if os.name == "nt" else "lib/python3.12"
    return root / ".venv" / within / "site-packages"


def put_in(packages: Path, dist: str, version: str) -> None:
    """Install `dist` into `packages`, unless its dist-info says that it is there."""
    info = packages / f"{dist}-{version}.dist-info"
    if info.is_dir():
        return
    (packages / dist).mkdir(parents=True, exist_ok=True)
    (packages / dist / "__init__.py").write_text("x = 1\n", encoding="utf-8")
    info.mkdir()
    listed = f"{dist}/__init__.py,sha256=x,6\n{info.name}/RECORD,,\n"
    (info / "RECORD").write_text(listed, encoding="utf-8")


@dataclasses.dataclass
class Call:
    argv: list[str]  # uv's words, without uv itself
    cwd: Path
    env: dict[str, str]
    hide: tuple[str, ...]
    keeps: str | None = None  # why it can't be cancelled

    @property
    def cmd(self) -> str:
        a = self.argv
        if a[0] == "pip":
            return f"pip {a[1]}"
        if a[0] == "tool":  # uv tool run ... pip download|wheel
            return "pip " + a[a.index("pip") + 1]
        return a[0]

    def opt(self, flag: str) -> str:
        return self.argv[self.argv.index(flag) + 1]


class FakeUv:
    """`projects.spawn` for uv: records each call and answers like uv from `index` (name ->
    version) and `pins` (the workspace lock: distribution -> the names it pins). `fail[cmd]`
    is (exit code, what uv says) instead of running; `hooks[cmd](call)` runs first."""

    def __init__(self, exe: str = "uv", real: Callable[..., int] | None = None) -> None:
        self.exe, self.real = exe, real  # anything but uv runs for real (the doctor)
        self.calls: list[Call] = []
        self.index = {"pyarrow": "26.0.1", "hatchling": "1.27.0", "requests": "2.32.3"}
        self.index |= {"editables": "0.5", "pytest": PYTEST}
        self.pins: dict[str, list[str]] = {"toft": ["pyarrow"], "toft-echo": [], "toft-db": []}
        self.fail: dict[str, tuple[int, str]] = {}
        self.tamper = False  # pip download refuses what it got: it does not match its hash
        self.network: str | None = None  # what an online pip compile says: no index reached
        self.locked: list[str] | None = None  # the wheels a runtime's lock names (None: all)
        # what a runtime's lock says of toft's own packages: name -> what it needs (None: nothing)
        self.own: dict[str, list[str]] | None = None
        self.hooks: dict[str, Callable[[Call], None]] = {}
        self.says = "uv 0.13.0 (4ecd0eff2 2026-10-09 x86_64-pc-windows-msvc)"  # its --version

    def __call__(
        self, argv, *, cwd, env, hide=(), tail=None, stdout=None, waits_for=None, show=None
    ) -> int:
        if self.real is not None and str(argv[0]) != self.exe:
            return self.real(argv, cwd=cwd, env=env, hide=hide, tail=tail, stdout=stdout)
        if list(argv[1:]) == ["--version"]:  # asked before the calls that the tests look at
            stdout.write(self.says.encode())
            return 0
        keeps = waits_for.keywords["keeps"] if waits_for else None  # `HandlerContext.waits_for`
        call = Call([str(a) for a in argv[1:]], Path(cwd), dict(env), tuple(hide), keeps)
        self.calls.append(call)
        if hook := self.hooks.get(call.cmd):
            hook(call)
        answer = getattr(self, "_" + call.cmd.replace(" ", "_"), None)
        code, said = self.fail.get(call.cmd) or (answer(call) if answer else None) or (0, "")
        scrubber = Scrubber(hide)  # as spawn shows a line
        for raw in said.splitlines(keepends=True):
            line = scrubber.scrub(raw)
            (show or sys.stderr.write)(line)
            if tail is not None:
                tail.append(line)
        return code

    def exe_changed(self) -> None:
        """Another uv is there: toft asks it its version."""
        Path(self.exe).write_bytes(Path(self.exe).read_bytes() + b"x")

    def cmds(self) -> list[str]:
        return [c.cmd for c in self.calls]

    def last(self, cmd: str) -> Call:
        return [c for c in self.calls if c.cmd == cmd][-1]

    def _export(self, c: Call) -> None:
        lines = []
        for pin in self.pins[c.opt("--package")]:  # a name, with its marker: "x ; marker"
            name, _, marker = (s.strip() for s in pin.partition(";"))
            version = self.index[name]
            spec = f"{name}=={version}" + (f" ; {marker}" if marker else "")
            lines.append(f"{spec} \\\n    --hash=sha256:{digest(name, version)}")
        Path(c.opt("-o")).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _pip_compile(self, c: Call) -> tuple[int, str] | None:
        if self.network is not None and "--offline" not in c.argv:
            return 1, self.network
        out = []
        for raw in Path(c.argv[2]).read_text(encoding="utf-8").splitlines():
            line = raw.split(";")[0].strip()
            if not line:
                continue
            name = re.split(r"[<>=!~\[ ]", line, maxsplit=1)[0].lower()
            version = line.split("==")[1].strip() if "==" in line else self.index.get(name)
            if version is None:
                return 1, NOT_IN_STORE.format(name=name)
            store = Path(c.opt("--find-links")) if "--find-links" in c.argv else None
            stored = store is not None and wheel_file(name, version) in listed(store)
            if "--offline" in c.argv and not stored:
                return 1, NOT_IN_STORE.format(name=name)
            out.append(f"{name}=={version} \\\n    --hash=sha256:{digest(name, version)}")
        Path(c.opt("-o")).write_text("\n".join(out) + "\n", encoding="utf-8")
        return None

    def _pip_download(self, c: Call) -> tuple[int, str] | None:
        """pip download: each wheel, checked against its hash as pip does (`tamper`: none
        matches, so pip exits 1 and keeps none)."""
        dest = Path(c.opt("-d"))
        dest.mkdir(parents=True, exist_ok=True)
        for raw in Path(c.opt("-r")).read_text(encoding="utf-8").splitlines():
            m = re.match(r"^([A-Za-z0-9_.-]+)==([^ ;\\]+)", raw)
            if m and self.tamper:
                got = hashlib.sha256(b"tampered").hexdigest()
                wheel, expected = wheel_file(m[1], m[2]), digest(m[1], m[2])
                return 1, PIP_HASHES.format(spec=m[0], wheel=wheel, expected=expected, got=got)
            if m:
                (dest / wheel_file(m[1], m[2])).write_bytes(blob(m[1], m[2]))
        return None

    def _install(self, c: Call) -> None:
        """add, remove and sync: lock the wheels of the store, make the venv, and put into it what
        no dist-info there names (uv goes by that alone)."""
        root = Path(c.opt("--project"))
        store = Path(c.opt("--find-links"))
        names = self.locked if self.locked is not None else listed(store)
        lock = ["version = 1", "", "[[package]]", 'name = "toft-runtime-dev"', 'version = "0"']
        lock += ['source = { virtual = "." }']
        for name in sorted(names):
            dist, version = name.split("-")[:2]
            lock += ["", "[[package]]", f'name = "{dist}"', f'version = "{version}"']
            lock += [f'source = {{ registry = "{store.as_posix()}" }}']
            lock += [f'wheels = [{{ path = "{name}" }}]']
        for dist, needs in (self.own or {}).items():
            lock += ["", "[[package]]", f'name = "{dist}"', 'version = "0.1.0"']
            lock += ['source = { editable = "x" }']
            lock += [f"dependencies = [{', '.join(f'{{ name = "{n}" }}' for n in needs)}]"]
        (root / "uv.lock").write_text("\n".join(lock) + "\n", encoding="utf-8")
        python = envdef.venv_python(root)
        python.parent.mkdir(parents=True, exist_ok=True)
        python.touch()
        dists = [tuple(name.split("-")[:2]) for name in names]
        dists += [(dist.replace("-", "_"), "0.1.0") for dist in self.own or {}]
        for dist, version in dists:
            put_in(site_packages(root), dist, version)

    _sync = _install

    def _add(self, c: Call) -> None:
        """uv add: the requirements join the project's dependencies, then it installs."""
        given = c.argv[c.argv.index("--raw") + 1 :]
        added = given[: next(i for i, w in enumerate(given) if w.startswith("-"))]
        self._dependencies(c, lambda deps: [*deps, *added])
        self._install(c)

    def _remove(self, c: Call) -> None:
        given = c.argv[1:]
        names = set(given[: next(i for i, w in enumerate(given) if w.startswith("-"))])
        self._dependencies(c, lambda deps: [s for s in deps if envdef.package_name(s) not in names])
        self._install(c)

    def _dependencies(self, c: Call, change: Callable[[list[str]], list[str]]) -> None:
        path = Path(c.opt("--project")) / "pyproject.toml"
        text = path.read_text(encoding="utf-8")
        deps = tomllib.loads(text)["project"]["dependencies"]
        head, rest = text.split("dependencies = [\n", 1)
        listed = "".join(f"    {json.dumps(s)},\n" for s in change(deps))
        path.write_text(f"{head}dependencies = [\n{listed}{rest[rest.index(']') :]}", "utf-8")


# -- fixtures and helpers -------------------------------------------------------------------


class RecordingStore:
    """A run store that keeps everything it is handed (and each run's log), to find runs
    and to look for secrets in them."""

    max_log_bytes = 1_000_000

    def __init__(self) -> None:
        self.started_runs: list[dict[str, Any]] = []
        self.seen: list[str] = []

    def started(self, run) -> None:
        self.started_runs.append(dataclasses.asdict(run))
        self.seen.append(repr(dataclasses.asdict(run)))

    def finished(self, result, *, log=None, at=None) -> None:
        self.seen.append(repr(result.to_dict()))
        self.seen.append(repr(log))

    def cancelled(self, run_id, reason, *, log=None, at=None) -> None:
        self.seen += [reason, repr(log)]


def passing(name: str, tier: str = "S1") -> ModuleSpec:
    """Module `name`, whose `call` (of `tier`) child-dispatches a storage operation and passes its
    whole result on (warnings, errors and value too), so `caller` is real."""

    class CallOp(Handler):
        module = name
        params_cls = CallParams
        safety_tier = tier

        def on_handle(self, request: Request) -> Outcome:
            p = request.params
            res = self.context.dispatch(p.op, check=False, **p.args)
            return Outcome(res.status, res.report, res.warnings, res.errors, value=res.value)

    CallOp.name = f"{name}.call"
    return ModuleSpec(name, ModuleConfig, (CallOp,))


@pytest.fixture
def uv(monkeypatch, tmp_path) -> FakeUv:
    """The uv toft finds (a stand-in, never run) and the fake that runs instead."""
    folder = tmp_path / "uv-bin"
    folder.mkdir()
    exe = folder / ("uv.exe" if os.name == "nt" else "uv")
    exe.write_bytes(b"")
    monkeypatch.setattr(projects, "find_uv", lambda: str(exe))
    fake = FakeUv(str(exe), projects.spawn)
    monkeypatch.setattr(projects, "spawn", fake)
    return fake


@pytest.fixture
def runs() -> RecordingStore:
    return RecordingStore()


@pytest.fixture
def d(home, runs, uv) -> Iterator[Dispatcher]:
    """A Dispatcher on acme with storage, artifacts, the runtimes module (a stand-in) and
    dataset (another module), keeping its runs in `runs`."""
    with Dispatcher(TenantContext.at(home, "acme"), {}, runs) as d:
        for spec in (STORAGE, ARTIFACTS, passing("runtimes"), DATASET):
            d.register(spec)
        yield d


def as_(d, who, op, **args) -> ExecutionResult:
    return d.dispatch(f"{who}.call", op=op, args=args)


def rt(d, op, **args) -> ExecutionResult:
    """`op` called by the runtimes module."""
    return as_(d, "runtimes", f"storage.{op}", **args)


def make_envs(d, *, store: bool = True) -> None:
    """What the runtimes module does first: a runtime `dev` and the store."""
    ok(rt(d, "create", scope=DEV, kind="runtime"))
    if store:
        ok(rt(d, "create", scope=STORE, kind="store"))


@pytest.fixture
def root(files) -> Path:
    return files / "runtimes" / "dev"


@pytest.fixture
def store_root(files) -> Path:
    return files / "runtimes" / "store"


def users(store_root: Path) -> dict[str, list[str]]:
    data = tomllib.loads((store_root / "store.toml").read_text(encoding="utf-8"))
    return {name: w["users"] for name, w in data["wheels"].items()}


def runtime_def(root: Path) -> RuntimeDef:
    return envdef.runtime_def(tomllib.loads((root / "runtime.toml").read_text("utf-8")), None)


def write_def(root: Path, definition: RuntimeDef) -> None:
    (root / "runtime.toml").write_text(envdef.runtime_toml_text(definition), encoding="utf-8")


PYARROW = wheel_file("pyarrow", "26.0.1")
HATCHLING = wheel_file("hatchling", "1.27.0")
EDITABLES = wheel_file("editables", "0.5")  # hatchling's editable builds ask for it
REQUESTS = wheel_file("requests", "2.32.3")

# every environment operation with valid args (the scope is a runtime, or the store)
OPS: dict[str, dict[str, Any]] = {
    "env_download": {"store": STORE, "features": ["echo"]},
    "env_add": {"scope": DEV, "features": ["echo"]},
    "env_remove": {"scope": DEV, "features": ["echo"]},
    "env_sync": {"scope": DEV},
    "env_reset": {"scope": DEV},
    "env_doctor": {"scope": DEV},
    "env_status": {"scope": DEV},
    "env_test": {"scope": DEV, "plugin": "echo"},
    "env_spawn": {"scope": DEV, "argv": ["-c", "pass"], "temp": "x" * 26},
    "env_gc_store": {"dry_run": True},
}


def fake_checkout(tmp_path: Path, monkeypatch) -> Path:
    """A checkout of toft with two plugins, echo (no extras) and db (oracle, mssql), each
    with a tests folder, and a lock that pins pytest; main runs from it."""
    ck = tmp_path / "checkout"
    (ck / "src").mkdir(parents=True)
    build = '[build-system]\nrequires = ["hatchling>=1.27,<2"]\nbuild-backend = "hatchling.build"\n'
    (ck / "pyproject.toml").write_text(
        f'[project]\nname = "toft"\nversion = "0.1.0"\n\n{build}', encoding="utf-8"
    )
    (ck / "uv.lock").write_text(
        f'version = 1\n\n[[package]]\nname = "pytest"\nversion = "{PYTEST}"\n', encoding="utf-8"
    )
    for plugin, extras in (("echo", ["run"]), ("db", ["run", "oracle", "mssql"])):
        folder = ck / "plugins" / plugin
        (folder / "tests").mkdir(parents=True)
        listed = "".join(f"{x} = []\n" for x in extras)
        (folder / "pyproject.toml").write_text(
            f'[project]\nname = "toft-{plugin}"\nversion = "0.1.0"\n\n'
            f"[project.optional-dependencies]\n{listed}\n{build}",
            encoding="utf-8",
        )
    monkeypatch.setattr(checkout_module, "checkout", lambda start=None: ck)
    return ck


# -- who may call them ------------------------------------------------------------------------


def test_env_ops_are_hidden_recorded_and_complete():
    ops = {h.name: h for h in STORAGE.handlers if h.name.startswith("storage.env_")}
    assert sorted(ops) == sorted(f"storage.{op}" for op in OPS)
    assert all(h.hidden and h.recorded for h in ops.values())
    assert envhandlers.EnvDownload.callers == ("runtimes", "storage")
    assert all(h.callers == ("runtimes",) for n, h in ops.items() if n != "storage.env_download")


def test_env_ops_are_left_out_of_the_cli(capsys):
    from toft.cli import main

    with pytest.raises(SystemExit):
        main(["storage", "--help"])
    shown = capsys.readouterr().out
    assert "storage" in shown and "env_" not in shown


@pytest.mark.parametrize("op", sorted(OPS))
def test_env_ops_refused_for_other_callers(d, uv, root, op):
    make_envs(d)
    for res in (
        d.dispatch(f"storage.{op}", **OPS[op]),  # the user, at the top level
        as_(d, "dataset", f"storage.{op}", **OPS[op]),  # another module
    ):
        e = err(res, "SCOPE_OWNED")
        assert "toft runtimes" in e.hint
    assert uv.calls == []
    assert list(root.iterdir()) == []


@pytest.mark.parametrize("kind", ["project", "folder"])
def test_env_ops_refuse_a_project_or_folder(d, uv, kind):
    make_envs(d)
    ok(d.dispatch("storage.create", scope="work", kind=kind))
    for op, args in OPS.items():
        if op in ("env_download", "env_gc_store"):  # they take the store, not a runtime
            continue
        e = err(rt(d, op, **{**args, "scope": "work"}), "NOT_A_RUNTIME")
        assert f"work is a {kind}" in e.message and "toft runtimes create" in e.hint
    # the store takes downloads only, and env_download takes only the store
    err(rt(d, "env_add", scope=STORE, features=["echo"]), "NOT_A_RUNTIME")
    e = err(rt(d, "env_download", store=DEV, features=["echo"]), "NOT_A_RUNTIME")
    assert STORE in e.message
    err(rt(d, "env_download", store="work", features=["echo"]), "NOT_A_RUNTIME")
    e = err(rt(d, "env_download", store=STORE, features=["echo"], runtime="work"), "NOT_A_RUNTIME")
    assert "work" in e.message
    assert uv.calls == []


def test_each_env_op_is_recorded_in_run_history(d, runs, monkeypatch):
    monkeypatch.setattr(envs, "venv_python", lambda root: Path(sys.executable))
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    temp = ok(rt(d, "temp_create", purpose="a call", session=d.session_id))["scope"]
    for op, args in OPS.items():
        res = rt(d, op, **{**args, "temp": temp} if op == "env_spawn" else args)
        if op == "env_spawn":
            res.value.communicate(timeout=60)
    recorded = {r["operation"] for r in runs.started_runs}
    assert {f"storage.{op}" for op in OPS} <= recorded
    spawned = next(r for r in runs.started_runs if r["operation"] == "storage.env_spawn")
    assert spawned["caller"] == "runtimes"


def test_store_must_exist(d, uv):
    make_envs(d, store=False)
    e = err(rt(d, "env_add", scope=DEV, features=["echo"]), "STORE_NOT_FOUND")
    assert "toft runtimes create" in e.hint
    assert uv.calls == []


def test_missing_uv_is_not_installed(d, uv, monkeypatch):
    make_envs(d)
    monkeypatch.setattr(projects, "find_uv", lambda: None)
    e = err(rt(d, "env_add", scope=DEV, features=["echo"]), "NOT_INSTALLED")
    assert "uv" in e.hint


# -- runtime.toml and the generated project ---------------------------------------------------


def test_runtime_toml_round_trips(tmp_path):
    from toft.core.scoped_paths import ScopedPath

    folder = tmp_path / "rt"
    folder.mkdir()
    path = ScopedPath(scope=DEV, folder=folder, relative="runtime.toml", writable=True)
    full = RuntimeDef(
        features=("db[mssql,oracle]", "echo"),
        packages=('requests>=2 ; sys_platform == "win32"', "polars==1.2"),
        expires_after_days=7,
        built_at="2026-12-18T10:00:00+00:00",
        python="3.12",
        source=str(tmp_path / 'a "quoted" checkout'),
        plugin_hashes={"db": "a" * 64, "echo": "b" * 64},
    )
    write_runtime_toml(path, full)
    assert read_runtime_toml(path) == full
    write_runtime_toml(path, RuntimeDef())
    assert read_runtime_toml(path) == RuntimeDef()
    assert "expires_after_days" not in path.read_text()  # none: never written
    path.unlink()
    assert read_runtime_toml(path) == RuntimeDef()  # nothing installed yet


@pytest.mark.parametrize(
    "text",
    ["features = 'echo'\n", "expires_after_days = -1\n", "expires_after_days = true\n",
     "[plugin_hashes]\necho = 1\n", "not toml at all ===\n", "built_at = 3\n"],
)  # fmt: skip
def test_a_broken_runtime_toml_is_bad_runtime_toml(d, uv, root, text):
    make_envs(d)
    (root / "runtime.toml").write_text(text, encoding="utf-8")
    e = err(rt(d, "env_status", scope=DEV), "BAD_RUNTIME_TOML")
    assert "toft runtimes" in e.hint


# python_version is the start of python_full_version, and uv reads it as one
@pytest.mark.parametrize("variable", sorted(set(default_environment()) - {"python_version"}))
def test_a_runtime_locks_for_this_python_and_system_whatever_a_marker_asks(variable):
    """What the system's marker leaves open uv solves for as well, and the store has nothing
    for it (tests/integration/test_env_ops.py shows it with the real uv)."""
    system = Marker(envdef.this_system())
    assert system.evaluate() and not system.evaluate({variable: "0"})


def test_env_add_writes_the_project_from_the_checkout(d, uv, root):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["dependencies"] == ["toft", "toft-echo[run]"]  # no main extras
    assert project["project"]["name"] == "toft-runtime-dev"
    tool = project["tool"]["uv"]
    assert tool["package"] is False
    assert tool["environments"] == [envdef.this_system()]  # locked for this system only
    assert f"sys_platform == {sys.platform!r}" in tool["environments"][0]
    assert tool["sources"]["toft"] == {"path": CHECKOUT.as_posix(), "editable": True}
    assert tool["sources"]["toft-echo"] == {
        "path": (CHECKOUT / "plugins" / "echo").as_posix(),
        "editable": True,
    }
    assert "pyarrow==26.0.1" in tool["constraint-dependencies"]
    defined = runtime_def(root)
    assert defined.features == ("echo",) and defined.packages == ()
    assert defined.source == str(CHECKOUT) and defined.python == "3.12"
    echo_hash = hashlib.sha256((CHECKOUT / "plugins/echo/pyproject.toml").read_bytes()).hexdigest()
    assert dict(defined.plugin_hashes) == {"echo": echo_hash}
    assert defined.built_at is not None


def test_main_outside_a_checkout_is_not_a_checkout(d, uv, monkeypatch):
    make_envs(d)
    monkeypatch.setattr(checkout_module, "checkout", lambda start=None: None)
    e = err(rt(d, "env_add", scope=DEV, features=["echo"]), "NOT_A_CHECKOUT")
    assert "uv run toft" in e.hint
    assert uv.calls == []


# -- env_add ------------------------------------------------------------------------------------


def test_env_add_runs_offline_from_the_store(d, uv, root, store_root, monkeypatch):
    monkeypatch.setenv("TOFT_SECRET_THING", "x")
    uv.own = {"toft-echo": []}  # as uv locks and installs what it is asked to add
    make_envs(d)
    got = ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    assert got["features"] == ["echo"] and got["added"] == ["echo"]
    add = uv.last("add")
    assert {"--offline", "--no-index", "--find-links"} <= set(add.argv)
    assert add.opt("--find-links") == str(store_root / "index.html")
    assert add.opt("--project") == str(root) and add.cwd == root
    assert "toft-echo[run]" in add.argv and "--raw" in add.argv
    assert add.opt("--python") == sys.executable and "--no-python-downloads" in add.argv
    # nothing is left to add: no uv call at all
    before = len(uv.calls)
    again = ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    assert again["added"] == [] and len(uv.calls) == before


def test_every_uv_run_reads_no_config_and_uses_the_stores_cache(
    d, uv, home, store_root, monkeypatch, tmp_path
):
    """A user's own uv.toml and pip.conf would move a runtime away from the lock: every uv
    run sets UV_NO_CONFIG=1, and the pip a download runs reads no config file either."""
    user = hostile_user_config(tmp_path, monkeypatch)
    monkeypatch.setenv("TOFT_SECRET_THING", "x")
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"], packages=["requests"]))
    assert {"export", "pip compile", "pip download", "add"} <= set(uv.cmds())
    for call in uv.calls:
        assert call.env["UV_NO_CONFIG"] == "1"
        assert call.env["UV_CACHE_DIR"] == str(store_root / ".uv-cache")
        assert not any(k.upper().startswith("TOFT_") for k in call.env)
        assert os.path.samefile(call.env["TEMP"], home / "tenants/acme/temp/envs")
        assert call.env["TMP"] == call.env["TMPDIR"] == call.env["TEMP"]
        # the config folders point at the planted files, which nothing reads
        assert call.env.get("APPDATA", str(user)).startswith(str(user))
    pip = uv.last("pip download")
    assert pip.env["PIP_CONFIG_FILE"] == os.devnull
    assert pip.env["PIP_NO_INPUT"] == "1"


@pytest.mark.parametrize(
    "given, index_url, extra",
    [
        # a named index only: pip searches it with its login, as well as PyPI (uv's default)
        (
            {"UV_INDEX": "corp-mirror=https://pkgs.example/simple"},
            None,
            "https://dave:pw%40x@pkgs.example/simple",
        ),
        # the default index too, and an unnamed entry and an extra index
        (
            {
                "UV_DEFAULT_INDEX": "https://main.example/simple",
                "UV_INDEX": "https://plain.example/simple corp-mirror=https://pkgs.example/simple",
                "UV_EXTRA_INDEX_URL": "https://extra.example/simple",
            },
            "https://main.example/simple",
            "https://plain.example/simple https://dave:pw%40x@pkgs.example/simple "
            "https://extra.example/simple",
        ),
    ],
)
def test_pip_gets_the_indexes_uv_gets_with_their_logins(monkeypatch, given, index_url, extra):
    for name in ("UV_INDEX_URL", "UV_DEFAULT_INDEX", "UV_EXTRA_INDEX_URL", "UV_INDEX"):
        monkeypatch.delenv(name, raising=False)
    for name, value in given.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("UV_INDEX_CORP_MIRROR_USERNAME", "dave")
    monkeypatch.setenv("UV_INDEX_CORP_MIRROR_PASSWORD", "pw@x")
    got = envuv.pip_variables({}, True)
    assert got.get("PIP_INDEX_URL") == index_url
    assert got["PIP_EXTRA_INDEX_URL"] == extra
    assert "PIP_EXTRA_INDEX_URL" not in envuv.pip_variables({}, False)  # offline: none


def test_a_named_indexs_login_reaches_pip_only_through_its_variables(d, uv, runs, monkeypatch):
    monkeypatch.delenv("UV_INDEX_URL", raising=False)
    monkeypatch.setenv("UV_INDEX", "other=https://pkgs.example/simple")
    monkeypatch.setenv("UV_INDEX_OTHER_USERNAME", "dave")
    monkeypatch.setenv("UV_INDEX_OTHER_PASSWORD", "hunter2")
    make_envs(d)
    res = rt(d, "env_download", store=STORE, features=["echo"])
    ok(res)
    pip = uv.last("pip download")
    assert pip.env["PIP_EXTRA_INDEX_URL"] == "https://dave:hunter2@pkgs.example/simple"
    assert not any("hunter2" in word for call in uv.calls for word in call.argv)
    assert "hunter2" in pip.hide
    assert "hunter2" not in repr(res.to_dict()) + "".join(runs.seen)


def hostile_user_config(tmp_path: Path, monkeypatch) -> Path:
    """A uv.toml and a pip.conf where uv and pip look for the user's own (Windows:
    %APPDATA%; elsewhere: ~/.config and XDG_CONFIG_HOME), each pointed at a temp folder,
    never the real one. Returns that folder."""
    user = tmp_path / "user"
    for folder in ("appdata", "home/.config", "xdg"):
        (user / folder / "uv").mkdir(parents=True)
        (user / folder / "uv" / "uv.toml").write_text("no-binary = true\n", encoding="utf-8")
        (user / folder / "pip").mkdir()
        for name in ("pip.conf", "pip.ini"):
            (user / folder / "pip" / name).write_text(
                "[global]\nindex-url = http://127.0.0.1:9/simple\n", encoding="utf-8"
            )
    monkeypatch.setenv("APPDATA", str(user / "appdata"))
    monkeypatch.setenv("HOME", str(user / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(user / "xdg"))
    return user


def test_env_add_fetches_what_is_missing_first_as_a_child(d, uv, runs, store_root):
    make_envs(d)
    got = ok(rt(d, "env_add", scope=DEV, features=["echo"], packages=["requests"]))
    cmds = uv.cmds()
    assert cmds.index("export") < cmds.index("pip download") < cmds.index("add")
    add_run = next(r for r in runs.started_runs if r["operation"] == "storage.env_add")
    fetch = next(r for r in runs.started_runs if r["operation"] == "storage.env_download")
    assert fetch["parent_run_id"] == add_run["run_id"] and fetch["caller"] == "storage"
    assert got["fetched"] == 4  # pyarrow, requests and the build backend's two
    stored = sorted(p.name for p in (store_root / "wheels").iterdir())
    assert stored == sorted([PYARROW, REQUESTS, HATCHLING, EDITABLES])
    assert all(DEV in u for u in users(store_root).values())
    assert not list((store_root / ".staging").iterdir())
    assert "requests" in uv.last("add").argv


def test_expires_after_days_sets_clears_or_keeps(d, uv, root):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"], expires_after_days=7))
    assert runtime_def(root).expires_after_days == 7
    ok(rt(d, "env_add", scope=DEV))  # None keeps it
    assert runtime_def(root).expires_after_days == 7
    got = ok(rt(d, "env_add", scope=DEV, expires_after_days=0))  # 0 clears it
    assert got["expires_after_days"] is None and runtime_def(root).expires_after_days is None
    assert "expires_after_days" not in (root / "runtime.toml").read_text(encoding="utf-8")


def test_a_negative_expiry_is_invalid_params(d, uv, root):
    make_envs(d)
    e = err(rt(d, "env_add", scope=DEV, features=["echo"], expires_after_days=-1), "INVALID_PARAMS")
    assert "0 clears" in e.hint
    assert uv.calls == [] and list(root.iterdir()) == []


@pytest.mark.parametrize(
    "spec",
    ["./wheels/x.whl", "https://u:t0ken@host/x.whl", "--index-url=http://x", "-e .",
     "git+https://host/repo", "${PKG}", "C:\\x.whl", "toft-echo"],
)  # fmt: skip
@pytest.mark.parametrize("op", ["env_add", "env_remove", "env_download"])
def test_a_package_that_is_no_plain_requirement_is_invalid_params(d, uv, runs, op, spec):
    make_envs(d)
    where = {"store": STORE} if op == "env_download" else {"scope": DEV}
    e = err(rt(d, op, **where, packages=["polars", spec]), "INVALID_PARAMS")
    assert "package #2" in e.message and spec not in e.message
    assert uv.calls == []
    assert "t0ken" not in "".join(runs.seen)


@pytest.mark.parametrize("feature", ["db[", "../echo", "-e", "echo[oracle]x"])
def test_a_feature_that_is_no_feature_is_invalid_params(d, uv, feature):
    make_envs(d)
    e = err(rt(d, "env_add", scope=DEV, features=[feature]), "INVALID_PARAMS")
    assert "db[oracle]" in e.hint


def test_an_unknown_feature_names_the_close_one(d, uv):
    make_envs(d)
    e = err(rt(d, "env_add", scope=DEV, features=["ehco"]), "FEATURE_UNKNOWN")
    assert "Did you mean echo?" in e.hint
    e = err(rt(d, "env_add", scope=DEV, features=["echo[oracle]"]), "FEATURE_UNKNOWN")
    assert "oracle" in e.message and "run" in e.hint
    assert uv.calls == []


def test_extras_of_one_plugin_merge(d, uv, root, tmp_path, monkeypatch):
    fake_checkout(tmp_path, monkeypatch)
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["db[oracle]"]))
    got = ok(rt(d, "env_add", scope=DEV, features=["db[mssql]", "echo"]))
    assert got["features"] == ["db[mssql,oracle]", "echo"]
    assert got["added"] == ["db[mssql,oracle]", "echo"]
    assert "toft-db[run,mssql,oracle]" in uv.last("add").argv
    assert runtime_def(root).features == ("db[mssql,oracle]", "echo")


# -- env_download -------------------------------------------------------------------------------


def test_env_download_resolves_against_the_lock_with_hashes(d, uv, store_root):
    make_envs(d)
    got = ok(rt(d, "env_download", store=STORE, features=["echo"], runtime=DEV))
    export = [c for c in uv.calls if c.cmd == "export"]
    assert [c.opt("--package") for c in export] == ["toft", "toft-echo"]
    assert all("--frozen" in c.argv and c.cwd == CHECKOUT for c in export)
    assert export[1].opt("--extra") == "run"
    compile_ = [c for c in uv.calls if c.cmd == "pip compile"]
    assert all("--generate-hashes" in c.argv for c in compile_)
    assert got["pins"] == ["pyarrow==26.0.1"]
    assert got["build_wheels"] == sorted([EDITABLES, HATCHLING])  # the build backend's too
    assert got["fetched"] == 3 and got["present"] == 0
    assert got["unused"] == []  # dev uses every one of them
    data = tomllib.loads((store_root / "store.toml").read_text(encoding="utf-8"))
    pyarrow = data["wheels"][PYARROW]
    assert pyarrow["sha256"] == digest("pyarrow", "26.0.1") and pyarrow["users"] == [DEV]
    assert "fetched_at" in pyarrow and data["wheels"][HATCHLING]["build"] is True


def test_env_download_downloads_only_what_the_store_lacks(d, uv, store_root):
    make_envs(d)
    got = ok(rt(d, "env_download", store=STORE, features=["echo"]))
    assert len(got["unused"]) == 3 and PYARROW in got["unused"]  # no runtime uses them yet
    first = (store_root / "wheels" / PYARROW).stat().st_mtime_ns
    asked: list[str] = []
    uv.hooks["pip download"] = lambda c: asked.append(Path(c.opt("-r")).read_text("utf-8"))
    got = ok(rt(d, "env_download", store=STORE, features=["echo"], packages=["requests"]))
    assert got["downloaded"] == [REQUESTS] and got["present"] == 3
    (only,) = asked
    assert "requests==2.32.3" in only and "pyarrow" not in only and "hatchling" not in only
    assert (store_root / "wheels" / PYARROW).stat().st_mtime_ns == first
    again = ok(rt(d, "env_download", store=STORE, features=["echo"], packages=["requests"]))
    assert again["fetched"] == 0 and len(asked) == 1


def test_env_download_resolves_from_the_store_first_unless_refresh(d, uv):
    make_envs(d)
    ok(rt(d, "env_download", store=STORE, features=["echo"]))
    calls = len(uv.calls)
    ok(rt(d, "env_download", store=STORE, features=["echo"]))  # all in the store: offline
    compiled = [c for c in uv.calls[calls:] if c.cmd == "pip compile"]
    assert compiled and all("--offline" in c.argv for c in compiled)
    calls = len(uv.calls)
    ok(rt(d, "env_download", store=STORE, features=["echo"], refresh=True))
    first = next(c for c in uv.calls[calls:] if c.cmd == "pip compile")
    assert "--offline" not in first.argv  # the index first, for newer releases


def test_a_first_download_shows_no_error_of_the_try_from_the_store(d, uv, capsys):
    """The store lacks what is downloaded for the first time: that is why the index is asked."""
    make_envs(d)
    ok(rt(d, "env_download", store=STORE, features=["echo"]))
    asked = [("--offline" in c.argv) for c in uv.calls if c.cmd == "pip compile"]
    assert asked[:2] == [True, False]
    assert "No solution found" not in capsys.readouterr().err
    uv.network = NETWORK
    e = err(rt(d, "env_download", store=STORE, packages=["requests"]), "PACKAGES_UNAVAILABLE")
    assert "requests" in e.message  # what the store lacks, which was not shown
    assert "Request failed after 3 retries" in capsys.readouterr().err  # the index's words are


def test_who_asks_for_a_program_s_words_has_them_and_not_the_terminal(tmp_path, capsys):
    said: list[str] = []
    argv = [sys.executable, "-c", "import sys; print('one'); print('two', file=sys.stderr)"]
    env = dict(os.environ)
    assert projects.spawn(argv, cwd=tmp_path, env=env, show=said.append) == 0
    assert sorted(line.strip() for line in said) == ["one", "two"]
    assert capsys.readouterr().err == ""
    projects.spawn(argv, cwd=tmp_path, env=env)
    assert "two" in capsys.readouterr().err


def test_a_download_pip_refuses_for_its_hash_is_hash_mismatch(d, uv, store_root):
    make_envs(d)
    uv.tamper = True
    e = err(rt(d, "env_download", store=STORE, features=["echo"]), "HASH_MISMATCH")
    assert "HTTPS_PROXY" in e.hint and "toft runtimes download echo" in e.hint
    assert "pip wheel" not in uv.cmds()  # a refused download is never built from source
    assert not list((store_root / "wheels").iterdir())
    assert not (store_root / "store.toml").exists()


def test_a_downloaded_wheel_that_does_not_match_its_hash_is_never_kept(tmp_path):
    req = wheels.Requirement("pyarrow", "pyarrow==26.0.1", "26.0.1", (digest("pyarrow", "26.0.1"),))
    (tmp_path / PYARROW).write_bytes(b"tampered")
    with pytest.raises(wheels.HandlerError) as caught:
        wheels.verify(tmp_path, [req], set(), ["echo"])
    assert caught.value.code == "HASH_MISMATCH" and PYARROW in caught.value.message


def changed(path: Path) -> None:
    """Other bytes of the same size in `path`: what a size check can't see."""
    data = path.read_bytes()
    path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))


def files_in(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }


@pytest.mark.parametrize(
    "op, args",
    [
        ("env_sync", {}),
        ("env_reset", {}),
        ("env_add", {"packages": ["requests"]}),
        ("env_remove", {"features": ["echo"]}),
        ("env_test", {"plugin": "echo"}),
    ],
)
def test_a_wheel_changed_in_the_store_is_never_installed(d, uv, root, store_root, op, args):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    ok(rt(d, "env_download", store=STORE, packages=["requests", f"pytest=={PYTEST}"]))
    before = files_in(root)
    changed(store_root / "wheels" / PYARROW)
    calls = len(uv.calls)
    e = err(rt(d, op, scope=DEV, **args), "HASH_MISMATCH")
    assert PYARROW in e.message and "nothing was installed" in e.message
    assert "toft runtimes download" in e.hint
    assert not {"add", "remove", "sync", "run"} & set(uv.cmds()[calls:])
    assert files_in(root) == before


def test_installs_find_wheels_only_in_the_stores_index_with_their_hashes(d, uv, store_root):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    stray = store_root / "wheels" / wheel_file("stray", "1.0")
    stray.write_bytes(b"nobody recorded it")
    ok(rt(d, "env_sync", scope=DEV))
    index = store_root / "index.html"
    assert uv.last("sync").opt("--find-links") == str(index)
    text = index.read_text(encoding="utf-8")
    assert f'href="wheels/{PYARROW}#sha256={digest("pyarrow", "26.0.1")}"' in text
    assert sorted(listed(index)) == sorted([PYARROW, HATCHLING, EDITABLES])  # no stray


def test_a_busy_store_is_store_busy(d, uv, store_root, monkeypatch):
    make_envs(d)
    monkeypatch.setattr(wheels, "STORE_WAIT", 0.2)
    held = locks.try_lock(store_root / ".store.lock")
    try:
        e = err(rt(d, "env_download", store=STORE, features=["echo"]), "STORE_BUSY")
    finally:
        locks.unlock(held)
    assert "Wait" in e.hint
    assert "pip download" not in uv.cmds()


def test_a_store_held_after_an_install_warns_store_users_stale(d, uv, store_root, monkeypatch):
    make_envs(d)
    ok(rt(d, "env_download", store=STORE, features=["echo"]))
    monkeypatch.setattr(wheels, "STORE_WAIT", 0.2)
    held: list[Any] = []

    def hold(call):  # another process takes the store as uv installs
        held.append(locks.try_lock(store_root / ".store.lock"))

    uv.hooks["add"] = hold
    try:
        res = rt(d, "env_add", scope=DEV, features=["echo"])
    finally:
        locks.unlock(held[0])
    assert res.status is Status.SUCCESS
    assert [w.code for w in res.warnings] == ["STORE_USERS_STALE"]
    assert "toft process" in res.warnings[0].message


def test_a_broken_store_toml_is_bad_store_toml(d, uv, store_root):
    make_envs(d)
    (store_root / "store.toml").write_text("[wheels\n", encoding="utf-8")
    e = err(rt(d, "env_download", store=STORE, features=["echo"]), "BAD_STORE_TOML")
    assert "toft runtimes download" in e.hint


def test_store_users_follow_the_lock(d, uv, store_root):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"], packages=["requests"]))
    assert users(store_root)[REQUESTS] == [DEV]
    uv.locked = [PYARROW]  # requests is gone from the lock
    ok(rt(d, "env_remove", scope=DEV, packages=["requests"]))
    got = users(store_root)
    assert got[REQUESTS] == [] and got[PYARROW] == [DEV]
    assert got[HATCHLING] == [DEV]  # a remove fetches nothing: it keeps the build wheels


def test_wheel_names_never_hold_a_path():
    assert wheels.wheel_key("pyarrow-26.0.1-py3-none-any.whl") == ("pyarrow", "26.0.1")
    for name in ("../x-1-py3-none-any.whl", "a\\b-1-py3-none-any.whl", "C:x-1-py3-none-any.whl"):
        assert wheels.wheel_key(name) is None


# -- what a failure means ---------------------------------------------------------------------


@pytest.mark.parametrize("spec", ["pkgz==1.0", "pkgz>=1"])
def test_a_package_neither_the_store_nor_the_index_gives_is_named(d, uv, spec):
    """The store's answer names the package, the index's says why it gave nothing; the hint's
    command fetches a package added by hand too."""
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    uv.network = NETWORK
    e = err(rt(d, "env_add", scope=DEV, packages=[spec]), "PACKAGES_UNAVAILABLE")
    assert "pkgz was not found" in e.message and "Request failed after 3 retries" in e.message
    assert f'toft runtimes download echo --package "{spec}"' in e.hint


@pytest.mark.parametrize("cmd", ["add", "pip compile"])
def test_a_resolution_conflict_is_env_conflict(d, uv, root, cmd):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV))  # toft only
    before = (root / "pyproject.toml").read_bytes()
    uv.fail[cmd] = (1, CONFLICT)
    e = err(rt(d, "env_add", scope=DEV, features=["echo"]), "ENV_CONFLICT")
    assert "echo" in e.message and "tinyb" in e.message
    assert "runtimes create" in e.hint
    assert runtime_def(root).features == ()
    assert (root / "pyproject.toml").read_bytes() == before


@pytest.mark.parametrize(
    ("cmd", "text"),
    [("pip compile", NETWORK), ("add", MISSING_WHEEL), ("pip download", NETWORK),
     ("sync", NO_VERSIONS)],
)  # fmt: skip
def test_no_network_or_a_missing_wheel_is_packages_unavailable(d, uv, root, cmd, text):
    make_envs(d)
    if cmd == "sync":
        ok(rt(d, "env_add", scope=DEV, features=["echo"]))
        (root / ".venv").rename(root / "gone")  # its venv is gone: the next add syncs
    uv.fail[cmd] = (1, text)
    e = err(rt(d, "env_add", scope=DEV, features=["echo"]), "PACKAGES_UNAVAILABLE")
    assert "toft runtimes download echo" in e.hint
    for variable in ("HTTPS_PROXY", "UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_INDEX"):
        assert variable in e.hint
    assert not any(m in e.message for m in MARKERS)


@pytest.mark.parametrize("how", ["uv says so", "uv can't start Python", "uv can't start"])
def test_a_path_too_long_is_path_too_long(d, uv, how, monkeypatch):
    """Windows starts no program whose own path is too long, whatever its setting says of files:
    long paths may be on already, and the way out is a shorter home alone."""
    make_envs(d)
    if how == "uv can't start":
        too_long = OSError(errno.ENAMETOOLONG, "File name too long")
        uv.hooks["add"] = lambda call: (_ for _ in ()).throw(too_long)
    else:
        uv.fail["add"] = (1, LONG_PATH if how == "uv says so" else LONG_PROGRAM)
    e = err(rt(d, "env_add", scope=DEV, features=["echo"]), "PATH_TOO_LONG")
    assert "TOFT_HOME" in e.hint and ("LongPathsEnabled" in e.hint) is (how == "uv says so")


# -- env_remove and env_sync ------------------------------------------------------------------


def test_env_remove_removes_a_feature(d, uv, root):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"], packages=["requests"]))
    got = ok(rt(d, "env_remove", scope=DEV, features=["echo"], packages=["requests"]))
    assert got["removed"] == ["echo", "requests"] and got["rebuilt"] is False
    assert uv.last("remove").argv[:3] == ["remove", "toft-echo", "requests"]
    assert runtime_def(root).features == () and runtime_def(root).packages == ()


def test_env_remove_of_some_extras_rewrites_and_syncs(d, uv, root, tmp_path, monkeypatch):
    fake_checkout(tmp_path, monkeypatch)
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["db[oracle,mssql]"]))
    calls = len(uv.calls)
    got = ok(rt(d, "env_remove", scope=DEV, features=["db[mssql]"]))
    assert got["features"] == ["db[oracle]"] and got["rebuilt"] is True
    assert "remove" not in uv.cmds()[calls:] and uv.cmds()[-1] == "sync"
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["dependencies"] == ["toft", "toft-db[run,oracle]"]


def test_env_remove_of_every_extra_named_keeps_the_plugin(d, uv, root, tmp_path, monkeypatch):
    """`db[oracle]` names extras: removing them keeps db itself; `db` removes the plugin."""
    fake_checkout(tmp_path, monkeypatch)
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["db[oracle]", "echo"]))
    got = ok(rt(d, "env_remove", scope=DEV, features=["db[oracle]"]))
    assert got["features"] == ["db", "echo"] and got["removed"] == ["db[oracle]"]
    assert got["rebuilt"] is True and runtime_def(root).features == ("db", "echo")
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert "toft-db[run]" in project["project"]["dependencies"]
    got = ok(rt(d, "env_remove", scope=DEV, features=["db"]))
    assert got["features"] == ["echo"] and uv.last("remove").argv[1] == "toft-db"


def test_env_remove_of_what_is_not_there_is_not_in_runtime(d, uv):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    e = err(rt(d, "env_remove", scope=DEV, packages=["requests"]), "NOT_IN_RUNTIME")
    assert "echo" in e.hint
    err(rt(d, "env_remove", scope=DEV), "INVALID_PARAMS")


def test_env_sync_rebuilds_from_runtime_toml(d, uv, root):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    calls = len(uv.calls)
    got = ok(rt(d, "env_sync", scope=DEV))
    assert got == {"scope": DEV, "features": ["echo"], "fetched": 0}
    assert uv.cmds()[calls:][-1] == "sync"
    sync = uv.last("sync")
    assert "--offline" in sync.argv and sync.opt("--project") == str(root)


# -- env_reset --------------------------------------------------------------------------------


def test_env_reset_keeps_only_runtime_toml(d, uv, root):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    (root / "left-behind.txt").write_text("x", encoding="utf-8")
    dry = ok(rt(d, "env_reset", scope=DEV, dry_run=True))
    assert dry["would_delete"] == [".venv", "left-behind.txt", "pyproject.toml", "uv.lock"]
    assert (root / "left-behind.txt").exists()
    first = runtime_def(root).built_at
    got = ok(rt(d, "env_reset", scope=DEV))
    assert got["deleted"] == dry["would_delete"]
    assert not (root / "left-behind.txt").exists()
    assert sorted(p.name for p in root.iterdir()) == [
        ".venv", "pyproject.toml", "runtime.toml", "uv.lock"
    ]  # fmt: skip
    assert runtime_def(root).features == ("echo",)
    assert runtime_def(root).built_at >= first
    fetch = [c for c in uv.calls if c.cmd == "pip compile"][-2]
    assert "--offline" not in fetch.argv  # a rebuild asks the index first


def test_what_changes_a_runtime_goes_on_to_its_end(d, uv, root):
    """Ended halfway, it would leave a broken runtime: its fetch does not change it, but the next
    step does. What only fills the store, or looks, can be cancelled."""
    make_envs(d)
    for op in ("env_add", "env_sync", "env_reset", "env_remove", "env_download"):
        uv.calls.clear()
        ok(rt(d, op, **OPS[op]))
        goes_on = op != "env_download"
        assert uv.calls and {c.keeps is not None for c in uv.calls} == {goes_on}, op


def test_env_reset_deletes_nothing_when_the_fetch_fails(d, uv, root):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    before = sorted(p.name for p in root.iterdir())
    uv.fail["pip compile"] = (1, NETWORK)
    err(rt(d, "env_reset", scope=DEV), "PACKAGES_UNAVAILABLE")
    assert sorted(p.name for p in root.iterdir()) == before


def test_env_reset_checks_runtime_toml_first(d, uv, root):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    before = sorted(p.name for p in root.iterdir())
    calls = len(uv.calls)
    write_def(root, dataclasses.replace(runtime_def(root), packages=("https://h/x.whl",)))
    err(rt(d, "env_reset", scope=DEV), "BAD_RUNTIME_TOML")
    write_def(root, dataclasses.replace(runtime_def(root), packages=(), features=("no feature",)))
    err(rt(d, "env_reset", scope=DEV), "INVALID_PARAMS")
    assert sorted(p.name for p in root.iterdir()) == before and len(uv.calls) == calls


@pytest.mark.parametrize(("winerror", "code"), [(32, "RESOURCE_BUSY"), (None, "RESET_FAILED")])
def test_env_reset_that_cant_delete_says_why(d, uv, root, monkeypatch, winerror, code):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    real = envs.remove_tree

    def stuck(holder, name, *args):
        if name == ".venv":
            exc = PermissionError(errno.EACCES, "held") if winerror else OSError(errno.EIO, "io")
            if winerror:
                exc.winerror = winerror
            raise exc
        real(holder, name, *args)

    monkeypatch.setattr(envs, "remove_tree", stuck)
    e = err(rt(d, "env_reset", scope=DEV), code)
    assert "toft runtimes reset dev" in e.hint and "half-deleted" in e.message
    if code == "RESOURCE_BUSY":
        assert "Close the session" in e.hint


# -- stale runtimes ---------------------------------------------------------------------------

ECHO_TOML = "plugins/echo/pyproject.toml"


def built_elsewhere(root: Path, how: str) -> None:
    """Make runtime dev's definition say it was built from another checkout, with another
    echo pyproject.toml, or with other versions of uv.lock."""
    old = runtime_def(root)
    if how == "source":
        drifted = dataclasses.replace(old, source=str(Path("/elsewhere/toft").resolve()))
    elif how == "uv.lock":
        drifted = dataclasses.replace(old, lock_file="0" * 64, lock_pins="0" * 64)
    else:
        drifted = dataclasses.replace(old, plugin_hashes={"echo": "0" * 64})
    write_def(root, drifted)


@pytest.mark.parametrize("how", ["source", "plugin_hashes", "uv.lock"])
def test_env_remove_rebuilds_a_stale_runtime(d, uv, root, how):
    """`uv remove` keeps the old project (the other checkout's paths and pins), so a runtime
    that no longer matches the checkout is rebuilt instead."""
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"], packages=["requests"]))
    built_elsewhere(root, how)
    calls = len(uv.calls)
    got = ok(rt(d, "env_remove", scope=DEV, packages=["requests"]))
    assert got["rebuilt"] is True
    assert "remove" not in uv.cmds()[calls:] and uv.cmds()[-1] == "sync"
    now = runtime_def(root)
    assert (
        now.source == str(CHECKOUT)
        and now.packages == ()
        and envdef.drift(now, CHECKOUT, None) == {}
    )
    assert now.plugin_hashes["echo"] == wheels.sha256_file(CHECKOUT / ECHO_TOML)


def test_a_runtime_that_kept_no_versions_goes_by_its_own_lock(d, uv, root):
    """One built before toft kept them. The checkout's lock stands for its own here."""
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"], packages=["requests"]))
    write_def(root, dataclasses.replace(runtime_def(root), lock_file="", lock_pins=""))
    versions = (CHECKOUT / "uv.lock").read_text(encoding="utf-8")
    own = root / "uv.lock"
    own.write_text(versions, encoding="utf-8")
    assert ok(rt(d, "env_status", scope=DEV))["stale"] == {}
    calls = len(uv.calls)
    assert ok(rt(d, "env_remove", scope=DEV, packages=["requests"]))["rebuilt"] is False
    assert uv.cmds()[calls:] == ["remove"] and runtime_def(root).lock_pins
    write_def(root, dataclasses.replace(runtime_def(root), lock_file="", lock_pins=""))
    pyarrow = next(p for p in tomllib.loads(versions)["package"] if p["name"] == "pyarrow")
    was = f'name = "pyarrow"\nversion = "{pyarrow["version"]}"'
    assert versions.count(was) == 1
    own.write_text(versions.replace(was, 'name = "pyarrow"\nversion = "1.0.0"'), encoding="utf-8")
    stale = ok(rt(d, "env_status", scope=DEV))["stale"]
    assert stale.keys() == {"uv.lock"} and stale["uv.lock"]["runtime"] is None


def test_env_remove_rebuilds_a_runtime_from_before_a_system_update(d, uv, root):
    """uv refuses to run in a project locked for another system, and a new release of this
    one, or a new Python 3.12, is one: the project is written again instead."""
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"], packages=["requests"]))
    project = root / "pyproject.toml"
    text = project.read_text(encoding="utf-8")
    release = f"platform_release == {platform.release()!r}"
    assert release in text
    project.write_text(text.replace(release, "platform_release == 'older'"), encoding="utf-8")
    got = ok(rt(d, "env_remove", scope=DEV, packages=["requests"]))
    assert got["rebuilt"] is True and uv.cmds()[-1] == "sync"
    tool = tomllib.loads(project.read_text(encoding="utf-8"))["tool"]["uv"]
    assert tool["environments"] == [envdef.this_system()]


@pytest.mark.parametrize("how", ["source", "plugin_hashes", "uv.lock"])
def test_env_test_refuses_a_stale_runtime(d, uv, root, how):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    built_elsewhere(root, how)
    e = err(rt(d, "env_test", scope=DEV, plugin="echo"), "RUNTIME_STALE")
    assert "toft runtimes reset dev" in e.hint
    assert "run" not in uv.cmds()


@pytest.fixture
def main_python(monkeypatch) -> None:
    """The runtime's Python is main's own, which has toft and its plugins installed: the
    worker's doctor runs for real."""
    monkeypatch.setattr(envs, "venv_python", lambda root: Path(sys.executable))


def test_env_doctor_reports_imports_and_versions(d, uv, root, main_python):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    res = rt(d, "env_doctor", scope=DEV)
    got = ok(res)
    assert got["ok"] is True and got["failed"] == {} and got["stale"] == {}
    assert got["toft"] == envs.toft_version()
    assert got["python"] == ".".join(map(str, sys.version_info[:3]))
    assert got["packages"]["toft-echo"] and got["packages"]["pyarrow"]
    assert res.warnings == ()


@pytest.mark.parametrize("how", ["source", "plugin_hashes", "uv.lock"])
def test_env_doctor_warns_runtime_stale(d, uv, root, main_python, how):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    built_elsewhere(root, how)
    res = rt(d, "env_doctor", scope=DEV)
    got = ok(res)
    assert got["ok"] is False
    key = ECHO_TOML if how == "plugin_hashes" else how
    assert list(got["stale"]) == [key]
    assert [w.code for w in res.warnings] == ["RUNTIME_STALE"]
    assert "toft runtimes reset dev" in res.warnings[0].hint


@pytest.mark.parametrize("how", ["source", "uv.lock"])
def test_env_doctor_asks_no_rebuild_for_versions_alone_in_an_archived_tenant(
    d, uv, root, main_python, home, runs, how
):
    """It could not be made there, and what changed stops no call."""
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    built_elsewhere(root, how)
    gone = dataclasses.replace(TenantContext.at(home, "acme"), archived=True)
    with Dispatcher(gone, {}, runs) as archived:
        for spec in (STORAGE, ARTIFACTS, passing("runtimes", "S0")):
            archived.register(spec)
        res = rt(archived, "env_doctor", scope=DEV)
    got = ok(res)
    assert list(got["stale"]) == [how] and got["ok"] is (how == "uv.lock")
    assert [w.code for w in res.warnings] == ([] if got["ok"] else ["RUNTIME_STALE"])


@pytest.fixture(scope="module")
def bare_python(tmp_path_factory) -> Iterator[Callable[[str], Path]]:
    """A real venv with no toft: `with_pth(code)` puts a .pth running `code` in it, which
    runs as its Python starts, and gives its Python."""
    folder = tmp_path_factory.mktemp("bare") / "venv"
    venv.create(folder, with_pip=False, symlinks=os.name != "nt")  # a copy may not start
    python = folder / template.venv_python()
    out = subprocess.run(
        [str(python), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
        capture_output=True,
        text=True,
        check=True,
    )
    site = Path(out.stdout.strip())

    def with_pth(code: str) -> Path:
        (site / "probe.pth").write_text(f"import os, sys; {code}\n", encoding="utf-8")
        return python

    yield with_pth


def test_a_doctor_that_ends_before_it_answers_has_failed(d, uv, root, bare_python, monkeypatch):
    """Ticket 22's rule: a doctor whose stdout is not exactly one JSON object has failed,
    whatever its exit code; an import that calls os._exit ends it with exit 0."""
    python = bare_python("os._exit(0)")
    monkeypatch.setattr(envs, "venv_python", lambda root: python)
    make_envs(d)
    e = err(rt(d, "env_doctor", scope=DEV), "DOCTOR_FAILED")
    assert "exit 0" in e.message and "toft runtimes reset dev" in e.hint


def answer(**changed: Any) -> str:
    """The doctor's answer, as JSON, with `changed` keys in place of a good one's."""
    good = {"toft": "0.1.0", "python": "3.12.8", "packages": {"toft": "0.1.0"}, "failed": {}}
    return json.dumps({**good, **changed})


@pytest.mark.parametrize(
    "said, what",
    [
        (answer() + "\n" + answer(), "more than one answer"),
        (answer() + "\nTraceback (most recent call last)", "text after its answer"),
        (answer(failed=[1, 2]), "its failed is no object of names and texts"),
        (answer(packages=[1]), "its packages is no object of names and texts"),
        (answer(packages={"toft": 1}), "its packages is no object of names and texts"),
        (answer(python=None), "its python is no text"),
        (answer(toft=1), "its toft is no text"),
        ("[1, 2]", "an answer that is no JSON object"),
        ("{", "no answer"),
    ],
)
def test_a_doctor_whose_answer_is_not_one_good_object_has_failed(
    d, uv, root, bare_python, monkeypatch, said, what
):
    """Ticket 22's rule: anything but one JSON object of the doctor's shape has failed,
    and the error says what came instead."""
    python = bare_python(f"sys.stdout.write({said!r}); sys.stdout.flush(); os._exit(0)")
    monkeypatch.setattr(envs, "venv_python", lambda root: python)
    make_envs(d)
    e = err(rt(d, "env_doctor", scope=DEV), "DOCTOR_FAILED")
    assert what in e.message and "exit 0" in e.message


def test_a_failed_doctor_hides_the_proxy(d, uv, root, bare_python, monkeypatch, runs):
    proxy = "http://alice:s3cret@proxy.example:8080"
    monkeypatch.setenv("HTTPS_PROXY", proxy)
    python = bare_python("sys.stderr.write(os.environ['HTTPS_PROXY'] + ' failed\\n'); os._exit(3)")
    monkeypatch.setattr(envs, "venv_python", lambda root: python)
    make_envs(d)
    e = err(rt(d, "env_doctor", scope=DEV), "DOCTOR_FAILED")
    assert "exit 3" in e.message and "failed" in e.message
    assert "s3cret" not in e.message and "s3cret" not in "".join(runs.seen)


def test_env_doctor_needs_a_built_runtime(d, uv):
    make_envs(d)
    e = err(rt(d, "env_doctor", scope=DEV), "RUNTIME_NOT_BUILT")
    assert "toft runtimes reset dev" in e.hint


# -- env_test ---------------------------------------------------------------------------------


def test_env_test_runs_the_plugins_tests_with_pytest_as_an_overlay(d, uv, root, store_root):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    calls = len(uv.calls)
    got = ok(rt(d, "env_test", scope=DEV, plugin="echo"))
    assert got == {"scope": DEV, "plugin": "echo", "exit_code": 0, "passed": True}
    run = uv.last("run")
    assert run.cwd == CHECKOUT and run.opt("--with") == f"pytest=={PYTEST}"
    assert run.opt("--project") == str(root) and "--no-sync" in run.argv
    assert {"--offline", "--no-index"} <= set(run.argv)
    assert run.argv[-1] == str(CHECKOUT / "plugins" / "echo" / "tests")
    assert run.argv[run.argv.index("-m", run.argv.index("pytest")) + 1] == "not integration"
    assert not {"add", "sync"} & set(uv.cmds()[calls:])  # never installed in the runtime
    assert wheel_file("pytest", PYTEST) in os.listdir(store_root / "wheels")


def test_failed_plugin_tests_say_where_their_output_is(d, uv, home, runs, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://alice:s3cret@proxy.example:8080")
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    said = "FAILED tests/test_echo.py::test_x - via http://alice:s3cret@proxy.example:8080\n"
    uv.fail["run"] = (1, said + "==== 1 failed, 3 passed in 0.12s ====\n")
    e = err(rt(d, "env_test", scope=DEV, plugin="echo"), "TESTS_FAILED")
    assert "1 failed, 3 passed" in e.message
    log = home / "tenants/acme/temp/envs/test-dev-echo.log"
    assert shown_home(Path(os.path.realpath(log))) in e.hint and "above" in e.hint
    kept = log.read_text(encoding="utf-8")
    assert "test_echo.py::test_x" in kept and "s3cret" not in kept
    assert "s3cret" not in "".join(runs.seen)


def test_no_error_shows_the_users_profile(d, uv, root, tmp_path, monkeypatch):
    """A path under the user's home folder shows as ~ in a message or a hint: the user's name
    stays out of errors, logs and run history."""
    fake_checkout(tmp_path, monkeypatch)
    for name in ("HOME", "USERPROFILE"):  # TOFT_HOME and the checkout lie under it
        monkeypatch.setenv(name, str(tmp_path))
    assert Path.home() == tmp_path
    make_envs(d)
    unknown = err(rt(d, "env_add", scope=DEV, features=["nosuch"]), "FEATURE_UNKNOWN")
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    built = runtime_def(root)
    write_def(root, dataclasses.replace(built, source=str(tmp_path / "another-checkout")))
    stale = err(rt(d, "env_test", scope=DEV, plugin="echo"), "RUNTIME_STALE")
    write_def(root, built)
    uv.fail["run"] = (1, "==== 1 failed, 3 passed in 0.12s ====\n")
    failed = err(rt(d, "env_test", scope=DEV, plugin="echo"), "TESTS_FAILED")
    for e in (unknown, stale, failed):
        assert str(tmp_path) not in e.message + e.hint
    assert str(Path("~", "checkout", "plugins")) in unknown.hint
    assert str(Path("~", "another-checkout")) in stale.message
    assert str(Path("~", "toft_home")) in failed.hint


def test_env_test_without_pytest_in_the_store_says_how_to_get_it(d, uv):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    del uv.index["pytest"]
    uv.fail["pip download"] = (1, NETWORK)
    e = err(rt(d, "env_test", scope=DEV, plugin="echo"), "PACKAGES_UNAVAILABLE")
    assert "Run them once while online" in e.hint and "toft runtimes test dev echo" in e.hint


def test_env_test_refuses_a_plugin_not_installed_or_a_runtime_not_built(d, uv, root):
    make_envs(d)
    err(rt(d, "env_test", scope=DEV, plugin="echo"), "PLUGIN_NOT_INSTALLED")
    write_def(root, RuntimeDef(features=("echo",)))
    err(rt(d, "env_test", scope=DEV, plugin="echo"), "RUNTIME_NOT_BUILT")


# -- env_status -------------------------------------------------------------------------------


def test_env_status_reads_only_files(d, uv, root, monkeypatch):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"], packages=["requests>=2", "polars==1.2"]))

    def no_process(*args, **kwargs):
        raise AssertionError("env_status started a process")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    calls = len(uv.calls)
    res = rt(d, "env_status", scope=DEV)
    got = ok(res)
    assert len(uv.calls) == calls and res.warnings == ()
    assert got["built"] is True and got["features"] == ["echo"]
    assert got["packages"] == ["polars==1.2", "requests>=2"]
    assert got["stale"] == {} and got["source"] == shown_home(CHECKOUT) and got["python"] == "3.12"
    assert got["installed"]["pyarrow"] == "26.0.1" and "toft-runtime-dev" not in got["installed"]
    assert got["not_pinned"] == ["requests>=2"]  # polars names one version; pyarrow is pinned
    assert got["pin_now"] == {"requests>=2": "requests==2.32.3"}
    assert got["pins_read"] is True


def test_env_status_of_a_runtime_never_built(d, uv):
    make_envs(d)
    got = ok(rt(d, "env_status", scope=DEV))
    assert got["built"] is False and got["installed"] == {} and got["features"] == []


@pytest.mark.parametrize("lock", ["not toml [[", "package = 3\n", "[[package]]\nwheels = 1\n"])
def test_an_unreadable_lock_warns_lock_unreadable(d, uv, root, lock):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    (root / "uv.lock").write_text(lock, encoding="utf-8")
    res = rt(d, "env_status", scope=DEV)
    assert ok(res)["installed"] == {}
    (warning,) = res.warnings
    assert warning.code == "LOCK_UNREADABLE" and warning.hint.endswith("toft runtimes reset dev")


@pytest.mark.parametrize(
    ("spec", "version", "pinned_now"),
    [("requests>=2", "2.32.3", "requests==2.32.3"),
     ("requests[socks]>=2", "2.32.3", "requests[socks]==2.32.3"),
     ('requests>=2 ; sys_platform == "win32"', "2.32.3",
      'requests==2.32.3; sys_platform == "win32"'),
     ("Requests", "2.32.3", "Requests==2.32.3")],
)  # fmt: skip
def test_pin_at(spec, version, pinned_now):
    assert pin_at(spec, version) == pinned_now


@pytest.mark.parametrize(
    ("spec", "is_pinned"),
    [("requests==2.32.3", True), ("requests>=2", False), ("requests==2.*", False),
     ("requests==2.32.3,!=2.32.2", False), ("requests", False)],
)  # fmt: skip
def test_pinned(spec, is_pinned):
    assert pinned(spec) is is_pinned


# -- env_spawn --------------------------------------------------------------------------------

# it waits for stdin's end first, as a worker waits for its ticket: it still runs when the
# report reads its start time (on macOS a process already ended is a zombie, with none to read)
DUMP = (
    "import json, os, sys; "
    "sys.stdin.read()\n"
    "found = True\n"
    "try:\n    import toft_probe\nexcept ImportError:\n    found = False\n"
    "print(json.dumps({'env': dict(os.environ), 'path': sys.path, 'cwd': os.getcwd(), "
    "'probe': found, 'flags': sys.flags.isolated}))"
)


def temp_scope(d) -> str:
    return ok(rt(d, "temp_create", purpose="a call", session=d.session_id))["scope"]


def test_env_spawn_starts_the_runtimes_python_isolated_and_clean(
    d, uv, home, main_python, monkeypatch
):
    monkeypatch.setenv("TOFT_DEBUG", "1")
    monkeypatch.setenv("TOFT_SESSION_TOKEN", "x")
    monkeypatch.setenv("PYTHONPATH", str(home))
    monkeypatch.setenv("SOMETHING_ELSE", "x")
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    temp = temp_scope(d)
    folder = home / "tenants/acme/temp/scopes" / temp
    (folder / "toft_probe.py").write_text("raise SystemExit('shadowed')\n", encoding="utf-8")
    res = rt(d, "env_spawn", scope=DEV, argv=["-c", DUMP], temp=temp)
    got = ok(res)
    out, errs = res.value.communicate(timeout=60)
    assert res.value.returncode == 0, errs
    seen = json.loads(out)
    assert got == {
        "scope": DEV,
        "temp": temp,
        "pid": res.value.pid,
        "started": got["started"],
        "job_object": None,  # a cursor's: only main holds its job object
        "ends_with_main": True,
    }
    assert got["started"]
    env = seen["env"]
    assert not any(k.upper().startswith("TOFT_") for k in env)
    assert "PYTHONPATH" not in env and "SOMETHING_ELSE" not in env
    for name in ("TEMP", "TMP", "TMPDIR"):
        assert os.path.samefile(env[name], folder)
    assert os.path.samefile(seen["cwd"], folder)
    assert seen["flags"] == 1 and seen["probe"] is False  # -I: the temp folder is not on the path
    assert not any(p and os.path.exists(p) and os.path.samefile(p, folder) for p in seen["path"])
    # nothing beyond ENV_ALLOW (UV_NO_CONFIG is for toft's own uv runs); macOS adds its text
    # encoding to every process that loads CoreFoundation, whatever it was started with
    beyond = {k for k in env if k.upper() not in projects.ENV_ALLOW} - {"__CF_USER_TEXT_ENCODING"}
    assert beyond == set()


def test_env_spawn_of_a_job_logs_its_stderr_and_names_it_for_any_process(d, uv, home, main_python):
    """A job's worker outlives main: its stderr goes to the temp scope's worker.log, and the
    report names it (its start time, and on Windows its job object) for whoever ends it."""
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    temp = temp_scope(d)
    # it waits for stdin's end, as a worker waits for its ticket: it still runs when the report
    # reads its start time (a process already ended has none to read)
    code = "import sys; print('job says hi', file=sys.stderr); sys.stdin.read(); print('out')"
    res = rt(d, "env_spawn", scope=DEV, argv=["-c", code], temp=temp, outlives_main=True)
    got = ok(res)
    out, errs = res.value.communicate(timeout=60)
    assert res.value.returncode == 0 and errs is None and out.strip() == b"out"
    log = home / "tenants/acme/temp/scopes" / temp / "worker.log"
    assert log.read_text(encoding="utf-8").strip() == "job says hi"
    assert got["pid"] == res.value.pid and got["started"]
    if os.name == "nt":
        assert got["job_object"].startswith(procs.JOB_PREFIX)
    else:
        assert got["job_object"] is None
    assert got["ends_with_main"] is False  # this test's main lets it break away


@pytest.mark.skipif(os.name == "nt", reason="POSIX: a process group of its own")
def test_env_spawn_starts_the_python_in_a_session_of_its_own(d, uv, main_python):
    """A Ctrl+C in main's terminal goes to main's process group: the runtime's Python is
    stopped by main (its channel), never by the terminal's signal."""
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    res = rt(
        d, "env_spawn", scope=DEV, argv=["-c", "import sys; sys.stdin.read()"], temp=temp_scope(d)
    )
    proc = ok(res) and res.value
    try:
        assert os.getpgid(proc.pid) == proc.pid != os.getpgid(0)
        assert os.getsid(proc.pid) == proc.pid
    finally:
        proc.communicate(b"", timeout=60)


@pytest.mark.skipif(os.name != "nt", reason="Windows: the creation flags")
def test_env_spawn_starts_the_python_in_a_process_group_of_its_own(d, uv, main_python, monkeypatch):
    """Windows sends a console's Ctrl+C to every process of the console's group: the
    runtime's Python starts in a group of its own (CREATE_NEW_PROCESS_GROUP), and runs."""
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    temp = temp_scope(d)
    started: list[dict[str, Any]] = []
    popen = procs.RuntimeProcess.__mro__[1]  # Popen itself: the root conftest wraps the name
    init = popen.__init__

    def recording(self: subprocess.Popen, *args: Any, **kwargs: Any) -> None:
        started.append(kwargs)
        init(self, *args, **kwargs)

    monkeypatch.setattr(popen, "__init__", recording)
    res = rt(d, "env_spawn", scope=DEV, argv=["-c", "pass"], temp=temp)
    proc = ok(res) and res.value
    proc.communicate(timeout=60)
    (kwargs,) = started
    assert kwargs["creationflags"] & subprocess.CREATE_NEW_PROCESS_GROUP
    assert proc.returncode == 0


def test_env_spawn_of_a_temp_scope_that_is_gone(d, uv, home, main_python):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    temp = temp_scope(d)
    shutil.rmtree(home / "tenants/acme/temp/scopes" / temp)
    e = err(rt(d, "env_spawn", scope=DEV, argv=["-c", "pass"], temp=temp), "TEMP_SCOPE_GONE")
    assert "Run the call again" in e.hint
    ok(rt(d, "temp_discard", scope=temp))
    err(rt(d, "env_spawn", scope=DEV, argv=["-c", "pass"], temp=temp), "TEMP_SCOPE_GONE")


def test_env_spawn_refuses_what_is_no_temp_scope_of_this_call(d, uv, main_python):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    ok(d.dispatch("storage.create", scope="work", kind="folder"))
    err(rt(d, "env_spawn", scope=DEV, argv=["-c", "pass"], temp="work"), "NOT_A_TEMP_SCOPE")
    theirs = ok(as_(d, "dataset", "storage.temp_create", purpose="x", session=d.session_id))
    e = err(rt(d, "env_spawn", scope=DEV, argv=["-c", "pass"], temp=theirs["scope"]), "SCOPE_OWNED")
    assert "dataset" in e.message


def test_env_spawn_refuses_another_tenants_temp_scope(d, uv, home, runs, main_python):
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    with Dispatcher(TenantContext.at(home, "beta"), {}, runs) as beta:
        for spec in (STORAGE, passing("runtimes")):
            beta.register(spec)
        theirs = ok(
            as_(beta, "runtimes", "storage.temp_create", purpose="x", session=beta.session_id)
        )
        res = rt(d, "env_spawn", scope=DEV, argv=["-c", "pass"], temp=theirs["scope"])
    e = err(res, "OTHER_TENANT_TEMP_SCOPE")
    said = (e.message + e.hint).replace(theirs["scope"], "")  # an id may hold "beta"
    assert "acme" in e.message and "beta" not in said


def test_env_spawn_needs_a_python_that_starts(d, uv, root, monkeypatch):
    make_envs(d)
    temp = temp_scope(d)
    err(rt(d, "env_spawn", scope=DEV, argv=["-c", "pass"], temp=temp), "RUNTIME_NOT_BUILT")
    python = envdef.venv_python(root)
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")  # no program: it can't start
    e = err(rt(d, "env_spawn", scope=DEV, argv=["-c", "pass"], temp=temp), "SPAWN_FAILED")
    assert "toft runtimes reset dev" in e.hint

    def too_long(argv, **kwargs):
        raise OSError(errno.ENAMETOOLONG, "File name too long")

    monkeypatch.setattr(procs, "start", too_long)
    e = err(rt(d, "env_spawn", scope=DEV, argv=["-c", "pass"], temp=temp), "PATH_TOO_LONG")
    assert "TOFT_HOME" in e.hint and "LongPathsEnabled" not in e.hint


@pytest.mark.skipif(os.name != "nt", reason="Windows: job objects")
@pytest.mark.parametrize("call", ["CreateJobObjectW", "CreateProcessW", "DuplicateHandle"])
def test_env_spawn_that_windows_refuses_says_so_and_what_to_do(
    d, uv, main_python, monkeypatch, call
):
    """No memory left, say: a toft error with Windows' own number, and nothing runs."""
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    temp = temp_scope(d)

    def refuse(*args: Any) -> int:
        ctypes.set_last_error(1455)  # ERROR_COMMITMENT_LIMIT
        return 0

    monkeypatch.setattr(kernel32(), call, refuse)
    argv = ["-c", "import time; time.sleep(600)"]
    res = rt(d, "env_spawn", scope=DEV, argv=argv, temp=temp, outlives_main=True)
    e = err(res, "SPAWN_FAILED")
    assert "1455" in e.message and "Run the call again" in e.hint
    # nothing holds the scope once the ended process's folder is free, a moment after its end
    deadline = time.monotonic() + 60
    while not ok(rt(d, "temp_discard", scope=temp))["discarded"]:
        assert time.monotonic() < deadline, "a process still runs in the temp scope"
        time.sleep(0.05)


# -- secrets ----------------------------------------------------------------------------------


def test_proxy_and_index_values_never_reach_a_report_an_error_or_run_history(
    d, uv, runs, monkeypatch, capsys
):
    monkeypatch.setenv("HTTPS_PROXY", "http://alice:s3cret@proxy.example:8080")
    monkeypatch.setenv("UV_INDEX_URL", "https://bob:t0ken@mirror.example/simple")
    monkeypatch.setenv("UV_INDEX", "other=https://carol:hunter2@other.example/simple")
    make_envs(d)
    uv.fail["pip compile"] = (1, NETWORK)
    res = rt(d, "env_add", scope=DEV, features=["echo"], packages=["requests"])
    err(res, "PACKAGES_UNAVAILABLE")
    shown = capsys.readouterr()
    everything = [repr(res.to_dict()), *runs.seen, shown.out, shown.err]
    for marker in MARKERS:
        assert not any(marker in text for text in everything), marker
    # main's index reaches only the steps that may go online, never an install
    online = [c for c in uv.calls if "UV_INDEX_URL" in c.env]
    assert online and all(c.cmd in ("pip compile", "pip download") for c in online)
    assert all("UV_INDEX_URL" not in c.env for c in uv.calls if c.cmd in ("export", "add"))
    assert {"s3cret", "t0ken", "hunter2"} <= {m for c in online for h in c.hide for m in MARKERS
                                                if m in h}  # fmt: skip


def test_uv_failure_text_is_classified():
    def ran(text: str) -> envuv.Ran:
        return envuv.Ran(1, "", text)

    assert envuv.failure(ran(NO_VERSIONS), what="sync").code == "PACKAGES_UNAVAILABLE"
    assert envuv.failure(ran(CONFLICT), what="add", features=["echo"]).code == "ENV_CONFLICT"
    assert envuv.failure(ran(LONG_PATH), what="sync").code == "PATH_TOO_LONG"
    other = envuv.failure(ran("error: something else\n"), what="sync", runtime=DEV)
    assert other.code == "UV_FAILED" and "toft runtimes reset dev" in other.hint


# -- a plugin uv can't read; paths in what uv says ----------------------------------------------


@pytest.mark.parametrize(
    "broken",
    [
        "not [ toml",  # can't be read
        "[tool.toft]\ntitle = 'x'\n",  # no [project] table
        None,  # the folder has no pyproject.toml
    ],
)
def test_a_plugin_uv_cant_read_stops_every_change_before_anything_changes(
    d, uv, root, tmp_path, monkeypatch, broken
):
    """uv reads every plugin's pyproject.toml (the checkout's workspace members) to install
    any of them, so one it can't read would fail every lock and sync: storage refuses first,
    naming the file, and the runtime is left as it was."""
    ck = fake_checkout(tmp_path, monkeypatch)
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    before, calls = (root / "runtime.toml").read_bytes(), len(uv.calls)
    (ck / "plugins" / "bad").mkdir()
    if broken is not None:
        (ck / "plugins" / "bad" / "pyproject.toml").write_text(broken, encoding="utf-8")
    for op, args in (
        ("env_add", {"scope": DEV, "features": ["db"]}),
        ("env_add", {"scope": DEV, "packages": ["requests"]}),
        ("env_remove", {"scope": DEV, "features": ["echo"]}),
        ("env_sync", {"scope": DEV}),
        ("env_reset", {"scope": DEV}),
        ("env_download", {"store": STORE, "features": ["echo"]}),
    ):
        e = err(rt(d, op, **args), "BAD_PROCESSOR")
        assert e.message.startswith("plugins/bad/pyproject.toml ")
        assert "uv reads every plugin's pyproject.toml" in e.message
        assert "git checkout -- plugins/bad/pyproject.toml" in e.hint
        assert str(tmp_path) not in e.message + e.hint
    assert len(uv.calls) == calls and (root / "runtime.toml").read_bytes() == before
    assert ok(rt(d, "env_status", scope=DEV))["features"] == ["echo"]  # reads still work
    shutil.rmtree(ck / "plugins" / "bad")
    ok(rt(d, "env_add", scope=DEV, features=["db"]))


def test_no_home_folder_reaches_an_error_or_run_history(d, uv, runs, root, monkeypatch, tmp_path):
    """uv names files by their whole path, which holds the user's name: storage writes the
    home folder as `~` in every message it makes from what uv says, so neither the result nor
    the run history's record of it holds the profile. (The run's log keeps uv's output as the
    terminal showed it.)"""
    profile = Path(tmp_path)  # TOFT_HOME lies in it, as it would in a real profile
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: profile))
    make_envs(d)
    ok(rt(d, "env_add", scope=DEV, features=["echo"]))
    lock, url = root / "uv.lock", (root / "uv.lock").as_uri()
    said = (
        f"error: failed to remove file `{lock}`: The process cannot access the file\n"
        f"  Caused by: {url} is held open ({str(lock).upper()})\n"
    )
    uv.fail["sync"] = (2, said)
    res = rt(d, "env_sync", scope=DEV)
    e = err(res, "UV_FAILED")
    assert "~" in e.message and "uv.lock" in e.message
    records = [repr(res.to_dict()), *(s for s in runs.seen if not s.startswith("RunLog("))]
    assert any("UV_FAILED" in s for s in records[1:])  # the run history's record of it
    for text in (str(profile), profile.as_posix(), str(profile).upper()):
        for form in (text, text.replace("\\", "\\\\")):  # as repr writes a backslash
            assert not any(form.lower() in seen.lower() for seen in records), form
    status = ok(rt(d, "env_status", scope=DEV))
    assert status["source"] == shown_home(CHECKOUT)  # the checkout, as a message shows it


# -- what trashing a runtime drops, and the store's gc ----------------------------------------
# Ported from debox 1291f13: tests/unit/storage/test_envs.py (ticket 28).

DEV_X = "runtimes/dev-x"


def two_runtimes(d, uv, store_root) -> None:
    """dev uses every wheel (requests too); dev-x the same but requests."""
    make_envs(d)
    ok(rt(d, "create", scope=DEV_X, kind="runtime"))
    ok(rt(d, "env_add", scope=DEV, features=["echo"], packages=["requests"]))
    uv.locked = [PYARROW]  # dev-x's lock: pyarrow; its fetch adds the build backend's wheels
    ok(rt(d, "env_add", scope=DEV_X, features=["echo"]))
    uv.locked = None
    assert users(store_root) == {
        EDITABLES: [DEV, DEV_X],
        HATCHLING: [DEV, DEV_X],
        PYARROW: [DEV, DEV_X],
        REQUESTS: [DEV],
    }


def logs_folder(home: Path) -> Path:
    """Where the runtimes' test logs are written: acme's temp/envs."""
    logs = home / "tenants" / "acme" / "temp" / "envs"
    logs.mkdir(parents=True, exist_ok=True)
    return logs


def test_trashing_a_runtime_drops_its_store_users_and_test_logs(d, uv, home, root, store_root):
    """storage.trash of a runtime (its owner, runtimes remove) also drops it from store.toml's
    users and clears its env_test logs; a dry run says what it would."""
    two_runtimes(d, uv, store_root)
    logs = logs_folder(home)
    for name in ("test-dev-echo.log", "test-dev-x-echo.log", "test-devx-echo.log"):
        (logs / name).write_text("1 failed\n", encoding="utf-8")
    index = (store_root / wheels.INDEX).read_bytes()
    dry = ok(rt(d, "trash", scope=DEV, dry_run=True))
    assert dry["store_wheels"] == 4 and dry["test_logs"] == ["test-dev-echo.log"]
    assert root.is_dir() and DEV in users(store_root)[REQUESTS]
    assert (logs / "test-dev-echo.log").is_file()
    got = ok(rt(d, "trash", scope=DEV))
    assert got["kind"] == "scope" and got["trash_id"]
    assert got["store_wheels"] == 4 and got["test_logs"] == ["test-dev-echo.log"]
    assert not root.exists()
    assert users(store_root) == {
        EDITABLES: [DEV_X],
        HATCHLING: [DEV_X],
        PYARROW: [DEV_X],
        REQUESTS: [],
    }
    # dev-x's log is its own (a runtime dev-x exists); devx's never was dev's
    assert sorted(p.name for p in logs.glob("test-*.log")) == [
        "test-dev-x-echo.log",
        "test-devx-echo.log",
    ]
    assert (store_root / wheels.INDEX).read_bytes() == index  # it lists the same wheels


def test_trashing_a_runtime_while_the_store_is_busy_warns(d, uv, root, store_root, monkeypatch):
    two_runtimes(d, uv, store_root)
    monkeypatch.setattr(wheels, "STORE_WAIT", 0.0)
    held = locks.try_lock(store_root / ".store.lock")
    assert held is not None
    try:
        res = rt(d, "trash", scope=DEV)
    finally:
        locks.unlock(held)
    got = ok(res)
    assert got["trash_id"] and not root.exists()
    (w,) = res.warnings
    assert w.code == "STORE_USERS_STALE" and "dev" in w.message
    assert "toft runtimes gc" in w.hint
    assert DEV in users(store_root)[REQUESTS]  # still named: env_gc_store counts what exists


def test_trashing_a_runtime_when_store_toml_cannot_be_written_warns(
    d, uv, root, store_root, monkeypatch
):
    """The scope is in the trash before store.toml changes, so a write that fails (Windows:
    a reader has it open; a full disk) is a warning, never a failed trash."""
    two_runtimes(d, uv, store_root)
    real = ScopedPath.write_bytes

    def refused(self, data):
        if self.name == wheels.STORE_TOML:
            raise PermissionError(errno.EACCES, "in use")
        return real(self, data)

    monkeypatch.setattr(ScopedPath, "write_bytes", refused)
    res = rt(d, "trash", scope=DEV)
    got = ok(res)
    assert got["trash_id"] and not root.exists()
    (w,) = res.warnings
    assert w.code == "STORE_USERS_STALE" and "PermissionError" in w.message
    assert "toft runtimes gc" in w.hint
    assert DEV in users(store_root)[REQUESTS]


def test_a_test_log_that_cannot_be_deleted_is_left_with_a_warning(
    d, uv, home, store_root, monkeypatch
):
    two_runtimes(d, uv, store_root)
    log = logs_folder(home) / "test-dev-echo.log"
    log.write_text("1 failed\n", encoding="utf-8")
    real = ScopedPath.unlink

    def busy(self, **kwargs):
        if self.name == log.name:
            raise PermissionError(errno.EACCES, "in use")
        return real(self, **kwargs)

    monkeypatch.setattr(ScopedPath, "unlink", busy)
    # the user's home holds TOFT_HOME, as it does unless TOFT_HOME is set elsewhere
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home.parent))
    res = rt(d, "trash", scope=DEV)
    got = ok(res)
    assert got["trash_id"] and got["test_logs"] == [] and log.is_file()
    (w,) = res.warnings
    assert w.code == "TEST_LOG_LEFT" and log.name in w.message and "PermissionError" in w.message
    assert "Close the program" in w.hint
    assert str(home) not in w.message  # the home folder shows as ~
    assert w.message.startswith(str(Path("~") / home.name / "tenants"))


def test_trashing_a_runtime_never_writes_a_store_linked_outside_the_tenant(
    d, uv, root, store_root, tmp_path, link
):
    """store.toml is found as the env operations find the store: a store folder that is a
    link out of the tenant is refused, with a warning, not written."""
    two_runtimes(d, uv, store_root)
    elsewhere = tmp_path / "elsewhere"
    shutil.copytree(store_root, elsewhere)
    before = (elsewhere / "store.toml").read_bytes()
    shutil.rmtree(store_root)
    link(store_root, elsewhere)
    res = rt(d, "trash", scope=DEV)
    assert ok(res)["trash_id"] and not root.exists()
    (w,) = res.warnings
    assert w.code == "STORE_USERS_STALE"
    assert (elsewhere / "store.toml").read_bytes() == before


def test_env_gc_store_removes_the_wheels_no_runtime_uses(d, uv, store_root):
    two_runtimes(d, uv, store_root)
    folder = store_root / "wheels"
    size = len(blob("requests", "2.32.3"))
    # nothing unused while both runtimes exist; a dry run may count some as gone already
    assert ok(rt(d, "env_gc_store", dry_run=True, keep_days=0))["wheels"] == []
    dry = ok(rt(d, "env_gc_store", dry_run=True, gone=[DEV], keep_days=0))
    assert dry["dry_run"] is True and dry["bytes"] == size and dry["keep_days"] == 0
    assert dry["wheels"] == [
        {
            "wheel": REQUESTS,
            "bytes": size,
            "age_days": 0,
            "reason": "no runtime uses it, fetched 0 days ago",
        }
    ]
    assert (folder / REQUESTS).is_file()
    e = err(rt(d, "env_gc_store", gone=[DEV]), "INVALID_PARAMS")
    assert "--dry-run" in e.hint
    ok(rt(d, "trash", scope=DEV))
    (folder / "stray-1.0-py3-none-any.whl").write_bytes(b"12345")  # a fetch that died
    (folder / "README.txt").write_text("not a wheel\n", encoding="utf-8")
    got = ok(rt(d, "env_gc_store", keep_days=0))
    assert got["dry_run"] is False and got["removed"] == 2 and got["bytes"] == size + 5
    assert {w["wheel"]: w["reason"] for w in got["wheels"]} == {
        REQUESTS: "no runtime uses it, fetched 0 days ago",
        "stray-1.0-py3-none-any.whl": "not in store.toml, written 0 days ago",
    }
    assert sorted(p.name for p in folder.iterdir()) == sorted(
        [PYARROW, HATCHLING, EDITABLES, "README.txt"]
    )
    assert REQUESTS not in users(store_root)
    # the index every install reads lists only what store.toml still records
    assert REQUESTS not in (store_root / wheels.INDEX).read_text(encoding="utf-8")
    assert PYARROW in (store_root / wheels.INDEX).read_text(encoding="utf-8")
    assert ok(rt(d, "env_gc_store", keep_days=0))["wheels"] == []


def fetched(store_root: Path, days_ago: float | None, *names: str) -> None:
    """Record the store's wheels `names` (all, if none) as fetched `days_ago` days ago, or
    with no fetch time (None), as a store.toml written before toft recorded it."""
    path = store_root / wheels.STORE_TOML
    records = tomllib.loads(path.read_text(encoding="utf-8"))["wheels"]
    at = None
    if days_ago is not None:
        at = (datetime.now(UTC) - timedelta(days=days_ago)).isoformat(timespec="seconds")
    updated = {
        name: wheels.StoreWheel(
            w["sha256"], w["size"], w.get("build", False), tuple(w["users"]), w.get("fetched_at")
        )
        for name, w in records.items()
    }
    for name in names or list(updated):
        updated[name] = dataclasses.replace(updated[name], fetched_at=at)
    path.write_text(wheels.store_text(updated), encoding="utf-8")


def fetch_time(store_root: Path, name: str) -> str | None:
    data = tomllib.loads((store_root / wheels.STORE_TOML).read_text(encoding="utf-8"))
    return data["wheels"][name].get("fetched_at")


def test_env_gc_store_keeps_an_unused_wheel_fetched_lately(d, uv, store_root):
    """keep_days (runtimes gc passes keep_unused_days): an unused wheel fetched fewer days
    ago stays, so a download ahead of time (runtimes download) or the pytest wheels of
    runtimes test survive a gc soon after. The age counts from the last fetch that needed it."""
    two_runtimes(d, uv, store_root)
    ok(rt(d, "trash", scope=DEV))
    size = len(blob("requests", "2.32.3"))
    got = ok(rt(d, "env_gc_store", keep_days=30))
    assert got["wheels"] == [] and got["removed"] == 0 and got["bytes"] == 0
    (kept,) = got["kept"]
    assert kept["wheel"] == REQUESTS and kept["bytes"] == size and kept["age_days"] == 0
    assert "fetched 0 days ago" in kept["reason"] and "30" in kept["reason"]
    assert (store_root / "wheels" / REQUESTS).is_file() and REQUESTS in users(store_root)
    fetched(store_root, 40, REQUESTS)
    dry = ok(rt(d, "env_gc_store", dry_run=True, keep_days=30))
    (item,) = dry["wheels"]
    assert item["wheel"] == REQUESTS and item["age_days"] == 40
    assert "no runtime uses it" in item["reason"] and "40 days ago" in item["reason"]
    assert dry["kept"] == [] and (store_root / "wheels" / REQUESTS).is_file()
    got = ok(rt(d, "env_gc_store", keep_days=30))
    assert [w["wheel"] for w in got["wheels"]] == [REQUESTS] and REQUESTS not in users(store_root)
    e = err(rt(d, "env_gc_store", keep_days=-1), "INVALID_PARAMS")
    assert "0 or more" in e.hint


def test_env_gc_store_counts_a_wheel_with_no_fetch_time_as_fetched_now(d, uv, store_root):
    """A store.toml from before fetch times were recorded: its unused wheels are kept by the
    first gc, which records now as their time, so they age from then."""
    two_runtimes(d, uv, store_root)
    ok(rt(d, "trash", scope=DEV))
    fetched(store_root, None)
    dry = ok(rt(d, "env_gc_store", dry_run=True, keep_days=30))
    (kept,) = dry["kept"]
    assert kept["wheel"] == REQUESTS and kept["age_days"] == 0
    assert "no fetch time" in kept["reason"]
    assert fetch_time(store_root, REQUESTS) is None
    got = ok(rt(d, "env_gc_store", keep_days=30))
    assert got["wheels"] == [] and [k["wheel"] for k in got["kept"]] == [REQUESTS]
    assert fetch_time(store_root, REQUESTS) is not None
    # the wheels a runtime uses are none of gc's business: no time is written for them
    assert fetch_time(store_root, PYARROW) is None


def test_env_gc_store_ages_a_wheel_store_toml_does_not_record_by_its_file(d, uv, store_root):
    """A wheel a fetch that died left unrecorded counts its age from its file's time."""
    two_runtimes(d, uv, store_root)
    stray = store_root / "wheels" / "stray-1.0-py3-none-any.whl"
    stray.write_bytes(b"12345")
    got = ok(rt(d, "env_gc_store", keep_days=30))
    assert [k["wheel"] for k in got["kept"]] == [stray.name] and stray.is_file()
    assert "not in store.toml" in got["kept"][0]["reason"]
    old = (datetime.now(UTC) - timedelta(days=40)).timestamp()
    os.utime(stray, (old, old))
    got = ok(rt(d, "env_gc_store", keep_days=30))
    (item,) = got["wheels"]
    assert item["wheel"] == stray.name and item["age_days"] == 40 and not stray.exists()
    assert "not in store.toml" in item["reason"]


def test_env_gc_store_counts_a_user_that_is_gone_as_none(d, uv, store_root, monkeypatch):
    """A runtime trashed while the store was busy is still named in store.toml: gc goes by
    the runtimes that exist."""
    two_runtimes(d, uv, store_root)
    monkeypatch.setattr(wheels, "STORE_WAIT", 0.0)
    held = locks.try_lock(store_root / ".store.lock")
    try:
        ok(rt(d, "trash", scope=DEV))
    finally:
        locks.unlock(held)
    got = ok(rt(d, "env_gc_store", keep_days=0))
    assert [w["wheel"] for w in got["wheels"]] == [REQUESTS]
    assert REQUESTS not in users(store_root) and users(store_root)[PYARROW] == [DEV, DEV_X]


def test_env_gc_store_keeps_the_record_of_a_wheel_it_cannot_delete(d, uv, store_root, monkeypatch):
    two_runtimes(d, uv, store_root)
    ok(rt(d, "trash", scope=DEV))
    real = ScopedPath.unlink

    def busy(self, **kwargs):
        if self.name == REQUESTS:
            raise PermissionError(errno.EACCES, "in use")
        return real(self, **kwargs)

    monkeypatch.setattr(ScopedPath, "unlink", busy)
    res = rt(d, "env_gc_store", keep_days=0)
    got = ok(res)
    assert got["removed"] == 0 and REQUESTS in users(store_root)
    (w,) = res.warnings
    assert w.code == "WHEEL_NOT_REMOVED" and REQUESTS in w.message and "again" in w.hint


def test_env_gc_store_needs_the_store(d, uv):
    make_envs(d, store=False)
    e = err(rt(d, "env_gc_store"), "STORE_NOT_FOUND")
    assert "toft runtimes create" in e.hint
