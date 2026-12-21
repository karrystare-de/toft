"""The runtimes module from the command line (ticket 26, criterion 9): a list param takes several
values (words, a repeated flag, one JSON list), a required param left out is asked for in a
terminal, `--json` prints the report, `@last` names the last runtime, and Tab completes
runtime names, features and kits. Storage is the fake one (`conftest.fake_storage`)."""

from __future__ import annotations

import builtins
import json
import sys
from pathlib import Path

import pytest

from toft import modules
from toft.artifacts import MODULE as ARTIFACTS
from toft.cli import main
from toft.runs import MODULE as RUNS
from toft.runtimes import MODULE as RUNTIMES
from toft.sessions import MODULE as SESSIONS
from toft.tenants import MODULE as TENANTS

from .conftest import fake_storage


@pytest.fixture
def run(capsys, monkeypatch, storage, checkout, tenant):
    """`run(*argv)`: `toft --tenant acme ARGV`'s exit code, stdout and stderr, with toft's
    tenants, sessions, runs and artifacts modules, the runtimes module and the fake storage."""
    specs = (TENANTS, SESSIONS, RUNS, fake_storage(storage), ARTIFACTS, RUNTIMES)
    monkeypatch.setattr(modules, "MODULES", specs, raising=False)

    def call(*argv: str, tty: bool | None = None) -> tuple[int, str, str]:
        if tty is not None:
            monkeypatch.setattr(sys.stdin, "isatty", lambda: tty)
            monkeypatch.setattr(sys.stdout, "isatty", lambda: tty)
        code = main(list(argv) if argv[:1] == ("_complete",) else ["--tenant", "acme", *argv])
        out, err = capsys.readouterr()
        return code, out, err

    return call


def env_adds(storage) -> list[tuple[str, ...]]:
    return [p["features"] for op, _, p in storage.calls if op == "storage.env_add"]


def test_a_list_param_takes_words_a_repeated_flag_or_one_json_list(run, storage):
    code, out, err = run("runtimes", "create", "dev", "--features", "db", "--features", "dataset")
    assert code == 0, err
    code, _, err = run("runtimes", "install", "dev", "db[oracle]", "dataset")
    assert code == 0, err
    code, _, err = run("runtimes", "install", "dev", '["db[postgres]", "toolkit[csvdoctor]"]')
    assert code == 0, err
    code, _, err = run("runtimes", "install", "dev", "--kit", "fixedwidth", "--package", "attrs")
    assert code == 0, err
    assert env_adds(storage) == [
        ("db", "dataset"),
        ("db[oracle]", "dataset"),
        ("db[postgres]", "toolkit[csvdoctor]"),
        ("toolkit[fixedwidth]",),
    ]
    assert storage.last("storage.env_add")["packages"] == ("attrs",)
    code, _, err = run("runtimes", "uninstall", "dev", "db[oracle]", "--kit", "fixedwidth")
    assert code == 0, err
    assert storage.last("storage.env_remove")["features"] == ("db[oracle]", "toolkit[fixedwidth]")


def test_json_prints_the_report(run, storage):
    assert run("runtimes", "create", "dev", "--features", "db[oracle]")[0] == 0
    code, out, err = run("--json", "runtimes", "show", "dev")
    assert code == 0, err
    got = json.loads(out)
    assert got["status"] == "success"
    assert got["report"]["name"] == "dev" and got["report"]["features"] == ["db[oracle]"]
    code, out, _ = run("--json", "runtimes", "list")
    assert [r["name"] for r in json.loads(out)["report"]["runtimes"]] == ["dev"]
    code, out, _ = run("--json", "runtimes", "plugins", "--kind", "kit")
    assert "toolkit[fixedwidth]" in [r["feature"] for r in json.loads(out)["report"]["features"]]
    code, out, _ = run("--json", "runtimes", "show", "nope")
    assert code != 0 and json.loads(out)["errors"][0]["code"] == "RUNTIME_NOT_FOUND"


def test_a_missing_name_is_asked_for_in_a_terminal(run, storage, monkeypatch):
    assert run("runtimes", "create", "dev")[0] == 0
    asked = []
    monkeypatch.setattr(builtins, "input", lambda prompt="": asked.append(prompt) or "dev")
    code, out, err = run("runtimes", "show", tty=True)
    assert code == 0, err
    assert asked[0].startswith("name") and "dev" in out
    # off a terminal nothing is asked: the CLI says what is missing
    asked.clear()
    code, _, err = run("runtimes", "install", tty=False)
    assert code != 0 and asked == [] and "missing required parameter `NAME`" in err


def test_at_last_names_the_last_runtime_made_or_changed(run, storage):
    assert run("runtimes", "create", "dev")[0] == 0
    assert run("runtimes", "create", "erp")[0] == 0
    code, out, err = run("--json", "runtimes", "show", "@last")
    assert code == 0, err
    assert json.loads(out)["report"]["name"] == "erp"
    assert run("runtimes", "install", "dev", "--package", "attrs")[0] == 0
    code, out, _ = run("--json", "runtimes", "show", "@last")
    assert json.loads(out)["report"]["name"] == "dev"


def test_tab_completes_runtime_names_features_and_kits(run, storage):
    assert run("runtimes", "create", "dev")[0] == 0
    assert run("runtimes", "create", "erp")[0] == 0

    def offered(*words: str) -> list[str]:
        code, out, err = run("_complete", "--tenant", "acme", *words)
        assert code == 0 and err == ""
        return out.split()

    assert offered("runtimes", "show", "") == ["dev", "erp", "@last"]
    assert offered("runtimes", "install", "e") == ["erp"]
    assert offered("runtimes", "create", "x", "--features", "db") == [
        "db",
        "db[oracle]",
        "db[postgres]",
    ]
    assert offered("runtimes", "install", "dev", "--kit", "") == [
        "activemq",
        "csvdoctor",
        "fixedwidth",
    ]
    assert offered("runtimes", "uninstall", "dev", "--kit", "f") == ["fixedwidth"]
    # the maintenance operations name a runtime the same way, from the artifacts alone
    walked = []
    real_iterdir = Path.iterdir
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(Path, "iterdir", lambda self: walked.append(self) or real_iterdir(self))
        for op in ("doctor", "test", "remove", "reset"):
            assert offered("runtimes", op, "") == ["dev", "erp", "@last"], op
    assert not [p for p in walked if "runtimes" in p.parts], walked  # no runtime folder read
    # a plugin's name, each once (a plugin has a row per feature), internal ones too
    assert offered("runtimes", "test", "dev", "") == ["dataset", "db", "echo", "toolkit"]
    assert offered("runtimes", "test", "dev", "d") == ["dataset", "db"]


def test_at_last_finds_the_last_runtime_for_the_maintenance_operations(run, storage):
    assert run("runtimes", "create", "dev")[0] == 0
    assert run("runtimes", "create", "erp")[0] == 0
    code, out, err = run("--json", "runtimes", "doctor", "@last")
    assert code == 0, err
    assert json.loads(out)["report"]["name"] == "erp"
    code, out, err = run("--json", "runtimes", "remove", "@last", "--dry-run")
    assert code == 0, err
    assert json.loads(out)["report"]["name"] == "erp"
