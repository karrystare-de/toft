"""The runtimes module over the real storage and the real uv, offline (ticket 26's review): a
plugin whose pyproject.toml uv can't read stops every change before anything changes, and a
runtime whose create storage refused is mended by `runtimes reset`. The checkout is the one
`test_env_ops` builds, its plugin `tiny` described for the processor catalog; the store
holds every wheel, and the index and the proxy point at a port nobody answers.

Run it on its own: uv run pytest -m "integration and uv" tests/integration"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core import checkout as checkout_module
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher
from toft.runs import MODULE as RUNS
from toft.runtimes import MODULE as RUNTIMES
from toft.runtimes import common as runtimes_common
from toft.sessions import MODULE as SESSIONS
from toft.storage import MODULE as STORAGE
from toft.storage import wheels
from toft.tenants import MODULE as TENANTS

from .test_env_ops import INDEX, PROXY, Recording, fake_checkout, sha256_of

pytestmark = [
    pytest.mark.integration,
    pytest.mark.uv,
    pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv on PATH"),
]

BROKEN = "not [ toml"


def uv_lock(project: Path, index: Path, cache: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "UV_CACHE_DIR": str(cache), "UV_NO_CONFIG": "1"}
    return subprocess.run(
        [shutil.which("uv") or "uv", "lock", "--offline", "--no-index", "--find-links"]
        + [str(index), "--python", sys.executable, "--no-python-downloads"],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_uv_reads_every_plugin_of_the_checkout_whatever_a_runtime_installs(tmp_path):
    """Why one broken plugin stops every runtime: a project that installs toft alone from the
    checkout, as a runtime's does, makes uv read every workspace member. When uv stops doing
    so, the refusal in storage can narrow to the plugins a runtime installs."""
    ck, index = fake_checkout(tmp_path)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "pyproject.toml").write_text(
        '[project]\nname = "toft-runtime-dev"\nversion = "0"\nrequires-python = ">=3.12,<3.13"\n'
        'dependencies = ["toft"]\n\n[tool.uv]\npackage = false\n\n'
        f"[tool.uv.sources]\ntoft = {{ path = {str(ck)!r}, editable = true }}\n",
        encoding="utf-8",
    )
    cache = tmp_path / "uv-cache"
    assert uv_lock(runtime, index, cache).returncode == 0  # it works with every plugin sound
    (ck / "plugins" / "bad").mkdir()
    (ck / "plugins" / "bad" / "pyproject.toml").write_text(BROKEN, encoding="utf-8")
    (runtime / "uv.lock").unlink()
    done = uv_lock(runtime, index, cache)
    assert done.returncode != 0 and "Failed to parse" in done.stderr
    assert str(Path("plugins") / "bad" / "pyproject.toml") in done.stderr


@pytest.fixture
def checkout(tmp_path, monkeypatch) -> tuple[Path, Path]:
    """The checkout, its plugin `tiny` in the processor catalog, and a store holding every
    wheel toft and `tiny` need; no network."""
    ck, index = fake_checkout(tmp_path)
    tiny = ck / "plugins" / "tiny" / "pyproject.toml"
    text = tiny.read_text(encoding="utf-8")
    tiny.write_text(text + '\n[tool.toft]\ntitle = "Tiny"\nmodule = "tiny"\n', encoding="utf-8")
    for module in (checkout_module, runtimes_common):
        monkeypatch.setattr(module, "checkout", lambda start=None: ck)
    for name in ("UV_EXTRA_INDEX_URL", "UV_DEFAULT_INDEX", "UV_INDEX", "ALL_PROXY", "HTTP_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", PROXY)
    monkeypatch.setenv("UV_INDEX_URL", INDEX)
    return ck, index


@pytest.fixture
def d(checkout) -> Iterator[Dispatcher]:
    with Dispatcher(None, {}, Recording()) as tenants:
        tenants.register(TENANTS)
        assert tenants.dispatch("tenant.create", name="acme").ok
    with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, Recording()) as d:
        for spec in (STORAGE, ARTIFACTS, RUNS, SESSIONS, RUNTIMES):
            d.register(spec)
        yield d


def fill_store(d: Dispatcher, index: Path, names: tuple[str, ...]) -> None:
    """The store, holding `names`' wheels, as an earlier download left them."""
    store = runtime_files("store")
    if not store.exists():  # a download makes it; with no wheel there yet, its fetch fails
        d.dispatch("runtimes.download")
    (store / "wheels").mkdir(exist_ok=True)
    recorded = {}
    for name in names:
        wheel = Path(shutil.copy2(index / f"{name}-1.0-py3-none-any.whl", store / "wheels"))
        recorded[wheel.name] = wheels.StoreWheel(sha256_of(wheel), wheel.stat().st_size)
    (store / "store.toml").write_text(wheels.store_text(recorded), encoding="utf-8")


def runtime_files(name: str) -> Path:
    return toft_home() / "tenants" / "acme" / "files" / "runtimes" / name


def status(d: Dispatcher, name: str) -> str:
    rows = {r["name"]: r for r in d.dispatch("runtimes.list").report["runtimes"]}
    return rows[name]["status"]


