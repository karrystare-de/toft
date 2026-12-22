"""End to end (ticket 78): kits through real runtimes, uv and worker, with no fake anywhere. Run
it with `uv run pytest -m e2e`.

`toft runtimes download --kit ...` fills the package store; it is the only step that may use
the network. Then one kit is installed into a runtime by name, as
`toft runtimes install NAME --kit fixedwidth` does, and one that main lacks the packages of
runs as a call does: it installs its feature on first use, and opens a protected PDF with the
password of a vault profile, which nothing on disk keeps."""

from __future__ import annotations

import base64
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult
from toft.session import Session, TenantCommands
from toft.testing import MemorySecrets, add_profile
from toft.vault.configs import VaultConfig

from .test_runtime_e2e import _kept, offline, ok

pytestmark = pytest.mark.e2e

PASSWORD = "E2E-PDF-PASSWORD-9"
# one page that says "Hello from page 1", protected with PASSWORD
LOCKED_PDF = zlib.decompress(base64.b85decode(
    "c-pN~J8#rL5UyF8v~(MZD`6kAJGRB?B=R_cAS6nFCPHFuuP=uV8`&F_AWD7!LNw5&N222oKmnqlprRxQQSb{8DH!{baM"
    "DrYUCTS)_swHR<KD)~@PfJstateB(`Tl*<W+i)_4`cR+<)M?Sa!ipsu2?#ZsZ%TNwCQV1Ln)T73w*MPRGQxao+H44y~T"
    "wVPd)3Edy6GuJBLSHc{<KI?W{3d_Hzd)gHx?v_ML(>FpwxfrJe=Q{|>_s@*!HBHM^VVy6ei?MczoeVpIS<iGCAQP|-oZ"
    "uutE-rZ;0i)$}mUw;2{=jrc*<qzk7{rGzB-RQ>0H%DsW%ag_I`=w`(&mL_YE*$U|cb~sK^Qw(|?0THR&fT!Biixe=G<0"
    "SQDkhd(<GXsr6+e0C!#Hy@b>d8v+g#H{Ih<CkbW9!NMkgl0NGC)O$CKb|F1CUzb64j~tn<D!;AG?wvMf$joa;y?(i?Qf"
    "r-{x~o)sRH0!SQckcBJIBw)eW2y?4pz{D-yS23oM&l92xX=RKibtsKZrSlO+M#pJky!FOMHg-m#k&<jIio!`H<JtD_)x"
    "KboM@*hR9IXY*3x0|zYGKEee=#(3n9?wZX{+WiFv%Qd)C?ACH=g*q>-E<7k*D&+W>wMPPG{`u3e903Eh<24w*-V36k0H"
    "}fX)(;Sleodx2VZdkU)ZlFiT%G_#YwY4_Ga;djCP-crxEjaCPV!i(pu<x4J%Le*mlb20s"
))  # fmt: skip


@dataclass
class World:
    home: Path
    installed: dict[str, Any]
    refused: ExecutionResult
    read: ExecutionResult
    written: str
    run: str


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    home = tmp_path_factory.mktemp("e2e") / "toft_home"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TOFT_HOME", str(home))
        mp.delenv("TOFT_TENANT", raising=False)
        mp.delenv("TOFT_ENVIRONMENT", raising=False)
        with TenantCommands() as admin:
            ok(admin.dispatch("tenant.create", name="acme"))
        vault = VaultConfig(secret_store=MemorySecrets())  # never the real keychain
        with Session("acme", configs={"vault": vault}) as s:
            ok(s.dispatch("runtimes.download", kit=["fixedwidth", "pdftools"]))
            offline(mp)
            ok(s.dispatch("runtimes.create", name="dev"))
            installed = ok(s.dispatch("runtimes.install", name="dev", kit=["fixedwidth"])).report
            for scope in ("raw", "work"):
                ok(s.dispatch("storage.create", scope=scope))
            raw = Path(ok(s.dispatch("storage.path", scope="raw")).report["path"])
            (raw / "locked.pdf").write_bytes(LOCKED_PDF)
            asked = {"action": "text", "inputs": ["raw:locked.pdf"], "to_scope": "work"}
            asked["to_name"] = "{stem}.txt"
            refused = s.dispatch("toolkit.pdftools", **asked)
            add_profile(s, "papers", "pdftools", secret=PASSWORD)
            read = s.dispatch("toolkit.pdftools", profile="papers", **asked)
            work = Path(ok(s.dispatch("storage.path", scope="work")).report["path"])
            written = "".join(p.read_text(encoding="utf-8") for p in work.glob("locked.txt"))
            run = repr(dict(s.dispatch("runs.show", run_id=read.run_id).report))
        yield World(home, dict(installed), refused, read, written, run)


def test_a_kit_is_installed_into_a_runtime_by_its_name(world: World) -> None:
    assert world.installed["features"] == ["toolkit[fixedwidth]"]


def test_a_kit_with_packages_of_its_own_runs_in_a_runtime(world: World) -> None:
    report = ok(world.read).report
    assert (report["runtime"], report["files"][0]["to_name"]) == ("default", "locked.txt")
    assert "Hello from page 1" in world.written


def test_without_the_password_the_kits_own_error_comes_back(world: World) -> None:
    (e,) = world.refused.errors
    assert e.code == "PASSWORD" and "profile=NAME" in str(e.hint)
    assert world.refused.report["installed"] == "toolkit[pdftools]"  # its first use


def test_nothing_keeps_the_password(world: World) -> None:
    assert _kept(world.home, PASSWORD) == [] and PASSWORD not in world.run
