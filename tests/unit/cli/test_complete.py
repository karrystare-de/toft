"""Shell completion: `toft completion bash|zsh|powershell` prints a script that calls the hidden
`toft _complete WORDS...`, which offers modules, operations, flags, a Literal's choices and
known names, records no run and sweeps nothing."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from toft import modules
from toft.contracts import ExecutionResult
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import ModuleSpec, RunLog, RunStart, Shortcut

from .conftest import DEMO, MANAGING, fill_shortcut


@pytest.fixture
def complete(run):
    def offered(*words: str) -> list[str]:
        code, out, err = run("_complete", *words)
        assert code == 0 and err == ""
        return out.split()

    return offered


def test_the_top_level_offers_groups_commands_and_global_flags(complete):
    top = complete("")
    assert {"tenant", "sessions", "demo", "completion", "--json", "--tenant"} <= set(top)
    assert "_complete" not in top
    assert complete("te") == ["tenant"]
    assert complete("--json", "tenant", "") == complete("tenant", "")


def test_a_group_offers_its_operations_and_their_dashed_names_once_a_dash_is_typed(complete):
    offered = ["archive", "create", "list", "promote", "set_promote_words", "settings", "show"]
    assert complete("tenant", "") == [*offered, "unarchive", "undo_settings"]
    assert complete("tenant", "set-") == ["set-promote-words"]

    ops = complete("demo", "")
    assert "fetch_many" in ops and "fetch-many" not in ops
    assert "peek" not in ops and "helper" not in ops  # hidden, child-only
    assert complete("demo", "fetch-") == ["fetch-many"]
    assert complete("demo", "fetch-many", "--") == complete("demo", "fetch_many", "--")


def test_an_operation_offers_its_flags_and_a_literal_s_choices(complete):
    flags = complete("demo", "say", "--")
    assert {"--color", "--times", "--display-name", "--mode", "--json", "--help"} <= set(flags)
    assert "--text" not in flags
    assert complete("demo", "say", "--mode", "") == ["loud", "soft"]
    assert complete("demo", "say", "hi", "--color", "r") == ["red"]
    assert complete("demo", "install", "--dry") == ["--dry-run"]
    assert complete("demo", "install", "--no-") == ["--no-dry-run"]


def test_a_tenant_command_offers_no_tenant_flags(complete):
    flags = complete("tenant", "show", "--")
    assert "--json" in flags and "--help" in flags
    assert "--tenant" not in flags and "--environment" not in flags
    assert "--tenant" in complete("demo", "rows", "--")


def test_a_flag_typed_with_equals_completes_as_each_shell_sends_it(complete):
    assert complete("demo", "say", "--mode", "=", "") == ["loud", "soft"]  # bash: --mode=
    assert complete("demo", "say", "--mode", "=", "l") == ["loud"]
    assert complete("demo", "say", "--mode=l") == ["--mode=loud"]  # zsh, PowerShell


def test_names_complete_through_each_field_s_complete_type(acme, run, complete):
    run("tenant", "create", "old")
    run("tenant", "archive", "old")
    assert complete("tenant", "show", "") == ["acme", "old", "personal"]
    assert complete("tenant", "settings", "") == ["acme", "old", "personal"]
    assert complete("tenant", "set-promote-words", "a") == ["acme"]
    assert complete("tenant", "set-promote-words", "acme", "") == []  # never a word
    assert complete("--tenant", "") == ["acme", "personal"]  # archived tenants are left out
    assert complete("--tenant", "a") == ["acme"]
    assert complete("demo", "say", "--table", "") == ["customers", "orders"]  # kept ones
    assert complete("--tenant", "acme", "demo", "say", "--table", "c") == ["customers"]


def test_a_name_that_a_value_follows_completes_up_to_its_equals_sign(acme, complete):
    """`--var since=`: the value is the person's to type."""
    offered = complete("demo", "vary", "--var", "")
    assert offered and all(name.endswith("=") for name in offered)
    assert complete("demo", "vary", "--var", offered[0]) == [offered[0]]
    assert complete("demo", "vary", "--var", f"{offered[0]}2") == []


def test_names_that_need_a_tenant_are_none_when_no_tenant_is_found(run, complete):
    assert complete("demo", "say", "--table", "") == []  # no tenant yet: no names, no error
    run("tenant", "create", "acme")
    assert complete("--tenant", "nope", "demo", "say", "--table", "") == []


def test_a_shortcut_is_offered_where_it_is_filled(acme, complete, monkeypatch):
    fill_shortcut(monkeypatch, "@last", Shortcut({"table"}, lambda d, c: "t"))
    assert complete("demo", "say", "--table", "") == ["customers", "orders", "@last"]
    assert complete("demo", "say", "--table", "@") == ["@last"]
    assert "@last" not in complete("tenant", "show", "")  # it names no tenant


class Store:
    """A run store that keeps the operations it is told of, and no log."""

    max_log_bytes = 0

    def __init__(self) -> None:
        self.operations: list[str] = []

    def started(self, run: RunStart) -> None:
        self.operations.append(run.operation)

    def finished(self, result: ExecutionResult, *, log: RunLog | None = None) -> None:
        pass

    def cancelled(self, run_id: str, reason: str, *, log: RunLog | None = None) -> None:
        pass


def test_completion_records_no_run_and_writes_nothing(acme, complete, monkeypatch, tmp_path):
    store = Store()
    history = ModuleSpec("history", ModuleConfig, (), run_store=lambda tenant, config: store)
    monkeypatch.setattr(modules, "MODULES", (*MANAGING, DEMO, history), raising=False)
    home = tmp_path / "toft_home"
    before = sorted(p.relative_to(home).as_posix() for p in home.rglob("*"))
    for words in (("",), ("tenant", "show", ""), ("--tenant", ""), ("demo", "say", "--table", "")):
        complete(*words)
    assert store.operations == []
    assert sorted(p.relative_to(home).as_posix() for p in home.rglob("*")) == before


