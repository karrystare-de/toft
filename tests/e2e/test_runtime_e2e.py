"""End to end (ticket 28): a call through a real runtime, uv and worker, with no fake anywhere.
Run it with `uv run pytest -m e2e`.

`toft runtimes download echo` fills the package store; it is the only step that may use the
network. Then, with the network shut (UV_OFFLINE=1, and every proxy pointing at a closed
port, so any download fails), the first runtime call makes the `default` runtime with the
real storage (env_create, env_add: uv builds a virtual environment from the store) and runs
in a real worker process. One runtime serves the whole module: it is built once.

Two secrets travel, each in the ticket only: a marker as `echo.token`'s secret param, and a
profile's secret. The profile is added in main through `vault.add`, its secret kept in a
`toft.testing.MemorySecrets` (never this machine's keychain). Planning `echo.secret` and
`echo.probe` asks the vault for the profile and its secret and puts both answers in the
ticket, which the worker reads: the runtime has no vault and no keyring, and nothing on disk
or in run history keeps the secret.

Ported from debox 1291f13: tests/e2e/test_runtime_e2e.py and tests/e2e/e2e_helpers.py."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

import toft_echo
from toft import modules
from toft.contracts import ExecutionResult, Status
from toft.session import Session, TenantCommands
from toft.testing import MemorySecrets, add_profile
from toft.vault.configs import VaultConfig

pytestmark = pytest.mark.e2e

MARKER = "E2E-T0KEN-MARKER-5"
PROFILE_MARKER = "E2E-PROFILE-SECRET-MARKER-7"  # a profile's secret, from the vault
DEAD = "http://127.0.0.1:9"  # the discard port: nothing listens, so a download fails at once
PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")


def offline(mp: pytest.MonkeyPatch) -> None:
    """No network from here on: uv is told to stay offline, and every proxy is a dead one."""
    mp.setenv("UV_OFFLINE", "1")
    for name in PROXIES:
        for spelled in (name, name.lower()):  # uv reads both on Linux
            mp.setenv(spelled, DEAD)
    for spelled in ("NO_PROXY", "no_proxy"):
        mp.delenv(spelled, raising=False)


def ok(res: ExecutionResult) -> ExecutionResult:
    assert res.status is Status.SUCCESS, (res.operation, res.errors)
    return res


@dataclass
class World:
    home: Path
    downloaded: dict[str, Any]
    registered: ExecutionResult
    env: ExecutionResult
    token: ExecutionResult
    secret: ExecutionResult  # echo.secret: the profile's secret's length, in the runtime
    probe: ExecutionResult  # echo.probe: vault test's plugin side
    runs: dict[str, dict[str, Any]]  # each call's run, as runs.show tells it
    artifact: ExecutionResult
    personal: ExecutionResult  # echo.nested through s.personal, in acme's session
    seconds: dict[str, float]


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    home = tmp_path_factory.mktemp("e2e") / "toft_home"
    seconds: dict[str, float] = {}
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TOFT_HOME", str(home))
        mp.delenv("TOFT_TENANT", raising=False)
        mp.delenv("TOFT_ENVIRONMENT", raising=False)
        mp.setattr(modules, "MODULES", (*modules.MODULES, toft_echo.MODULE))
        with TenantCommands() as admin:
            ok(admin.dispatch("tenant.create", name="acme"))
        vault = VaultConfig(secret_store=MemorySecrets())  # never the real keychain
        with Session("acme", configs={"vault": vault}) as s:
            start = time.perf_counter()
            downloaded = ok(s.dispatch("runtimes.download", features=["echo"])).report
            seconds["download"] = time.perf_counter() - start
            offline(mp)
            start = time.perf_counter()
            registered = s.dispatch("echo.register", name="e2e")  # makes default, installs echo
            seconds["first call"] = time.perf_counter() - start
            env = s.dispatch("echo.env")
            token = s.dispatch("echo.token", token=MARKER)
            add_profile(s, "echo-db", "echo", secret=PROFILE_MARKER)  # in main
            secret = s.dispatch("echo.secret", profile="echo-db")
            probe = s.dispatch("echo.probe", profile="echo-db")
            runs = {
                r.operation: dict(s.dispatch("runs.show", run_id=r.run_id).report)
                for r in (registered, env, token, secret, probe)
            }
            artifact = s.dispatch("artifacts.get", type="echo", name="e2e")
            personal = s.personal.dispatch("echo.nested", text="read")
            runs["personal"] = dict(s.dispatch("runs.show", run_id=personal.run_id).report)
        got = set(downloaded.get("downloaded", ()))  # the network's share
        size = sum(f.stat().st_size for f in home.rglob("*.whl") if f.name in got)
        print(f"\ne2e: {seconds}; downloaded {len(got)} of {downloaded['wheels']} wheels, {size} B")
        yield World(
            home=home,
            downloaded=dict(downloaded),
            registered=registered,
            env=env,
            token=token,
            secret=secret,
            probe=probe,
            runs=runs,
            artifact=artifact,
            personal=personal,
            seconds=seconds,
        )


def test_download_fills_the_store(world: World) -> None:
    assert world.downloaded["features"] == ["echo"]
    assert world.downloaded["wheels"] > 0  # toft, its dependencies and the echo plugin


def test_a_call_runs_in_a_real_runtime(world: World) -> None:
    report = ok(world.registered).report
    assert (report["runtime"], report["installed"]) == ("default", "echo")  # its first use
    assert report["deferred"] is True and len(report["ticket_id"]) == 26
    # the effect main applied once the call ended: the deferred registration
    found = ok(world.artifact).report
    assert (found["name"], found["type"], found["module"]) == ("e2e", "echo", "echo")
    # the next calls run in the same runtime, with nothing more to install
    for res in (world.env, world.token):
        assert (ok(res).report["runtime"], res.report["installed"]) == ("default", "")


def test_run_history_says_where_it_ran_never_the_ticket(world: World) -> None:
    run = world.runs["echo.register"]
    assert run["status"] == "success"
    kept = run["result"]["report"]
    assert (kept["runtime"], kept["installed"]) == ("default", "echo")
    assert kept["ticket_id"] == world.registered.report["ticket_id"]
    catalogs = world.home / "tenants" / "acme" / "catalogs"
    stored = b"".join(p.read_bytes() for p in catalogs.glob("runs.sqlite*"))
    for ticket_field in (b"plugin_versions", b"toft_version", b"planned_at"):
        assert ticket_field not in stored  # nothing of the ticket itself
    assert world.runs["echo.token"]["params"] == {"token": "<redacted>"}


def test_the_worker_sees_no_toft_variables(world: World) -> None:
    names = ok(world.env).report["names"]
    assert names and not [n for n in names if n.upper().startswith("TOFT_")]


def test_no_file_keeps_the_tickets_secret(world: World) -> None:
    assert ok(world.token).report["length"] == len(MARKER)  # it reached the runtime
    assert _kept(world.home, MARKER) == []


def test_a_profiles_secret_reaches_the_runtime_and_nothing_keeps_it(world: World) -> None:
    secret = ok(world.secret).report
    assert secret["length"] == len(PROFILE_MARKER)  # the worker had it, from the ticket
    assert secret["runtime"] == "default"
    probe = ok(world.probe).report
    assert (probe["platform"], probe["ok"], probe["has_secret"]) == ("echo", True, True)
    assert _kept(world.home, PROFILE_MARKER) == []  # no catalog, ticket file or log
    for op in ("echo.secret", "echo.probe"):
        run = world.runs[op]
        assert run["status"] == "success" and run["params"] == {"profile": "echo-db"}
        assert PROFILE_MARKER not in repr(run)


def test_a_read_of_personal_runs_in_the_tenant_s_runtime(world: World) -> None:
    """Through `s.personal` in acme's session: personal has no runtime, and gets none."""
    report = ok(world.personal).report
    assert (report["said"], report["runtime"], report["installed"]) == ("read", "default", "")
    run = world.runs["personal"]
    assert (run["status"], run["level"]) == ("success", "personal")  # in acme's history
    theirs = world.home / "tenants" / "personal"
    assert not (theirs / "files" / "runtimes").exists()
    assert {p.name for p in (theirs / "catalogs").iterdir()} <= {"storage.sqlite"}


def _kept(home: Path, marker: str) -> list[str]:
    """The files under `home` that hold `marker`'s bytes."""
    data = marker.encode()
    return [
        p.relative_to(home).as_posix()
        for p in home.rglob("*")
        if p.is_file() and data in p.read_bytes()
    ]


def test_a_test_without_the_world_gets_a_home_of_its_own(tmp_path: Path) -> None:
    # the root conftest's per-test home: an e2e test that does not ask for `world` (whose
    # home is the module's) never reaches the real TOFT_HOME
    assert os.environ["TOFT_HOME"] == str(tmp_path / "toft_home")
