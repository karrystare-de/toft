"""The secrets a project asks for: the owner approves them (`storage.approve_secrets`), and
from then on its tasks, tests and debug runs get exactly those, from the vault, as variables
of the run. A planted marker secret reaches the task's process and nothing else: no output,
error, report, run history, run log, or file under TOFT_HOME (the project's files and
toft's catalogs).

Each test gets its own TOFT_HOME, a copy of one made once for the worker (`made`)."""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

import toft_echo
from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ExecutionResult
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.runs.catalog import RunCatalog
from toft.session import Session
from toft.storage import MODULE as STORAGE
from toft.storage import lifecycle, projects
from toft.testing import MemorySecrets, add_profile, inline_session
from toft.vault.configs import VaultConfig

from .conftest import err, ok
from .test_project_runs import SYNC_STEPS, Recorder, edit_pyproject, task_words

MARKER = "S3CRET-PROJECT-MARKER-7e2f"
PROBE = """\
import hashlib, json, os
secret = os.environ.get("API_SECRET", "")
print(json.dumps({
    "hash": hashlib.sha256(secret.encode()).hexdigest(),
    "api": sorted(k for k in os.environ if k.startswith("API_")),
    "toft": sorted(k for k in os.environ if k.upper().startswith("TOFT_")),
}))
print("the secret is", secret)
"""
CONFIG = {"secrets": {"API": "erp"}, "tasks": {"probe": "python probe.py"}}


@pytest.fixture
def home(made, create, uv) -> Path:
    """TOFT_HOME with tenant acme, its project `s` (asking for the secrets of profile erp as
    API, with a `probe` task) and folder `f` (a copy)."""

    def make() -> None:
        create("acme")
        with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
            d.register(STORAGE)
            d.register(ARTIFACTS)
            ok(d.dispatch("storage.create", scope="s", kind="project", project=CONFIG))
            ok(d.dispatch("storage.create", scope="f"))

    return made.copy("acme-s-secrets", make)


@pytest.fixture
def project(home) -> Path:
    root = home / "tenants/acme/files/s"
    (root / "probe.py").write_text(PROBE, encoding="utf-8")
    return root


@pytest.fixture
def s(project) -> Iterator[Session]:
    """A session in acme with the vault (its secrets in memory) and profile erp, whose
    secret is the marker."""
    vault = VaultConfig(secret_store=MemorySecrets())
    with inline_session("acme", modules=(toft_echo.MODULE,), vault=vault) as opened:
        add_profile(opened, "erp", "echo", secret=MARKER, settings={"host": "db1"})
        yield opened


@pytest.fixture
def spawned(monkeypatch) -> Recorder:
    recorder = Recorder()
    monkeypatch.setattr(projects, "spawn", recorder)
    return recorder


@pytest.fixture
def real_tasks(monkeypatch) -> None:
    """A task's `python` runs for real (this Python); toft's own sync does nothing."""
    real_spawn = projects.spawn

    def uv(argv, *, cwd, env, **kwargs):
        if argv[1] in SYNC_STEPS:
            return 0
        words = argv[argv.index("--") + 1 :]
        assert argv[1] == "run" and words[0] == "python", argv
        return real_spawn([sys.executable, *words[1:]], cwd=cwd, env=env, **kwargs)

    monkeypatch.setattr(projects, "spawn", uv)


def approve(s: Session) -> dict:
    return ok(s.dispatch("storage.approve_secrets", scope="s", confirm=True))


def run_rows(s: Session) -> str:
    """Every run and log of the session's tenant, as JSON text."""
    with RunCatalog.for_tenant(s.context) as cat:
        rows = cat.query("SELECT * FROM runs") + cat.query("SELECT * FROM logs")
    return json.dumps(rows, default=str)


def every_byte(folder: Path) -> bytes:
    return b"".join(p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file())


def text_of(result: ExecutionResult) -> str:
    issues = " ".join(f"{i.message} {i.hint}" for i in (*result.errors, *result.warnings))
    return json.dumps(result.to_dict(), default=str) + repr(result) + issues


# -- approving -----------------------------------------------------------------------------------


def test_off_a_terminal_approving_needs_confirm(s, spawned):
    e = err(s.dispatch("storage.approve_secrets", scope="s"), "CONFIRM_REQUIRED")
    assert "toft storage approve_secrets s --confirm" in e.hint
    err(s.dispatch("storage.test", scope="s"), "SECRET_NOT_APPROVED")  # nothing approved
    assert not spawned.calls


def test_a_terminal_shows_the_names_and_profiles_and_a_no_changes_nothing(
    s, spawned, monkeypatch, capsys
):
    asked: list[str] = []
    monkeypatch.setattr(lifecycle, "interactive", lambda: True)
    monkeypatch.setattr(lifecycle, "ask", lambda question: asked.append(question) or "n\n")
    capsys.readouterr()
    e = err(s.dispatch("storage.approve_secrets", scope="s"), "NOT_APPROVED")
    shown = capsys.readouterr().err
    assert "API" in shown and "erp" in shown and "[y/N]" in asked[0]
    assert "Nothing changed" in e.hint
    err(s.dispatch("storage.test", scope="s"), "SECRET_NOT_APPROVED")
    assert not spawned.calls


