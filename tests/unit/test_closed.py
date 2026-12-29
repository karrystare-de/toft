"""A home, a level or a scope that is closed to its person, as after one toft in a terminal opened
"as administrator": each command says so and how to take it back, and none ends in a traceback."""

from __future__ import annotations

import sys

import pytest

from toft.core.tenant import toft_home
from toft.testing import run_cli

BACK = "takeown /F" if sys.platform == "win32" else "chmod -R u+rwX"


@pytest.fixture
def cli(capsys, monkeypatch):
    def run(*argv: str) -> tuple[int, str]:
        code, out, err = run_cli(("--tenant", "acme", *argv), capsys, monkeypatch, tty=False)
        return code, out + err

    assert run_cli(("tenant", "create", "acme"), capsys, monkeypatch, tty=False)[0] == 0
    code, said = run("storage", "create", "work")
    assert code == 0, said
    return run


@pytest.mark.parametrize(
    "words",
    [
        ("today",),
        ("doctor",),
        ("tenant", "list"),
        ("tenant", "create", "beta"),
        ("storage", "list"),
    ],
    ids=" ".join,
)
def test_a_closed_home_is_said_to_be_one(cli, close, words):
    close(toft_home())
    code, said = cli(*words)
    assert code != 0 and "FOLDER_CLOSED" in said and BACK in said and str(toft_home()) in said
    assert "Traceback" not in said and "UNEXPECTED_ERROR" not in said


@pytest.mark.parametrize("words", [("today",), ("storage", "list")], ids=" ".join)
def test_closed_catalogs_too(cli, close, words):
    close(toft_home() / "tenants/acme/catalogs")
    code, said = cli(*words)
    assert code != 0 and "FOLDER_CLOSED" in said and BACK in said
    assert "Traceback" not in said and "UNEXPECTED_ERROR" not in said


def test_a_closed_scope_is_named_by_the_doctor_and_by_what_reads_it(cli, close):
    folder = toft_home() / "tenants/acme/files/work"
    (folder / "a.txt").write_text("needle", encoding="utf-8")
    close(folder)
    for words, code in (
        (("storage", "doctor"), "FOLDER_CLOSED"),
        (("storage", "browse", "work"), "FOLDER_UNREADABLE"),
        (("storage", "search", "--text", "needle"), "FILES_LEFT_OUT"),
        (("storage", "show", "work", "--size"), "SIZE_INCOMPLETE"),
        (("storage", "trash", "work"), "FOLDER_UNREADABLE"),
    ):
        _, said = cli(*words)
        assert code in said and BACK in said and str(folder) in said, words
    _, said = cli("backup", "create", "--dry-run")
    assert "BACKUP_LEFT_OUT" in said and "work: you may not look into its folder" in said
