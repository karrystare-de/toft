"""How the CLI spells things: one table of global flags, which the parser, the hints and
completion read, and which no field may be named like."""

from __future__ import annotations

from toft.cli.flags import GLOBALS, TOP_FLAGS, globals_of, operation_flags
from toft.core.params import GLOBAL_FLAG_NAMES, describe
from toft.session import operations


def test_the_flags_no_field_may_take_are_the_cli_s_global_flags():
    assert sorted(GLOBAL_FLAG_NAMES) == sorted(f.removeprefix("--") for f in TOP_FLAGS)


def test_a_command_that_runs_in_no_tenant_takes_no_tenant_flags():
    ops = {o.name: o for o in operations()}
    assert [g.name for g in globals_of([ops["tenant.list"]])] == ["json"]
    assert [g.name for g in globals_of([ops["demo.say"]])] == [g.name for g in GLOBALS]
    say = ops["demo.say"]
    flags = operation_flags(say, describe(say.params_cls))
    assert {"--color", "--display-name", "--tenant", "--json", "--help"} <= set(flags)
    assert "--version" not in flags and "TEXT" not in flags