def test_a_yes_approves_and_the_report_lists_what_was_added_and_removed(
    s, project, spawned, monkeypatch
):
    monkeypatch.setattr(lifecycle, "interactive", lambda: True)
    monkeypatch.setattr(lifecycle, "ask", lambda question: "y\n")
    report = ok(s.dispatch("storage.approve_secrets", scope="s"))
    assert report == {
        "scope": "s",
        "approved": {"API": "erp"},
        "added": [{"name": "API", "profile": "erp"}],
        "removed": [],
    }
    ok(s.dispatch("storage.test", scope="s"))
    # a changed [tool.toft.secrets] needs approval again
    edit_pyproject(project, 'API = "erp"', 'API = "erp2"\nDB = "erp"')
    e = err(s.dispatch("storage.test", scope="s"), "SECRET_NOT_APPROVED")
    assert "API" in e.message and "DB" in e.message
    assert "toft storage approve_secrets s" in e.hint
    report = approve(s)
    assert report["added"] == [
        {"name": "API", "profile": "erp2"},
        {"name": "DB", "profile": "erp"},
    ]
    assert report["removed"] == [{"name": "API", "profile": "erp"}]
    edit_pyproject(project, 'API = "erp2"\nDB = "erp"', "")  # asks for nothing now
    report = approve(s)
    assert report["approved"] == {} and report["added"] == []
    assert [r["name"] for r in report["removed"]] == ["API", "DB"]


def test_approving_what_is_approved_already_asks_nothing(s, monkeypatch):
    approve(s)
    monkeypatch.setattr(lifecycle, "interactive", lambda: True)
    monkeypatch.setattr(lifecycle, "ask", lambda question: pytest.fail("asked"))
    report = ok(s.dispatch("storage.approve_secrets", scope="s"))
    assert report["added"] == report["removed"] == []


def test_what_a_dialog_showed_is_what_gets_approved_and_nothing_newer(s, project):
    """Between the question and the yes, the project's own code may ask for another profile."""
    seen = {"API": "erp"}
    edit_pyproject(project, 'API = "erp"', 'API = "erp"\nDB = "erp"')
    e = err(
        s.dispatch("storage.approve_secrets", scope="s", confirm=True, seen=seen), "SECRETS_CHANGED"
    )
    assert "DB" in e.message and "API" not in e.message  # what changed, and nothing else
    err(s.dispatch("storage.test", scope="s"), "SECRET_NOT_APPROVED")  # nothing was approved
    both = {"API": "erp", "DB": "erp"}
    report = ok(s.dispatch("storage.approve_secrets", scope="s", confirm=True, seen=both))
    assert report["approved"] == both


# -- the run gets them -----------------------------------------------------------------------------


def test_approving_a_profile_that_does_not_exist_warns_and_still_approves(s, project):
    edit_pyproject(project, 'API = "erp"', 'API = "erpp"')
    result = s.dispatch("storage.approve_secrets", scope="s", confirm=True)
    assert result.ok and result.report["approved"] == {"API": "erpp"}
    (warning,) = result.warnings
    assert warning.code == "PROFILE_NOT_FOUND" and "erpp" in warning.message
    assert "API" in warning.message and "erp" in warning.hint  # did you mean


def test_approving_a_profile_of_another_environment_warns(s, project):
    add_profile(s, "erp-prod", "echo", secret="x", environment="prod")
    edit_pyproject(project, 'API = "erp"', 'API = "erp-prod"')
    result = s.dispatch("storage.approve_secrets", scope="s", confirm=True)
    assert result.ok
    (warning,) = result.warnings
    assert warning.code == "PROFILE_WRONG_ENVIRONMENT" and "prod" in warning.message


def test_approving_profiles_that_serve_warns_nothing(s):
    assert (
        approve(s) and not s.dispatch("storage.approve_secrets", scope="s", confirm=True).warnings
    )


@pytest.mark.parametrize("op", ["storage.test", "storage.run"])
def test_a_run_checks_its_profiles_before_it_syncs(s, project, spawned, op):
    edit_pyproject(project, 'API = "erp"', 'API = "erpp"')
    approve(s)
    params = {"task": "probe"} if op == "storage.run" else {}
    err(s.dispatch(op, scope="s", **params), "PROFILE_NOT_FOUND")
    assert not spawned.calls  # no sync came first


def test_an_approved_task_gets_exactly_its_secrets(s, project, uv, spawned):
    approve(s)
    result = s.dispatch("storage.run", scope="s", task="probe")
    ok(result)
    *syncs, run = spawned.calls
    assert task_words(run, project, uv) == ["python", "probe.py"]
    assert run.env["API_SECRET"] == MARKER and run.env["API_HOST"] == "db1"
    assert not [k for k in run.env if k.upper().startswith("TOFT_")]
    for sync in syncs:  # toft's own sync never gets a secret
        assert not [k for k in sync.env if k.startswith("API_")]
        assert MARKER not in json.dumps(sync.env)
    assert MARKER in run.hide  # what the task prints is hidden
    assert MARKER not in text_of(result) + run_rows(s)


