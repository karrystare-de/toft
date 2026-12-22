"""The vault on the command line (ticket 19, criteria 1 and 12): the hidden secret prompt,
KEY=VALUE settings, completion of profile names with @last and of platforms, --json, and
export's and import's passphrase prompts."""

from __future__ import annotations

import builtins
import getpass
import importlib
import json
import sys
from collections.abc import Callable

import pytest

import toft_echo
from toft import modules
from toft.cli import main
from toft.testing import MemorySecrets, inline_session
from toft.vault.configs import VaultConfig

from .conftest import SECRET

type Run = Callable[..., tuple[int, str, str]]


@pytest.fixture
def run(capsys) -> Run:
    def call(*argv: str) -> tuple[int, str, str]:
        code = main(list(argv))
        out, err = capsys.readouterr()
        return code, out, err

    return call


@pytest.fixture
def secrets(run, monkeypatch) -> MemorySecrets:
    """The CLI on tenant acme with echo, through inline sessions that share one memory store
    (the root conftest's keyring keeps nothing)."""
    assert run("tenant", "create", "acme")[0] == 0
    monkeypatch.setattr(modules, "MODULES", (*modules.MODULES, toft_echo.MODULE))
    store = MemorySecrets()
    cli_main = importlib.import_module("toft.cli.main")  # the module: the package's main is
    real = cli_main.runner_for  # the function

    def runner_for(needs_tenant, args):
        if not needs_tenant:
            return real(needs_tenant, args)
        return inline_session(
            args.tenant or "acme",
            modules=(toft_echo.MODULE,),
            environment=args.environment,
            vault=VaultConfig(secret_store=store),
        )

    monkeypatch.setattr(cli_main, "runner_for", runner_for)
    return store


def tty(monkeypatch, on: bool = True) -> None:
    monkeypatch.setattr(sys.stdin, "isatty", lambda: on)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: on)


def no_clear_prompt(monkeypatch) -> None:
    monkeypatch.setattr(builtins, "input", lambda p="": pytest.fail(f"asked in the clear: {p}"))


def test_the_secret_is_asked_hidden_in_a_terminal(secrets, monkeypatch, run):
    tty(monkeypatch)
    hidden: list[str] = []
    monkeypatch.setattr(getpass, "getpass", lambda p="": hidden.append(p) or SECRET)
    no_clear_prompt(monkeypatch)
    code, out, err = run("vault", "add", "erp", "--platform", "echo", "--tag", "dev")
    assert code == 0, out + err
    (label,) = hidden
    assert label.startswith("secret (") and label.endswith("[Enter for none]: ")
    assert "has_secret: yes" in out and "note" not in out
    assert SECRET not in out + err
    assert list(secrets.entries) == [("toft/acme", json.loads(show(run, "erp"))["id"])]
    assert list(secrets.entries.values()) == [SECRET]

    hidden.clear()  # edit: `--secret -` asks again, hidden
    monkeypatch.setattr(getpass, "getpass", lambda p="": hidden.append(p) or SECRET + "2")
    code, out, err = run("vault", "edit", "erp", "--secret", "-", "--json")
    assert code == 0, out + err
    assert hidden == ["secret: "] and json.loads(out)["report"]["changed"] == ["secret"]
    assert list(secrets.entries.values()) == [SECRET + "2"] and SECRET not in out + err


def show(run: Run, name: str) -> str:
    code, out, err = run("vault", "show", name, "--json")
    assert code == 0, out + err
    return json.dumps(json.loads(out)["report"])


def test_enter_at_the_prompt_and_no_terminal_add_a_profile_without_a_secret(
    secrets, monkeypatch, run
):
    tty(monkeypatch)
    monkeypatch.setattr(getpass, "getpass", lambda p="": "")
    code, out, err = run("vault", "add", "erp", "--platform", "echo")
    assert code == 0, out + err
    assert "has_secret: no" in out and "toft vault edit erp --secret -" in out

    tty(monkeypatch, on=False)
    monkeypatch.setattr(getpass, "getpass", lambda p="": pytest.fail("asked without a terminal"))
    code, out, err = run("vault", "add", "wh", "--platform", "echo", "--json")
    assert code == 0, out + err
    report = json.loads(out)["report"]
    assert report["has_secret"] is False and "--secret -" in report["note"]
    assert secrets.entries == {}


def test_settings_and_connector_take_key_value_flags(secrets, monkeypatch, run):
    tty(monkeypatch, on=False)
    code, out, err = run(
        "vault", "add", "erp", "--platform", "echo",
        "--settings", "host=db1", "--settings", "port=1521", "--settings", "ssl=true",
        "--connector", "retries=3", "--tag", "dev", "--json",
    )  # fmt: skip
    assert code == 0, out + err
    report = json.loads(out)["report"]
    assert report["settings"] == {"host": "db1", "port": 1521, "ssl": True}
    assert report["connector"] == {"retries": 3} and report["environment"] == "dev"
    code, out, err = run("vault", "edit", "erp", "--settings", "port=null", "--json")
    assert code == 0, out + err
    assert json.loads(out)["report"]["settings"] == {"host": "db1", "ssl": True}

    code, out, err = run("vault", "add", "x", "--platform", "echo", "--settings", "pwd=s3cr3tv")
    assert code != 0 and "SECRET_IN_SETTINGS" in out + err and "s3cr3tv" not in out + err


