"""transfer on the command line: a file as DIR/NAME, profile names completing, a missing param
asked for in a terminal, a private key piped in, and `--json`."""

from __future__ import annotations

import io
import json
import sys

import pytest

from toft.testing import answer_prompts

from .conftest import SECRET
from .fakes import KEY
from .test_credentials import BODY, KEY_TEXT


@pytest.fixture
def bank(cli, server) -> str:
    code, out, err = cli("vault", "add", "bank", "--platform", "sftp", "--settings",
                         "host=sftp.test", "--settings", "user=ann", "--settings",
                         f"fingerprint={KEY.fingerprint}", "--secret", SECRET)  # fmt: skip
    assert code == 0, out + err
    server.files = {"out/a_1.csv": b"id\n1\n", "out/a_2.csv": b"id\n2\n", "/top.csv": b"id\n3\n"}
    return "bank"


def test_the_first_steps_as_they_are_typed(cli, server):
    settings = ("--settings", "host=sftp.test", "--settings", "user=ann")
    given = ("--platform", "sftp", *settings, "--secret", SECRET)
    code, out, err = cli("vault", "add", "bank", *given)
    assert code == 0, out + err
    code, out, err = cli("vault", "test", "bank")
    assert code != 0 and "HOST_KEY_UNKNOWN" in err and KEY.fingerprint in err
    fix = f"vault edit bank --settings fingerprint={KEY.fingerprint}"
    assert f"toft --tenant acme {fix}" in " ".join(err.split())
    assert cli(*fix.split())[0] == 0
    code, out, err = cli("vault", "test", "bank")
    assert code == 0 and "/home/ann" in out, err


def test_a_file_is_named_dir_name(cli, server, bank):
    assert cli("storage", "create", "raw")[0] == 0
    code, out, err = cli("transfer", "download", bank, "out/a_*.csv", "--to-scope", "raw")
    assert code == 0, out + err
    assert server.steps("open") == ["out/a_1.csv", "out/a_2.csv"]
    code, out, err = cli("transfer", "fetch-all", bank, "/top.csv")
    assert code == 0 and "3" in out, err
    assert server.steps("open")[-1] == "/top.csv"
    code, out, err = cli("transfer", "fetch-all", bank, "a_1.csv", "--dir", "out")
    assert code == 0, err
    code, out, err = cli("transfer", "fetch-all", bank, "out/")
    assert code == 2 and "INVALID_ARGS" in err


def test_a_folder_is_listed_by_its_name(cli, server, bank):
    code, out, err = cli("transfer", "list", bank, "out", "--name", "a_*")
    assert code == 0 and "a_1.csv" in out and "2026-12-02T12:00:00Z" in out, err
    code, out, err = cli("--json", "transfer", "list", bank, "nope")
    assert code != 0 and json.loads(out)["errors"][0]["code"] == "REMOTE_NOT_FOUND"


def test_profiles_complete_and_the_hidden_operation_is_not_listed(cli, bank):
    assert cli("_complete", "transfer", "list", "")[1].split() == ["bank", "@last"]
    shown = cli("_complete", "transfer", "")[1]
    assert "download" in shown and "connector_schema" not in shown


def test_a_missing_param_is_asked_for_in_a_terminal(cli, server, bank, monkeypatch):
    asked = answer_prompts(monkeypatch, "bank", "a_1.csv")
    code, out, err = cli("transfer", "fetch-all", "--dir", "out", tty=True)
    assert code == 0, out + err
    assert [p.split(" ")[0] for p in asked] == ["profile", "name"]


def test_a_private_key_is_piped_in_whole(cli, server, bank, monkeypatch):
    piped = io.TextIOWrapper(io.BytesIO(KEY_TEXT.encode()), encoding="cp1252")
    monkeypatch.setattr(sys, "stdin", piped)
    code, out, err = cli("vault", "edit", bank, "--secret", "-")
    assert code == 0, out + err
    code, out, err = cli("vault", "test", bank)
    assert code == 0 and "private key" in out and BODY not in out + err
    assert server.credentials[-1].text == KEY_TEXT