def test_a_name_list_that_cannot_run_offers_nothing(acme, complete, monkeypatch):
    from toft.cli import complete as completion

    def no_tenant(*args, **kwargs):
        raise HandlerError(ErrorCategory.NOT_FOUND, "TENANT_NOT_FOUND", "no tenant", "Make one.")

    monkeypatch.setattr(completion, "Session", no_tenant)
    assert complete("demo", "say", "--table", "") == []


def test_a_bug_in_completion_is_one_quiet_line_never_a_traceback(run, monkeypatch):
    from toft.cli import complete as completion

    def broken(*args, **kwargs):
        raise RuntimeError("boom S3CRET")

    monkeypatch.setattr(completion, "_candidates", broken)
    code, out, err = run("_complete", "demo", "")
    assert code == 1 and out == "" and "Traceback" not in err
    assert err.startswith("toft _complete: RuntimeError at ") and "S3CRET" not in err
    assert len(err.splitlines()) == 1  # the scripts send it to /dev/null


def cli_output(*argv: str) -> bytes:
    """What `toft ARGV...` prints, as bytes: the CLI run in a new process."""
    cli = "import sys; from toft.cli import main; sys.exit(main())"
    done = subprocess.run([sys.executable, "-c", cli, *argv], capture_output=True, check=True)
    return done.stdout


def test_completion_prints_unix_line_ends_on_every_os():
    assert cli_output("_complete", "tenant", "") == (
        b"archive\ncreate\nlist\npromote\nset_promote_words\nsettings\nshow\n"
        b"unarchive\nundo_settings\n"
    )
    for shell in ("bash", "zsh"):
        assert b"\r" not in cli_output("completion", shell)


@pytest.mark.parametrize(
    "shell,word", [("bash", "complete -"), ("zsh", "compdef"), ("powershell", "Register-")]
)
def test_completion_prints_a_script_for_each_shell(run, shell, word):
    code, out, _ = run("completion", shell)
    assert code == 0 and word in out and "toft _complete" in out


def test_the_zsh_script_loads_compinit_when_it_is_missing(run):
    out = run("completion", "zsh")[1]
    assert "autoload -U compinit" in out


def test_a_value_toft_has_no_names_for_gets_the_shell_s_file_completion(run):
    """An outside path (files' --outside, copy-in's SOURCE) has no names: `_complete` offers
    none, and each shell then completes a path itself. bash's `-o default` and PowerShell
    do so already; zsh needs `_files`."""
    scripts = {shell: run("completion", shell)[1] for shell in ("bash", "zsh")}
    assert "complete -o default" in scripts["bash"]
    assert "(( ${#c} )) && compadd -a c || _files" in scripts["zsh"]


def test_an_unknown_shell_names_the_ones_there_are(run):
    code, _, err = run("completion", "fish")
    assert code == 2 and "bash" in err and "powershell" in err


def posix_bash() -> str | None:
    """A POSIX bash: on Windows, Git's (`bash` in System32 is the WSL launcher)."""
    found = shutil.which("bash")
    if sys.platform != "win32":
        return found
    if found and "system32" not in found.lower():
        return found
    git = shutil.which("git")
    for root in Path(git).parents if git else ():
        for bash in (root / "bin" / "bash.exe", root / "usr" / "bin" / "bash.exe"):
            if bash.is_file():
                return str(bash)
    return None


BASH = posix_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="needs a POSIX bash (Git's, on Windows)")


@needs_bash
def test_the_bash_script_passes_each_word(run):
    script = run("completion", "bash")[1]
    probe = (
        script
        + 'toft() { shift; for w in "$@"; do echo "[$w]"; done; }\n'
        + 'COMP_WORDS=(toft tenant ""); COMP_CWORD=2; _toft; printf "%s|" "${COMPREPLY[@]}"\n'
    )
    out = subprocess.run([BASH, "-c", probe], capture_output=True, text=True).stdout
    assert out == "[tenant]|[]|"


@needs_bash
def test_the_bash_script_adds_no_space_after_an_equals_sign(run):
    """A shell adds one after the only name there is, and `since= 2026` is two words."""
    script = run("completion", "bash")[1]
    probe = (
        script
        + 'compopt() { echo "compopt $1 $2"; }\n'
        + 'toft() { echo "${NAMES}"; }\n'
        + 'COMP_WORDS=(toft x ""); COMP_CWORD=2\n'
        + "NAMES='since='; _toft; NAMES='since'; _toft\n"
    )
    out = subprocess.run([BASH, "-c", probe], capture_output=True, text=True).stdout
    assert out == "compopt -o nospace\n"


@needs_bash
def test_the_bash_script_completes_through_the_real_cli(run):
    """The script, the CLI and the shell together: each candidate arrives whole (no `\\r`)."""
    script = run("completion", "bash")[1]
    probe = (
        script
        + 'toft() { "$TOFT_PY" -c "$TOFT_CLI" "$@"; }\n'
        + 'COMP_WORDS=(toft tenant ""); COMP_CWORD=2; _toft; printf "[%s]" "${COMPREPLY[@]}"\n'
    )
    env = {
        **os.environ,
        "TOFT_PY": Path(sys.executable).as_posix(),
        "TOFT_CLI": "import sys; from toft.cli import main; sys.exit(main())",
    }
    out = subprocess.run([BASH, "-c", probe], capture_output=True, env=env).stdout
    assert out == (
        b"[archive][create][list][promote][set_promote_words][settings][show]"
        b"[unarchive][undo_settings]"
    )
