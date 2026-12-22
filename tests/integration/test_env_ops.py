"""A runtime built by the real uv, offline: storage's environment operations against a
checkout made here, whose toft and plugin build with an in-tree backend and need wheels made
by hand. Nothing reaches the network: the store holds every wheel, and the proxy and the
index point at a port nobody answers. A user's own uv.toml and pip.conf, planted where uv
and pip look for them, change nothing, and the proxy's and index's logins show nowhere.
A download from a named index runs against a package index served on 127.0.0.1, which also
stands as the proxy and refuses every tunnel, so nothing leaves the machine.

Run it on its own: uv run pytest -m "integration and uv" tests/integration"""

from __future__ import annotations

import base64
import dataclasses
import ensurepip
import hashlib
import http.server
import os
import shutil
import subprocess
import sys
import threading
import tomllib
import zipfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from packaging.markers import default_environment

from toft.artifacts import MODULE as ARTIFACTS
from toft.core import checkout as checkout_module
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, Outcome, Request
from toft.storage import MODULE as STORAGE
from toft.storage import wheels
from toft.tenants import MODULE as TENANTS

pytestmark = [
    pytest.mark.integration,
    pytest.mark.uv,
    pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv on PATH"),
]

DEV = "runtimes/dev"
STORE = "runtimes/store"
OTHER_SYSTEM = "win32" if sys.platform != "win32" else "linux"
WHEEL_HEAD = "Wheel-Version: 1.0\nGenerator: tests\nRoot-Is-Purelib: true\n"
NOBODY = "127.0.0.1:9"  # the discard port: nothing answers there
PROXY = f"http://alice:s3cret@{NOBODY}"
INDEX = f"http://bob:t0ken@{NOBODY}/simple"
NAMED_INDEX = f"other=http://carol:hunter2@{NOBODY}/simple"
MARKERS = ("s3cret", "t0ken", "hunter2")


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_wheel(
    folder: Path,
    name: str,
    version: str,
    requires: Sequence[str] = (),
    files: Mapping[str, str] | None = None,
    tag: str = "py3-none-any",
) -> Path:
    """A pure-Python wheel written by hand: no build tool, no index."""
    info = f"{name}-{version}.dist-info"
    meta = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
    meta += "".join(f"Requires-Dist: {r}\n" for r in requires)
    content = {**(files or {f"{name}/__init__.py": ""}), f"{info}/METADATA": meta}
    content[f"{info}/WHEEL"] = f"{WHEEL_HEAD}Tag: {tag}\n"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}-{version}-{tag}.whl"
    record = []
    with zipfile.ZipFile(path, "w") as z:
        for arc, text in content.items():
            data = text.encode("utf-8")
            z.writestr(arc, data)
            sha = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            record.append(f"{arc},sha256={sha},{len(data)}")
        z.writestr(f"{info}/RECORD", "\n".join([*record, f"{info}/RECORD,,"]) + "\n")
    return path


# An in-tree build backend just big enough for an editable install (PEP 517 and PEP 660),
# reading the package it builds from the pyproject.toml beside it: the checkout's toft and
# its plugin build offline with it, as the real ones do with hatchling.
BACKEND = r"""
import base64
import hashlib
import tomllib
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TAGS = "Wheel-Version: 1.0\nGenerator: tests\nRoot-Is-Purelib: true\nTag: py3-none-any\n"


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    project = tomllib.loads((HERE / "pyproject.toml").read_text("utf-8"))["project"]
    name, version = project["name"], project["version"]
    dist = name.replace("-", "_")
    info = f"{dist}-{version}.dist-info"
    meta = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
    meta += "".join(f"Requires-Dist: {r}\n" for r in project.get("dependencies", []))
    for extra, needs in project.get("optional-dependencies", {}).items():
        meta += f"Provides-Extra: {extra}\n"
        meta += "".join(f'Requires-Dist: {r} ; extra == "{extra}"\n' for r in needs)
    content = {f"{dist}.pth": f"{HERE / 'src'}\n", f"{info}/METADATA": meta, f"{info}/WHEEL": TAGS}
    path = Path(wheel_directory) / f"{dist}-{version}-py3-none-any.whl"
    record = []
    with zipfile.ZipFile(path, "w") as z:
        for arc, text in content.items():
            data = text.encode("utf-8")
            z.writestr(arc, data)
            sha = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            record.append(f"{arc},sha256={sha},{len(data)}")
        z.writestr(f"{info}/RECORD", "\n".join([*record, f"{info}/RECORD,,"]) + "\n")
    return path.name


build_wheel = build_editable


def build_sdist(sdist_directory, config_settings=None):
    raise NotImplementedError("editable installs only")
"""
IN_TREE = '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n'