def test_lint_and_test_get_the_secrets_too(s, spawned):
    approve(s)
    ok(s.dispatch("storage.lint", scope="s"))
    assert spawned.last.env["API_SECRET"] == MARKER
    ok(s.dispatch("storage.test", scope="s"))
    assert spawned.last.env["API_SECRET"] == MARKER


def test_a_planted_secret_reaches_the_task_and_nothing_else(s, home, project, real_tasks, capsys):
    approve(s)
    capsys.readouterr()
    passed = s.dispatch("storage.run", scope="s", task="probe")
    ok(passed)
    shown = capsys.readouterr()
    seen = json.loads(shown.err.splitlines()[0])
    assert seen["hash"] == hashlib.sha256(MARKER.encode()).hexdigest()  # it got there
    assert seen["api"] == ["API_HOST", "API_SECRET"] and seen["toft"] == []
    assert "the secret is" in shown.err
    fail = "import os\nprint(os.environ['API_SECRET'])\nraise SystemExit(3)\n"
    (project / "fail.py").write_text(fail, encoding="utf-8")
    edit_pyproject(
        project, 'probe = "python probe.py"', 'probe = "python probe.py"\nfail = "python fail.py"'
    )
    failed = s.dispatch("storage.run", scope="s", task="fail")
    err(failed, "TASK_FAILED")
    shown_too = capsys.readouterr()
    status = s.dispatch("storage.project_status", scope="s")  # its outdated is uv's, faked
    everything = (
        (shown.out + shown.err + shown_too.out + shown_too.err + text_of(passed) + text_of(failed))
        + text_of(status)
        + capsys.readouterr().err
    )
    assert MARKER not in everything
    assert MARKER not in run_rows(s)
    s.close()  # its lock file is open until then
    assert MARKER.encode() not in every_byte(home)  # the project's files and toft's catalogs


def test_a_key_that_a_task_or_a_failed_test_prints_is_kept_nowhere(
    s, home, project, real_tasks, capsys
):
    """It has several lines, and they are shown one by one, some behind a mark of the program's."""
    lines = [f"MIIEvQIB{n}ADANBgkqhkiG9w0Kq3" for n in range(4)]
    key = "\n".join(["-----BEGIN PRIVATE KEY-----", *lines, "-----END PRIVATE KEY-----"])
    ok(s.dispatch("vault.edit", name="erp", secret=f"{key}\nüberall-Größe-77\n"))
    approve(s)
    code = "import os\nkey = os.environ['API_SECRET']\nprint(key)\n"
    code += "for line in key.splitlines():\n    print('E    |', line)\nraise SystemExit(key)\n"
    (project / "probe.py").write_text(code, encoding="utf-8")
    capsys.readouterr()
    failed = s.dispatch("storage.run", scope="s", task="probe")
    err(failed, "TASK_FAILED")
    shown = capsys.readouterr()
    assert "E    | <redacted>" in shown.err
    everything = shown.out + shown.err + text_of(failed) + run_rows(s)
    s.close()
    kept = every_byte(home)
    for part in (*lines, "überall", "berall-Gr", "e-77"):
        assert part not in everything and part.encode() not in kept, part


def test_without_the_vault_a_task_asking_for_secrets_is_not_available(home, project, spawned):
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        d.register(ARTIFACTS)
        ok(d.dispatch("storage.approve_secrets", scope="s", confirm=True))
        e = err(d.dispatch("storage.test", scope="s"), "NOT_AVAILABLE")
    assert "vault" in e.message and not spawned.calls


def test_a_project_asking_for_no_secret_runs_without_the_vault(home, spawned):
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        d.register(ARTIFACTS)
        root = home / "tenants/acme/files/s"
        edit_pyproject(root, 'API = "erp"', "")
        ok(d.dispatch("storage.test", scope="s"))
    assert not [k for k in spawned.last.env if k.startswith("API_")]


def test_a_debug_run_gets_the_approved_secrets(s, spawned, monkeypatch):
    monkeypatch.setattr(lifecycle, "port_taken", lambda port: False)  # the recorder runs nothing
    approve(s)
    result = s.dispatch("storage.debug", scope="s", task="probe")
    ok(result)
    assert spawned.last.env["API_SECRET"] == MARKER and MARKER in spawned.last.hide
    assert MARKER not in text_of(result) + run_rows(s)


# -- what names a profile --------------------------------------------------------------------------


def names(s: Session, profile: str) -> dict:
    return ok(s.read("storage.names_profile", profile=profile))


def test_a_project_names_the_profiles_approved_for_it(s, project):
    assert names(s, "erp") == {"named": [], "total": 0}  # asked for, and not approved
    approve(s)
    assert names(s, "ERP") == {"named": [{"type": "project", "name": "s"}], "total": 1}
    assert names(s, "er")["total"] == 0


def test_an_archived_project_runs_nothing_so_it_names_none(s, project):
    approve(s)
    ok(s.dispatch("storage.mark", scope="s", status="archived"))
    assert names(s, "erp")["total"] == 0