def test_a_plugin_uv_cant_read_stops_every_change_and_a_ready_runtime_stays_ready(d, checkout):
    ck, index = checkout
    fill_store(d, index, ("pkga", "pkgc", "pkgd"))
    made = d.dispatch("runtimes.create", name="dev", features=["tiny"])
    assert made.ok, made.errors
    before = (runtime_files("dev") / "runtime.toml").read_bytes()

    (ck / "plugins" / "bad").mkdir()
    (ck / "plugins" / "bad" / "pyproject.toml").write_text(BROKEN, encoding="utf-8")
    listed = d.dispatch("runtimes.plugins")
    assert listed.ok and [w.code for w in listed.warnings] == ["BAD_PROCESSOR"]
    for op, params in (
        ("runtimes.install", {"name": "dev", "package": ["pkgd"]}),
        ("runtimes.create", {"name": "dev2", "features": ["tiny"]}),
        ("runtimes.reset", {"name": "dev"}),
        ("runtimes.download", {"features": ["tiny"]}),
    ):
        res = d.dispatch(op, **params)
        assert [e.code for e in res.errors] == ["BAD_PROCESSOR"], (op, res.errors)
        assert "plugins/bad/pyproject.toml can't be read" in res.errors[0].message
        assert "git checkout -- plugins/bad/pyproject.toml" in res.errors[0].hint
    assert status(d, "dev") == "ready"
    assert (runtime_files("dev") / "runtime.toml").read_bytes() == before
    assert not runtime_files("dev2").exists()
    assert "dev2" not in {r["name"] for r in d.dispatch("runtimes.list").report["runtimes"]}

    shutil.rmtree(ck / "plugins" / "bad")  # fixed: changes work again
    res = d.dispatch("runtimes.reset", name="dev")
    assert res.ok, res.errors
    assert status(d, "dev") == "ready"


def test_a_kit_or_a_plugin_uv_can_read_blocks_only_itself(d, checkout):
    """A broken kit is no workspace member, and a plugin with a sound [project] but no
    [tool.toft] is one uv reads: each is left out with a warning, only installing it fails,
    and every other change works with the real uv."""
    ck, index = checkout
    (ck / "plugins" / "plain").mkdir()
    (ck / "plugins" / "plain" / "pyproject.toml").write_text(
        '[project]\nname = "toft-plain"\nversion = "0.0.0"\nrequires-python = ">=3.12,<3.13"\n',
        encoding="utf-8",
    )
    # a new plugin is a new workspace member: the checkout's lock takes it in, as uv sync would
    assert uv_lock(ck, index, ck.parent / "uv-cache").returncode == 0
    (ck / "toolkit" / "tools" / "badkit").mkdir(parents=True)
    (ck / "toolkit" / "tools" / "badkit" / "pyproject.toml").write_text(BROKEN, encoding="utf-8")
    fill_store(d, index, ("pkga", "pkgc", "pkgd"))
    made = d.dispatch("runtimes.create", name="dev", features=["tiny"])
    assert made.ok, made.errors
    assert sorted(w.code for w in made.warnings) == ["BAD_PROCESSOR", "BAD_PROCESSOR"]
    said = " ".join(w.message for w in made.warnings)
    assert "plugins/plain/pyproject.toml has no [tool.toft]" in said
    assert "toolkit/tools/badkit/pyproject.toml can't be read" in said
    assert "uv reads every plugin" not in said
    for params, file in (
        ({"features": ["plain"]}, "plugins/plain"),
        ({"kit": ["badkit"]}, "toolkit/tools/badkit"),
    ):
        res = d.dispatch("runtimes.install", name="dev", **params)
        assert [e.code for e in res.errors] == ["BAD_PROCESSOR"], res.errors
        assert f"{file}/pyproject.toml" in res.errors[0].message
    assert status(d, "dev") == "ready"
    res = d.dispatch("runtimes.reset", name="dev")  # a real rebuild, with uv
    assert res.ok, res.errors
    assert res.report["features"] == ["tiny"] and status(d, "dev") == "ready"


def test_reset_builds_a_runtime_whose_create_storage_refused(d, checkout):
    """A create refused for want of a wheel leaves runtimes/dev with no runtime.toml and the
    runtime broken. Reset builds it with toft alone; then installing finishes it."""
    _, index = checkout
    fill_store(d, index, ("pkga", "pkgc"))  # pkgd, which tiny needs, is missing
    res = d.dispatch("runtimes.create", name="dev", features=["tiny"])
    assert [e.code for e in res.errors] == ["PACKAGES_UNAVAILABLE"], res.errors
    assert "toft runtimes install dev tiny" in res.errors[0].hint
    assert status(d, "dev") == "broken"
    assert not (runtime_files("dev") / "runtime.toml").exists()
    assert d.dispatch("runtimes.reset", name="dev", dry_run=True).report["would_delete"] == []

    res = d.dispatch("runtimes.reset", name="dev")
    assert res.ok, res.errors
    assert res.report["features"] == [] and status(d, "dev") == "ready"
    shown = d.dispatch("runtimes.show", name="dev").report
    assert shown["built"] is True and "toft" in {p["name"] for p in shown["installed"]}

    fill_store(d, index, ("pkga", "pkgc", "pkgd"))
    res = d.dispatch("runtimes.install", name="dev", features=["tiny"])
    assert res.ok, res.errors
    assert res.report["features"] == ["tiny"] and status(d, "dev") == "ready"