def fake_checkout(
    tmp_path: Path, needs: Sequence[str] = (f"pkgb ; sys_platform == '{OTHER_SYSTEM}'", "pkgc")
) -> tuple[Path, Path]:
    """A checkout laid out as toft's is: toft needs `pkga` (which `needs` `pkgc`, and `pkgb`
    on another system only), and its plugin `tiny` (`toft-tiny`, a workspace member that
    needs toft) needs `pkgd` for its `run` extra. Its uv.lock is made by the real uv from a
    folder holding the wheels. Returns the checkout and that folder."""
    index, ck = tmp_path / "index", tmp_path / "checkout"
    make_wheel(index, "pkga", "1.0", needs)
    make_wheel(index, "pkgb", "1.0")
    make_wheel(index, "pkgc", "1.0")
    make_wheel(index, "pkgd", "1.0")
    tiny = ck / "plugins" / "tiny"
    for folder in (ck / "src", tiny / "src", tiny / "tests"):
        folder.mkdir(parents=True)
    (ck / "pyproject.toml").write_text(
        '[project]\nname = "toft"\nversion = "0.0.0"\nrequires-python = ">=3.12,<3.13"\n'
        'dependencies = ["pkga"]\n\n[tool.uv.workspace]\nmembers = ["plugins/*"]\n\n' + IN_TREE,
        encoding="utf-8",
    )
    (tiny / "pyproject.toml").write_text(
        '[project]\nname = "toft-tiny"\nversion = "0.0.0"\nrequires-python = ">=3.12,<3.13"\n'
        'dependencies = ["toft"]\n\n[project.optional-dependencies]\nrun = ["pkgd"]\n\n'
        "[tool.uv.sources]\ntoft = { workspace = true }\n\n" + IN_TREE,
        encoding="utf-8",
    )
    for folder in (ck, tiny):
        (folder / "backend.py").write_text(BACKEND, encoding="utf-8")
    env = {**os.environ, "UV_CACHE_DIR": str(tmp_path / "uv-cache"), "UV_NO_CONFIG": "1"}
    done = subprocess.run(
        [shutil.which("uv") or "uv", "lock", "--offline", "--no-index", "--find-links"]
        + [str(index), "--python", sys.executable, "--no-python-downloads", "--project", str(ck)],
        cwd=ck,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    return ck, index


def hostile_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A uv.toml (never install a wheel) and a pip.conf (an index nobody answers) where uv
    and pip look for the user's own: %APPDATA% on Windows, ~/.config and XDG_CONFIG_HOME
    elsewhere. Each variable points at a temp folder, never the real one."""
    user = tmp_path / "user"
    for folder in ("appdata", "home/.config", "xdg"):
        (user / folder / "uv").mkdir(parents=True)
        (user / folder / "uv" / "uv.toml").write_text("no-binary = true\n", encoding="utf-8")
        (user / folder / "pip").mkdir()
        for name in ("pip.conf", "pip.ini"):
            (user / folder / "pip" / name).write_text(
                f"[global]\nindex-url = http://{NOBODY}/simple\nno-binary = :all:\n",
                encoding="utf-8",
            )
    monkeypatch.setenv("APPDATA", str(user / "appdata"))
    monkeypatch.setenv("HOME", str(user / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(user / "xdg"))


@dataclass(frozen=True, kw_only=True)
class CallParams(Params):
    op: str = field(metadata={"help": "The operation."})
    args: dict[str, Any] = field(default_factory=dict, metadata={"help": "Its params."})


class RuntimesCall(Handler):
    """The runtimes module, as far as storage sees it: it child-dispatches an operation and
    passes its whole result on."""

    module = "runtimes"
    name = "runtimes.call"
    params_cls = CallParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        res = self.context.dispatch(p.op, check=False, **p.args)
        return Outcome(res.status, res.report, res.warnings, res.errors, value=res.value)


class Recording:
    """A run store keeping every run and log it is handed, to look for secrets in them."""

    max_log_bytes = 1_000_000

    def __init__(self) -> None:
        self.seen: list[str] = []

    def started(self, run) -> None:
        self.seen.append(repr(dataclasses.asdict(run)))

    def finished(self, result, *, log=None, at=None) -> None:
        self.seen += [repr(result.to_dict()), repr(log)]

    def cancelled(self, run_id, reason, *, log=None, at=None) -> None:
        self.seen += [reason, repr(log)]


@pytest.fixture
def runs() -> Recording:
    return Recording()


@pytest.fixture
def d(runs) -> Iterator[Dispatcher]:
    with Dispatcher(None, {}, Recording()) as tenants:
        tenants.register(TENANTS)
        assert tenants.dispatch("tenant.create", name="acme").ok
    with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, runs) as d:
        for spec in (STORAGE, ARTIFACTS, ModuleSpec("runtimes", ModuleConfig, (RuntimesCall,))):
            d.register(spec)
        yield d


def rt(d: Dispatcher, op: str, **args: Any):
    return d.dispatch("runtimes.call", op=f"storage.{op}", args=args)


def passes(result) -> dict[str, Any]:
    assert result.ok, result.errors
    return dict(result.report)


def stock(store: Path, index: Path) -> None:
    """Every wheel this system needs in the `store`, as an earlier download left them: each
    with its hash. Never pkgb: only another system needs it."""
    (store / "wheels").mkdir()
    recorded = {}
    for name in ("pkga", "pkgc", "pkgd"):
        (found,) = index.glob(f"{name}-1.0-*.whl")
        wheel = Path(shutil.copy2(found, store / "wheels"))
        recorded[wheel.name] = wheels.StoreWheel(sha256_of(wheel), wheel.stat().st_size)
    (store / "store.toml").write_text(wheels.store_text(recorded), encoding="utf-8")


def built_from(d: Dispatcher, ck: Path, index: Path, monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """The packages a runtime with `tiny` locks, its store holding what this system needs."""
    monkeypatch.setattr(checkout_module, "checkout", lambda start=None: ck)
    passes(rt(d, "create", scope=DEV, kind="runtime"))
    passes(rt(d, "create", scope=STORE, kind="store"))
    files = toft_home() / "tenants" / "acme" / "files"
    stock(files / STORE, index)
    passes(rt(d, "env_add", scope=DEV, features=["tiny"]))
    lock = tomllib.loads((files / DEV / "uv.lock").read_text(encoding="utf-8"))
    return {p["name"] for p in lock["package"]}


@pytest.mark.parametrize("variable", sorted(set(default_environment()) - {"python_version"}))
def test_what_only_another_system_or_python_needs_is_not_asked_of_the_store(
    d, tmp_path, monkeypatch, variable
):
    """terminado needs ptyprocess where `os_name != 'nt'`. A download leaves out what this
    Python on this system doesn't need, so uv must not solve for any other: it would not
    find it in the store (PACKAGES_UNAVAILABLE)."""
    here = default_environment()[variable]
    ck, index = fake_checkout(tmp_path, [f"pkgb ; {variable} != '{here}'", "pkgc"])
    assert "pkgb" not in built_from(d, ck, index, monkeypatch)


def test_packages_that_differ_on_a_pypy_split_no_runtime(d, tmp_path, monkeypatch):
    """cryptography and pynacl need cffi where the Python is no PyPy. A PyPy left open is
    solved for on its own, and no wheel of a compiled package fits it (ENV_CONFLICT)."""
    pypy = "platform_python_implementation {} 'PyPy'"
    needs = [f"pkgc>=1 ; {pypy.format('!=')}", f"pkgc<=1 ; {pypy.format('==')}"]
    ck, index = fake_checkout(tmp_path, needs)
    (index / "pkgd-1.0-py3-none-any.whl").unlink()
    make_wheel(index, "pkgd", "1.0", tag="cp312-none-any")  # as a compiled package's
    assert "pkgd" in built_from(d, ck, index, monkeypatch)


def test_a_runtime_builds_offline_with_the_real_uv(d, runs, tmp_path, monkeypatch, capfd):
    ck, index = fake_checkout(tmp_path)
    monkeypatch.setattr(checkout_module, "checkout", lambda start=None: ck)
    hostile_user_config(tmp_path, monkeypatch)
    for name in ("UV_EXTRA_INDEX_URL", "UV_DEFAULT_INDEX", "ALL_PROXY", "HTTP_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", PROXY)
    monkeypatch.setenv("UV_INDEX_URL", INDEX)
    monkeypatch.setenv("UV_INDEX", NAMED_INDEX)
    passes(rt(d, "create", scope=DEV, kind="runtime"))
    passes(rt(d, "create", scope=STORE, kind="store"))
    files = toft_home() / "tenants" / "acme" / "files"
    root, store = files / DEV, files / STORE
    stock(store, index)

    got = passes(rt(d, "env_add", scope=DEV, features=["tiny"]))
    assert got["added"] == ["tiny"] and got["fetched"] == 0  # all in the store already
    installed = {p.name for p in root.glob(".venv/**/*.dist-info")}
    expected = {"pkga-1.0.dist-info", "pkgc-1.0.dist-info", "pkgd-1.0.dist-info"}
    assert expected | {"toft-0.0.0.dist-info", "toft_tiny-0.0.0.dist-info"} <= installed
    assert not any(n.startswith("pkgb-") for n in installed)
    stored = tomllib.loads((store / "store.toml").read_text(encoding="utf-8"))["wheels"]
    assert {n: w["users"] for n, w in stored.items()} == {
        f"{n}-1.0-py3-none-any.whl": [DEV] for n in ("pkga", "pkgc", "pkgd")
    }
    status = passes(rt(d, "env_status", scope=DEV))
    assert status["built"] is True and status["stale"] == {}
    assert status["installed"]["pkgd"] == "1.0" and "toft-runtime-dev" not in status["installed"]
    # uv found the wheels through the store's index, so its lock holds each hash it checks
    lock = (root / "uv.lock").read_text(encoding="utf-8")
    assert "index.html" in lock and lock.count('hash = "sha256:') >= 3

    # a wheel changed in the store after it was checked (same size) is never installed
    pkgc = store / "wheels" / "pkgc-1.0-py3-none-any.whl"
    good = pkgc.read_bytes()
    pkgc.write_bytes(good[:40] + bytes([good[40] ^ 1]) + good[41:])
    venv = {p: p.read_bytes() for p in (root / ".venv").rglob("*") if p.is_file()}
    res = rt(d, "env_sync", scope=DEV)
    assert not res.ok and res.errors[0].code == "HASH_MISMATCH", res.errors
    assert {p: p.read_bytes() for p in (root / ".venv").rglob("*") if p.is_file()} == venv
    pkgc.write_bytes(good)

    # a package the store lacks: the index nobody answers is asked, through the proxy
    res = rt(d, "env_add", scope=DEV, packages=["pkgz"])
    assert not res.ok and res.errors[0].code == "PACKAGES_UNAVAILABLE", res.errors
    assert "pkgz was not found" in res.errors[0].message  # the store's answer names it
    assert 'toft runtimes download tiny --package "pkgz"' in res.errors[0].hint
    shown = capfd.readouterr()
    everything = [repr(res.to_dict()), *runs.seen, shown.out, shown.err]
    for marker in MARKERS:
        assert not any(marker in text for text in everything), marker
    assert tomllib.loads((root / "runtime.toml").read_text("utf-8"))["packages"] == []


class LocalIndex:
    """A package index on 127.0.0.1 (`/named/simple/<project>/`, its files under `/files/`)
    that logs each request's path, login and client, and as a proxy refuses every tunnel."""

    def __init__(self) -> None:
        self.files: dict[str, list[Path]] = {}  # project -> its wheels
        self.hits: list[dict[str, str]] = []
        index = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_CONNECT(self) -> None:
                index.hit(self)
                self.send_response(403)
                self.end_headers()

            def do_GET(self) -> None:
                self.wfile.write(self.do_HEAD())

            def do_HEAD(self) -> bytes:
                index.hit(self)
                path = urlsplit(self.path).path
                body = index.answer(path)
                self.send_response(404 if body is None else 200)
                kind = "application/octet-stream" if path.endswith(".whl") else "text/html"
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body or b"")))
                self.end_headers()
                return body or b""

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def serve(self, wheel: Path) -> None:
        self.files.setdefault(wheel.name.split("-")[0].lower(), []).append(wheel)

    def hit(self, request: http.server.BaseHTTPRequestHandler) -> None:
        self.hits.append(
            {
                "path": request.path,
                "auth": request.headers.get("Authorization") or "",
                "agent": request.headers.get("User-Agent") or "",
            }
        )

    def answer(self, path: str) -> bytes | None:
        parts = [p for p in path.split("/") if p]
        if parts[:2] == ["named", "simple"] and len(parts) == 3:
            links = "".join(
                f'<a href="/files/{w.name}#sha256={sha256_of(w)}">{w.name}</a>'
                for w in self.files.get(parts[2].lower(), [])
            )
            return f"<html><body>{links}</body></html>".encode() if links else None
        if parts[:1] == ["files"] and len(parts) == 2:
            found = [w for ws in self.files.values() for w in ws if w.name == parts[1]]
            return found[0].read_bytes() if found else None
        return None