def test_platform_and_profile_names_complete_with_last(secrets, monkeypatch, run):
    tty(monkeypatch, on=False)
    assert run("vault", "add", "erp", "--platform", "echo")[0] == 0
    assert run("vault", "add", "warehouse", "--platform", "echo")[0] == 0

    def complete(*words: str) -> list[str]:
        code, out, err = run("_complete", *words)
        assert code == 0, err
        return out.split()

    # echo's, httpapi's, then db's: each module's connector configs name the platforms a
    # profile is on
    owned = ["echo", "http", "oracle", "postgres", "sqlite"]
    assert complete("vault", "add", "x", "--platform", "") == owned  # no @last: not one
    for op in ("show", "test", "archive"):
        assert complete("vault", op, "") == ["erp", "warehouse", "@last"], op
    ops = complete("vault", "")
    every = ["add", "archive", "doctor", "edit", "export", "import", "list", "show", "test"]
    assert ops == every  # the answers and vault.platforms are hidden
    code, out, err = run("vault", "show", "@last", "--json")
    assert code == 0, out + err
    assert json.loads(out)["report"]["name"] == "warehouse"


def test_every_vault_command_takes_json(secrets, monkeypatch, run, tmp_path, fast_kdf):
    tty(monkeypatch, on=False)
    assert run("vault", "add", "erp", "--platform", "echo", "--json")[0] == 0
    out_file = tmp_path / "v.tftvault"
    for argv in (
        ("vault", "show", "erp"),
        ("vault", "list"),
        ("vault", "test", "erp"),
        ("vault", "doctor"),
        ("vault", "edit", "erp", "--tag", "dev"),
        ("vault", "export", "--path", str(out_file), "--passphrase", "pass-word-9"),
        ("vault", "import", "--path", str(out_file), "--passphrase", "pass-word-9",
         "--on-conflict", "skip"),
        ("vault", "archive", "erp"),
    ):  # fmt: skip
        code, out, err = run(*argv, "--json")
        assert code == 0, (argv, out, err)
        assert json.loads(out)["operation"] == f"vault.{argv[1]}"


def test_vault_test_on_the_command_line(secrets, monkeypatch, run):
    tty(monkeypatch, on=False)
    assert run("vault", "add", "erp", "--platform", "echo")[0] == 0
    code, out, err = run("vault", "test", "erp", "--json")
    assert code == 0, out + err
    report = json.loads(out)["report"]
    assert (report["name"], report["platform"], report["ok"]) == ("erp", "echo", True)
    code, out, err = run("vault", "test", "erp")
    assert code == 0 and "ok: yes" in out, out + err


def test_export_asks_for_its_passphrase_hidden_and_twice(
    secrets, monkeypatch, run, tmp_path, fast_kdf
):
    tty(monkeypatch)
    monkeypatch.setattr(getpass, "getpass", lambda p="": SECRET)
    assert run("vault", "add", "erp", "--platform", "echo")[0] == 0
    hidden: list[str] = []
    monkeypatch.setattr(getpass, "getpass", lambda p="": hidden.append(p) or "pass-word-9")
    no_clear_prompt(monkeypatch)
    out_file = tmp_path / "v.tftvault"
    code, out, err = run("vault", "export", "--path", str(out_file))
    assert code == 0, out + err
    label, again = hidden  # typed twice: a typo would seal it with a passphrase nobody knows
    assert label.startswith("passphrase (") and "[Enter for none]" not in label  # required
    assert again == "passphrase (again): "
    assert "profiles: 1" in out and "pass-word-9" not in out + err and SECRET not in out + err
    assert out_file.read_bytes().startswith(b"TFTVAULT")
    code, out, err = run("vault", "export", "--path", str(out_file))  # asked again
    assert code != 0 and "FILE_EXISTS" in out + err and "--path NEW_FILE" in out + err
    code, out, err = run("vault", "export", "--path", str(tmp_path / "x"), "--json")
    error = json.loads(out)["errors"][0]  # --json asks nothing: a required value is missing
    assert code == 2 and error["code"] == "INVALID_PARAMS" and "passphrase" in error["message"]


def test_import_asks_for_a_passphrase_an_old_export_does_without(
    secrets, monkeypatch, run, tmp_path, fast_kdf
):
    tty(monkeypatch)
    monkeypatch.setattr(getpass, "getpass", lambda p="": SECRET)
    assert run("vault", "add", "erp", "--platform", "echo")[0] == 0
    monkeypatch.setattr(getpass, "getpass", lambda p="": "pass-word-9")
    out_file = tmp_path / "v.tftvault"
    assert run("vault", "export", "--path", str(out_file))[0] == 0
    assert run("vault", "archive", "erp")[0] == 0
    hidden: list[str] = []
    monkeypatch.setattr(getpass, "getpass", lambda p="": hidden.append(p) or "pass-word-9")
    no_clear_prompt(monkeypatch)
    code, out, err = run("vault", "import", "--path", str(out_file))
    assert code == 0, out + err
    (label,) = hidden
    assert label.startswith("passphrase (") and label.endswith("[Enter for none]: ")
    assert "erp" in out and "pass-word-9" not in out + err and SECRET not in out + err
    code, out, err = run("vault", "import", "--path", str(out_file), "--dry-run")
    assert code == 5 and "PROFILE_EXISTS" in out + err and "--on-conflict" in out + err
    code, out, err = run("vault", "import", "--path", str(out_file), "--json")
    error = json.loads(out)["errors"][0]  # --json asks nothing
    assert code != 0 and error["code"] == "PASSPHRASE_REQUIRED"
    old = tmp_path / "old.json"
    entry = {"name": "dev", "platform": "echo", "params": {"host": "db1"}, "rebind_required": True}
    doc = {"format": "toft.vault.profiles", "schema_version": 1, "profiles": [entry]}
    old.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setattr(getpass, "getpass", lambda p="": "")  # Enter: none
    code, out, err = run("vault", "import", "--path", str(old))
    assert code == 0 and "NEEDS_SECRET" in out + err, out + err
    assert "toft vault edit dev --secret -" in out + err
