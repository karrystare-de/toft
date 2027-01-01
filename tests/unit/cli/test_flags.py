"""How the CLI spells things: one table of global flags, which the parser, the hints and
completion read, and which no field may be named like."""

from __future__ import annotations

import json

import pytest

from toft.cli.flags import GLOBALS, TOP_FLAGS, globals_of, operation_flags
from toft.core.params import GLOBAL_FLAG_NAMES, describe
from toft.session import operations


def test_the_flags_no_field_may_take_are_the_cli_s_global_flags():
    assert sorted(GLOBAL_FLAG_NAMES) == sorted(f.removeprefix("--") for f in TOP_FLAGS)


def test_a_field_may_have_a_flag_of_another_name(run, acme, capsys):
    """`vars` is what a notebook gives whole, and `--var` what a command gives one of."""
    code, out, _ = run("demo", "vary", "--var", "since=2026-03-01", "--var", "n=2", "--json")
    assert code == 0
    assert json.loads(out)["report"] == {"vars": {"since": "2026-03-01", "n": 2}}
    with pytest.raises(SystemExit):
        run("demo", "vary", "--help")
    assert "--var KEY=VALUE" in capsys.readouterr().out
    code, _, err = run("demo", "vary", "--var", "MARKER-VALUE")
    assert code == 2
    assert "`--var`" in err and "--var KEY=VALUE" in err and "--vars" not in err
    assert "MARKER-VALUE" not in err
    code, _, err = run("demo", "vary", "--vars", "n=2")
    assert code == 2 and "--var" in err


def test_a_command_that_runs_in_no_tenant_takes_no_tenant_flags(specs):
    ops = {o.name: o for o in operations(specs)}
    assert [g.name for g in globals_of([ops["tenant.list"]])] == ["json"]
    assert [g.name for g in globals_of([ops["demo.say"]])] == [g.name for g in GLOBALS]
    say = ops["demo.say"]
    flags = operation_flags(say, describe(say.params_cls))
    assert {"--color", "--display-name", "--tenant", "--json", "--help"} <= set(flags)
    assert "--version" not in flags and "TEXT" not in flags
