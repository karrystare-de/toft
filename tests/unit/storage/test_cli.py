"""Storage in a terminal: every command takes --json, and the shell completes scope names."""

from __future__ import annotations

import json
import sys

import pytest

from toft.cli import main


@pytest.fixture
def run(capsys, monkeypatch, create):
    """`run(*argv)`: the CLI's exit code and what it printed, in tenant acme, with no
    terminal (so nothing asks)."""
    create("acme")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)

    def call(*argv: str) -> tuple[int, str, str]:
        code = main(list(argv))
        out, err = capsys.readouterr()
        return code, out, err

    return call


COMMANDS = [
    ("storage", "create", "work/q3", "--kind", "lake", "--purpose", "Q3"),
    ("storage", "show", "work/q3", "--size"),
    ("storage", "list", "--under", "work"),
    ("storage", "mark", "work/q3", "--status", "done"),
    ("storage", "rename", "work/q3", "q4", "--dry-run"),
    ("storage", "move", "work/q3", "--under", "old", "--dry-run"),
    ("storage", "path", "work/q3", "lake.toml"),
    ("storage", "search", "--name", "lake", "--scope", "work/q3"),
    ("storage", "trash", "work/q3", "--dry-run"),
    ("storage", "gc", "--dry-run"),
]


def test_every_storage_command_takes_json(run):
    for argv in COMMANDS:
        code, out, err = run("--json", *argv)
        assert code == 0, (argv, out, err)
        result = json.loads(out)
        assert result["status"] == "success" and result["operation"] == f"storage.{argv[1]}"
    code, out, _ = run("--json", "storage", "list")
    (scope,) = json.loads(out)["report"]["scopes"]
    assert (scope["name"], scope["kind"], scope["status"]) == ("work/q3", "lake", "done")


def test_a_refusal_comes_back_as_json_with_its_code_and_hint(run):
    code, out, _ = run("--json", "storage", "create", "py", "--kind", "runtime")
    assert code != 0
    (error,) = json.loads(out)["errors"]
    assert error["code"] == "KIND_RESERVED" and "toft runtimes create NAME" in error["hint"]


def test_the_shell_completes_scope_names(run):
    for name in ("work/q3", "work/q4", "erp"):
        assert run("storage", "create", name)[0] == 0

    def offered(*words: str) -> list[str]:
        code, out, err = run("_complete", *words)
        assert code == 0 and err == ""
        return out.split()

    # a scope field takes @last too: artifacts fills it with the last scope a run touched
    assert offered("storage", "show", "") == ["erp", "work/q3", "work/q4", "@last"]
    assert offered("storage", "trash", "w") == ["work/q3", "work/q4"]
    for op in ("mark", "rename", "move", "path"):
        assert offered("storage", op, "e") == ["erp"]
    assert offered("storage", "list", "--under", "") == ["erp", "work/q3", "work/q4", "@last"]
    assert "create" in offered("storage", "")


def test_every_storage_config_field_has_help():
    import dataclasses

    from toft.storage.configs import StorageConfig

    fields = dataclasses.fields(StorageConfig)
    assert fields and all(f.metadata.get("help") for f in fields)


def test_overwrite_points_at_if_exists_overwrite(run):
    assert run("storage", "create", "work")[0] == 0
    code, out, err = run("storage", "write-file", "work", "a.csv", "--overwrite")
    assert code == 2 and out == ""
    assert "unknown flag `--overwrite`" in err and "Did you mean `--if-exists overwrite`?" in err


def test_copy_in_takes_a_path_from_the_terminal(run, tmp_path):
    source = tmp_path / "drop" / "a.csv"
    source.parent.mkdir()
    source.write_bytes(b"id\n1\n")
    assert run("storage", "create", "work")[0] == 0
    code, out, err = run("--json", "storage", "copy-in", "work", str(source), "--path", "in/a.csv")
    assert code == 0, err
    report = json.loads(out)["report"]
    assert (report["path"], report["files"], report["bytes"]) == ("in/a.csv", 1, 5)
    code, _, err = run("storage", "copy-in", "work", str(source), "--overwrite")
    assert code == 2 and "Did you mean `--if-exists overwrite`?" in err
