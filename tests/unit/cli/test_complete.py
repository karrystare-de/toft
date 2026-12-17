"""Shell completion: `toft completion bash|zsh|powershell` prints a script that calls the hidden
`toft _complete WORDS...`, which offers modules, operations, flags, a Literal's choices and
known names, records no run and sweeps nothing."""

from __future__ import annotations

import shutil
import subprocess
import sys

import pytest

from toft import modules
from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec

from .conftest import DEMO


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
    assert complete("tenant", "") == ["archive", "create", "list", "show", "unarchive"]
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


def test_a_flag_typed_with_equals_completes_as_each_shell_sends_it(complete):
    assert complete("demo", "say", "--mode", "=", "") == ["loud", "soft"]  # bash: --mode=
    assert complete("demo", "say", "--mode", "=", "l") == ["loud"]
    assert complete("demo", "say", "--mode=l") == ["--mode=loud"]  # zsh, PowerShell


def test_names_complete_through_each_field_s_complete_type(acme, run, complete):
    run("tenant", "create", "old")
    run("tenant", "archive", "old")
    assert complete("tenant", "show", "") == ["acme", "old", "personal"]
    assert complete("--tenant", "") == ["acme", "personal"]  # archived tenants are left out
    assert complete("--tenant", "a") == ["acme"]
    assert complete("demo", "say", "--table", "") == ["customers", "orders"]  # kept ones
    assert complete("--tenant", "acme", "demo", "say", "--table", "c") == ["customers"]


def test_names_that_need_a_tenant_are_none_when_no_tenant_is_found(run, complete):
    assert complete("demo", "say", "--table", "") == []  # no tenant yet: no names, no error
    run("tenant", "create", "acme")
    assert complete("--tenant", "nope", "demo", "say", "--table", "") == []


def test_a_shortcut_is_offered_where_it_is_filled(acme, complete, monkeypatch):
    from toft.session import SHORTCUTS, Shortcut

    monkeypatch.setitem(SHORTCUTS, "@last", Shortcut(frozenset({"table"}), lambda d, c: "t"))
    assert complete("demo", "say", "--table", "") == ["customers", "orders", "@last"]
    assert complete("demo", "say", "--table", "@") == ["@last"]
    assert "@last" not in complete("tenant", "show", "")  # it names no tenant


def test_completion_records_no_run_and_writes_nothing(acme, complete, monkeypatch, tmp_path):
    kept: list[str] = []

    class Store:
        def started(self, **run) -> None:
            kept.append(run["operation"])

        def finished(self, result) -> None:
            pass

        def cancelled(self, run_id, reason) -> None:
            pass

    history = ModuleSpec("history", ModuleConfig, (), run_store=lambda tenant: Store())
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, DEMO, history), raising=False)
    home = tmp_path / "toft_home"
    before = sorted(p.relative_to(home).as_posix() for p in home.rglob("*"))
    for words in (("",), ("tenant", "show", ""), ("--tenant", ""), ("demo", "say", "--table", "")):
        complete(*words)
    assert kept == []
    assert sorted(p.relative_to(home).as_posix() for p in home.rglob("*")) == before


def test_completion_never_prints_a_traceback(complete, monkeypatch):
    from toft.cli import complete as completion

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(completion, "_candidates", broken)
    assert complete("demo", "") == []


@pytest.mark.parametrize(
    "shell,word", [("bash", "complete -"), ("zsh", "compdef"), ("powershell", "Register-")]
)
def test_completion_prints_a_script_for_each_shell(run, shell, word):
    code, out, _ = run("completion", shell)
    assert code == 0 and word in out and "toft _complete" in out


def test_the_zsh_script_loads_compinit_when_it_is_missing(run):
    out = run("completion", "zsh")[1]
    assert "autoload -U compinit" in out


def test_an_unknown_shell_names_the_ones_there_are(run):
    code, _, err = run("completion", "fish")
    assert code == 2 and "bash" in err and "powershell" in err


# Windows "bash" is the WSL launcher, not a POSIX bash for the completion script.
@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs POSIX bash")
def test_the_bash_script_passes_each_word(run):
    script = run("completion", "bash")[1]
    probe = (
        script
        + 'toft() { shift; for w in "$@"; do echo "[$w]"; done; }\n'
        + 'COMP_WORDS=(toft tenant ""); COMP_CWORD=2; _toft; printf "%s|" "${COMPREPLY[@]}"\n'
    )
    out = subprocess.run(["bash", "-c", probe], capture_output=True, text=True).stdout
    assert out == "[tenant]|[]|"