@pytest.fixture
def local_index() -> Iterator[LocalIndex]:
    index = LocalIndex()
    yield index
    index.server.shutdown()
    index.server.server_close()


PASSWORD = "PWmarkzz9"


def test_a_named_index_and_its_login_reach_the_download(
    d, runs, tmp_path, monkeypatch, capfd, local_index
):
    """With only UV_INDEX=other=URL and its login in UV_INDEX_OTHER_USERNAME / _PASSWORD,
    pip's download goes to that index with that login (pip's variables only), and the
    password shows nowhere."""
    ck, index = fake_checkout(tmp_path)
    monkeypatch.setattr(checkout_module, "checkout", lambda start=None: ck)
    hostile_user_config(tmp_path, monkeypatch)
    for name in ("UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_DEFAULT_INDEX", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HTTP_PROXY", "NO_PROXY", "http_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", local_index.url)  # PyPI, pip's default, is refused
    monkeypatch.setenv("UV_INDEX", f"other={local_index.url}/named/simple")
    monkeypatch.setenv("UV_INDEX_OTHER_USERNAME", "dave")
    monkeypatch.setenv("UV_INDEX_OTHER_PASSWORD", PASSWORD)
    for name in ("pkga", "pkgc", "pkgd"):
        local_index.serve(index / f"{name}-1.0-py3-none-any.whl")
    local_index.serve(next((Path(ensurepip.__file__).parent / "_bundled").glob("pip-*.whl")))
    passes(rt(d, "create", scope=DEV, kind="runtime"))
    passes(rt(d, "create", scope=STORE, kind="store"))

    res = rt(d, "env_download", store=STORE, features=["tiny"])
    got = passes(res)
    assert got["fetched"] == 3
    login = "Basic " + base64.b64encode(f"dave:{PASSWORD}".encode()).decode()
    by_pip = [h for h in local_index.hits if h["agent"].startswith("pip/")]
    asked = {h["path"] for h in by_pip if h["path"].startswith("/named/")}
    assert asked == {f"/named/simple/{n}/" for n in ("pkga", "pkgc", "pkgd")}
    assert all(h["auth"] == login for h in by_pip if h["path"].startswith("/named/"))
    shown = capfd.readouterr()
    everything = [repr(res.to_dict()), *runs.seen, shown.out, shown.err]
    assert not any(PASSWORD in text for text in everything)
    for path in toft_home().rglob("*"):
        if path.is_file():
            assert PASSWORD.encode() not in path.read_bytes(), path
