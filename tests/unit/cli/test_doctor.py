"""`toft doctor`: every module's doctor in one summary, each finding with its fix, exit 5
when any finds something."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from toft import modules
from toft.artifacts import MODULE as ARTIFACTS
from toft.cli import main
from toft.contracts import Issue
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.runtimes.catalog import RuntimeCatalog, RuntimeRow
from toft.storage import MODULE as STORAGE

from .conftest import DEMO, MANAGING

FOUND: dict[str, bool] = {"setup": False, "fail": False}  # what the checkup doctors find


@dataclass(frozen=True, kw_only=True)
class RepairParams(Params):
    repair: bool = field(default=False, metadata={"help": "Fix what it finds."})


class Setup(Handler):
    """A doctor that needs no tenant, as one testing toft's own setup would."""

    name = "setup.doctor"
    module = "setup"
    safety_tier = "S0"
    needs_tenant = False

    def on_handle(self, request: Request) -> Outcome:
        if not FOUND["setup"]:
            notes = [{"code": "CODE_MISSING", "message": "no `code` command", "hint": "Fine."}]
            return Outcome(report={"notes": notes})
        stale = Issue("SETUP_STALE", "the setup is stale", "Look again: toft setup doctor")
        return Outcome(report={"stale": True}, warnings=(stale,))


class Checkup(Handler):
    """A tenant's doctor that can fail, with a fix mode that has a default."""

    name = "checkup.doctor"
    module = "checkup"
    safety_tier = "S0"
    params_cls = RepairParams

    def on_handle(self, request: Request) -> Outcome:
        if FOUND["fail"]:
            raise HandlerError(
                ErrorCategory.RESOURCE, "CHECKUP_BROKEN", "it broke", "Run it again."
            )
        return Outcome(report={"tenant": self.context.tenant.name})


SETUP = ModuleSpec("setup", ModuleConfig, (Setup,))
CHECKUP = ModuleSpec("checkup", ModuleConfig, (Checkup,))


@pytest.fixture(autouse=True)
def doctors(monkeypatch) -> None:
    # artifacts too: storage registers each scope it makes there
    doctors = (*MANAGING, ARTIFACTS, DEMO, SETUP, CHECKUP)
    monkeypatch.setattr(modules, "MODULES", doctors, raising=False)
    FOUND.update(setup=False, fail=False)


def test_the_help_names_the_exit_code(capsys):
    for argv in (["--help"], ["doctor", "--help"]):
        with pytest.raises(SystemExit):
            main(argv)
        out = " ".join(capsys.readouterr().out.split())  # argparse wraps long help
        assert "exits 5 when any doctor finds something" in out


def test_every_doctor_runs_and_a_clean_install_exits_0(run, acme):
    code, out, err = run("doctor")
    assert code == 0, out + err
    assert out.splitlines() == [
        "artifacts.doctor: ok",
        "checkup.doctor: ok",
        "notebook.doctor: ok",  # it needs no tenant, and the machine is the unit tests' fake
        "runtimes.doctor: ok",  # no runtime yet, and no package store
        "sessions.doctor: ok",
        "setup.doctor: ok",
        "  note CODE_MISSING: no `code` command",  # a note: shown, never counted
        "  hint: Fine.",
        "storage.doctor: ok",
        # the vault's: keyring's fail backend (the root conftest), as on a headless machine,
        # and no profile with a secret to keep, so nothing found
        "vault.doctor: ok",
        "8 doctors, 0 with findings",
    ]


def test_a_finding_is_shown_with_its_fix_and_exits_5(run, acme):
    FOUND["setup"] = True
    assert run("storage", "create", "erp", "--kind", "lake")[0] == 0
    lake_toml = toft_home() / "tenants" / "acme" / "files" / "erp" / "lake.toml"
    lake_toml.unlink()
    code, out, _ = run("doctor")
    assert code == 5
    lines = out.splitlines()
    assert "storage.doctor: found" in lines and "setup.doctor: found" in lines
    assert (
        "  warning LAKE_TOML_DRIFT: erp/lake.toml is missing or does not match the lake's "
        "scope" in lines
    )
    assert "  hint: Rewrite it: toft storage mark erp --alias erp" in lines
    assert "  hint: Look again: toft setup doctor" in lines and "checkup.doctor: ok" in lines
    assert lines[-1] == "8 doctors, 2 with findings"
    assert not lake_toml.exists()  # it only reads
    code, out, _ = run("--json", "doctor")
    by_name = {d["operation"]: d for d in json.loads(out)["doctors"]}
    assert code == 5 and sorted(by_name) == [
        "artifacts.doctor", "checkup.doctor", "notebook.doctor", "runtimes.doctor",
        "sessions.doctor", "setup.doctor", "storage.doctor", "vault.doctor",
    ]  # fmt: skip
    assert by_name["storage.doctor"]["report"]["lake_toml_drift"] == [
        {"scope": "erp", "alias": "erp"}
    ]
    assert run("storage", "mark", "erp", "--alias", "erp")[0] == 0  # the fix it gave
    FOUND["setup"] = False
    assert run("doctor")[0] == 0


