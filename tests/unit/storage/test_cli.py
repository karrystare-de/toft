"""Storage in a terminal: every command takes --json, and the shell completes scope names."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime

import pytest

from toft.cli import main
from toft.core.tenant import toft_home
from toft.session import operations
from toft.storage import trash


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


def test_trash_with_no_scope_lists_what_is_there_and_leaves_no_run(run, stored_runs, monkeypatch):
    (code, out, _), tenant = run("storage", "trash"), stored_runs.in_tenant("acme")
    assert (code, out.split()) == (0, ["trash:", "none", "trash_days:", "7"])
    for name in ("work", "old"):
        run("storage", "create", name)
    run("storage", "mkdir", "work", "raw")
    folder = json.loads(run("--json", "storage", "trash", "work", "raw")[1])["report"]["trash_id"]
    scope = json.loads(run("--json", "storage", "trash", "old")[1])["report"]["trash_id"]
    before, at = len(tenant()), datetime.now(UTC)
    held = type("Held", (datetime,), {"now": classmethod(lambda cls, tz=None: at)})
    monkeypatch.setattr(trash, "datetime", held)  # a second more is another `age`
    code, out, _ = run("storage", "trash", "--json")
    result = json.loads(out)
    assert (code, result["operation"]) == (0, "storage.trash_list")
    assert [
        (i["trash_id"], i["scope"], i["path"], i["kind"], i["size"], i["days_left"])
        for i in result["report"]["trash"]
    ] == [(folder, "work", "raw", "folder", "0 B", 7), (scope, "old", None, "scope", "0 B", 7)]
    listed, table = run("storage", "trash-list", "--json"), run("storage", "trash")[1]
    assert json.loads(listed[1])["report"] == result["report"]
    assert folder in table and "days_left" in table and "bytes" not in table
    assert len(tenant()) == before
    code, out, _ = run("--json", "storage", "trash", "--dry-run")  # a scope left out by mistake
    assert code != 0 and json.loads(out)["errors"][0]["code"] == "INVALID_PARAMS"


def test_the_help_of_trash_says_that_it_lists_too(run, capsys):
    with pytest.raises(SystemExit):
        main(["storage", "trash", "--help"])
    assert "with nothing after it lists what is in it" in " ".join(capsys.readouterr().out.split())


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


def test_the_shell_completes_the_ids_of_the_trash(run):
    def offered(*words: str) -> list[str]:
        code, out, err = run("_complete", *words)
        assert code == 0 and err == ""
        return out.split()

    ids = []
    for name in ("work", "old"):
        run("storage", "create", name)
        ids.append(json.loads(run("--json", "storage", "trash", name)[1])["report"]["trash_id"])
    assert sorted(offered("storage", "gc", "--only", "")) == sorted(ids)
    assert offered("storage", "gc", "--only", ids[0], "--only", ids[1][:-1]) == [ids[1]]
    assert sorted(offered("storage", "restore", "")) == sorted(ids)


def test_the_shell_completes_a_path_a_folder_at_a_time(run):
    """A folder ends in `/`, so the next Tab lists what is in it; a dotted name comes once
    its dot is typed."""
    assert run("storage", "create", "work")[0] == 0
    for path in ("raw/2026/a.csv", "raw/b.csv", "raw x.csv", ".hidden/c.csv"):
        file = toft_home() / "tenants/acme/files/work" / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"1")

    def offered(*words: str) -> list[str]:
        code, out, err = run("_complete", *words)
        assert code == 0 and err == ""
        return [line for line in out.splitlines() if line]

    for op in ("path", "write-file", "mkdir"):
        assert offered("storage", op, "work", "") == ["raw x.csv", "raw/"]
        assert offered("storage", op, "work", "raw/") == ["raw/2026/", "raw/b.csv"]
        assert offered("storage", op, "work", "raw/2") == ["raw/2026/"]
        assert offered("storage", op, "work", ".") == [".hidden/"]
    assert offered("storage", "trash", "work", "raw/b") == ["raw/b.csv"]
    assert offered("storage", "copy-in", "work", "a.csv", "--path", "raw/2") == ["raw/2026/"]
    for bad in ("nope/", "../", "raw/b.csv/", "/"):
        assert offered("storage", "path", "work", bad) == []
    assert offered("storage", "path", "nope", "") == []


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
    code, out, _ = run("--json", "storage", "copy-in", "work", str(source), "--path", "2026/")
    assert code == 0 and json.loads(out)["report"]["path"] == f"2026/{source.name}"
    code, _, err = run("storage", "copy-in", "work", str(source), "--overwrite")
    assert code == 2 and "Did you mean `--if-exists overwrite`?" in err


def test_every_storage_operation_has_a_whole_sentence_of_help():
    # the help is the docstring's first line, in the CLI and above a form of the console
    said = {o.name: o.help for o in operations() if o.name.startswith("storage.") and not o.hidden}
    assert "storage.uv" in said
    assert [name for name, help in said.items() if not help.endswith(".")] == []