def test_a_broken_runtime_is_a_finding_with_its_fix(run, acme):
    """The runtimes module's doctor runs with the others: a runtime whose last change failed
    is a finding, and its fix is the reset that rebuilds it."""
    broken = RuntimeRow(
        name="dev",
        scope="runtimes/dev",
        status="broken",
        made_by="manual",
        toft_version="0.1.0",
        created_at="2026-12-01T10:00:00+00:00",
        last_error_code="ENV_BUILD_FAILED",
    )
    with RuntimeCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as cat:
        cat.add(broken)
    code, out, _ = run("doctor")
    lines = out.splitlines()
    assert code == 5 and "runtimes.doctor: found" in lines
    assert (
        "  warning RUNTIME_BROKEN: runtime dev: its last change failed (ENV_BUILD_FAILED)" in lines
    )
    assert "  hint: Rebuild it from its runtime.toml: toft runtimes reset dev " in out
    assert lines[-1] == "8 doctors, 1 with findings"


def test_a_doctor_that_fails_is_a_finding(run, acme):
    FOUND["fail"] = True
    code, out, _ = run("doctor")
    assert code == 5
    assert "checkup.doctor: failed" in out and "error CHECKUP_BROKEN: it broke" in out
    assert out.splitlines()[-1] == "8 doctors, 1 with findings"


def test_with_no_tenant_chosen_the_tenants_doctors_are_skipped(run):
    code, out, _ = run("doctor")  # a fresh install: no tenant yet
    assert code == 0, out
    lines = out.splitlines()
    skipped = "artifacts, checkup, runtimes, sessions, storage, vault"
    assert f"skipped, as no tenant is chosen: {skipped}" in lines  # one line for them all
    assert "setup.doctor: ok" in lines  # it needs no tenant: it ran
    assert "notebook.doctor: ok" in lines  # nor does this one
    assert lines.count("  hint: Run: toft tenant create NAME") == 1
    assert len(lines) == 7  # two doctors and a note, those skipped, the sum
    assert lines[-1] == "8 doctors, 0 with findings, 6 skipped"
    code, out, _ = run("--json", "doctor")
    docs = {d["operation"]: d for d in json.loads(out)["doctors"]}
    skipped = docs["storage.doctor"]  # a state of its own: it never ran, so it has no run
    assert code == 0 and skipped["status"] == "skipped" and "run_id" not in skipped
    assert skipped["message"] == "no tenant chosen" and "toft tenant create" in skipped["hint"]


def test_the_tenant_is_chosen_with_the_global_flags(run, acme):
    assert run("tenant", "create", "beta")[0] == 0  # two tenants: none is chosen alone
    assert "skipped, as no tenant is chosen: artifacts, checkup," in run("doctor")[1]
    code, out, _ = run("doctor", "--tenant", "beta", "--json")
    (checkup,) = [d for d in json.loads(out)["doctors"] if d["operation"] == "checkup.doctor"]
    assert code == 0 and checkup["report"] == {"tenant": "beta"}
    code, out, _ = run("--tenant", "acme", "doctor")
    assert code == 0 and "checkup.doctor: ok" in out


def test_a_tenant_that_does_not_exist_is_its_error(run, acme):
    code, _, err = run("doctor", "--tenant", "nope")
    assert code == 3 and "TENANT_NOT_FOUND" in err


def test_an_unknown_flag_names_the_ones_it_takes(run):
    code, _, err = run("doctor", "--jsn")
    assert code == 2 and "INVALID_ARGS" in err and "--json" in err


class Scratch(Handler):
    """Makes a temp scope and tries to discard it, as a call that needs one does."""

    name = "runtimes.scratch"
    module = "runtimes"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        session = self.context.dispatcher.session_id
        made = self.context.dispatch("storage.temp_create", purpose="p", session=session)
        (made.value / "value.arrow").write_bytes(b"ARROW1")
        gone = self.context.dispatch("storage.temp_discard", scope=made.report["scope"])
        return Outcome(report={**made.report, **gone.report}, warnings=gone.warnings)


def busy(self, *args, **kwargs):
    exc = PermissionError(13, "in use, says the OS, at C:/elsewhere/private")
    exc.winerror = 32  # what Windows says when a file in the folder is still open
    raise exc


def test_a_temp_scope_held_open_is_found_and_swept_once_free(run, acme, monkeypatch):
    runtimes = ModuleSpec("runtimes", ModuleConfig, (Scratch,))
    with monkeypatch.context() as m:  # until the block ends, a file in it is still open
        m.setattr(ScopedPath, "unlink", busy)
        with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
            d.register(STORAGE)
            d.register(runtimes)
            left = d.dispatch("runtimes.scratch").raise_for_error()
            assert left.report["discarded"] is False  # its session ends without a sweep
        folder = Path(left.report["path"])
        code, out, _ = run("doctor")  # its own sweep finds it busy too
        assert code == 5 and "storage.doctor: found" in out, out
        assert f"  warning TEMP_BUSY: temp scope {left.report['scope']} was kept" in out
        assert "Close the session that holds it; the next toft command sweeps it." in out
        assert "elsewhere" not in out and folder.is_dir()
        home = toft_home()
        for word in out.split():  # every path it names is in TOFT_HOME
            if Path(word).is_absolute():
                assert Path(word).is_relative_to(home), word
    code, out, _ = run("doctor")  # free now: the next command sweeps it, and all is clean
    assert code == 0 and "storage.doctor: ok" in out and not folder.exists()


def test_completion_offers_doctor_and_its_flags(run):
    assert "doctor" in run("_complete", "")[1].split()
    offered = run("_complete", "doctor", "--")[1].split()
    assert offered == ["--tenant", "--environment", "--json", "--help"]
