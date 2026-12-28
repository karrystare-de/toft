"""How the CLI spells things: the global flags every command takes (one table: the parser,
the hints and completion read it), a field as a flag (`--display-name`) or a positional word
(`NAME`), and the flags each operation takes."""

from __future__ import annotations

import argparse
import dataclasses
from collections.abc import Iterable
from dataclasses import dataclass

from toft.core.config import union_members
from toft.core.params import GLOBAL_FLAG_NAMES, FieldInfo, is_option_block
from toft.dispatch import OperationInfo, may_delete

HELP = "--help"
VERSION = "--version"  # the top level's only
PASS_ON = "--"  # every word after it goes to the tool an operation passes words on to
CONFIRM = "--confirm"  # yes to what `cli.deleting` asks: the command line's own, no param


@dataclass(frozen=True)
class GlobalFlag:
    """A flag every command takes, before or after its operation. `in_tenant`: only the
    commands that run in a tenant take it (the tenant commands run without one)."""

    name: str
    help: str
    takes_value: bool = True
    complete: str | None = None  # the `complete` type of its value: what Tab offers
    in_tenant: bool = False

    @property
    def spelled(self) -> str:
        return "--" + self.name


TENANT = GlobalFlag(
    "tenant",
    "tenant (default: TOFT_TENANT, else the only one)",
    complete="active-tenant",
    in_tenant=True,
)
ENVIRONMENT = GlobalFlag(
    "environment",
    "environment, e.g. dev or prod (default: TOFT_ENVIRONMENT)",
    complete="environment",
    in_tenant=True,
)
JSON = GlobalFlag("json", "print the result contract as JSON", takes_value=False)
GLOBALS = (TENANT, ENVIRONMENT, JSON)
# every global flag and --help and --version: the names no field may take
# (`toft.core.params.GLOBAL_FLAG_NAMES`, which a test holds to this table)
TOP_FLAGS = [*(g.spelled for g in GLOBALS), HELP, VERSION]


def add_globals(
    parser: argparse.ArgumentParser, *, top: bool, shown: Iterable[GlobalFlag] = GLOBALS
) -> None:
    """The global flags, which every command takes before or after it. Only those `shown` are
    in its help: a tenant command takes --tenant and --environment only to warn that they do
    nothing there (TENANT_FLAG_IGNORED)."""
    shown = list(shown)
    for g in GLOBALS:
        # below the top level, SUPPRESS keeps a subcommand from resetting the top-level value
        default = (None if g.takes_value else False) if top else argparse.SUPPRESS
        action = "store" if g.takes_value else "store_true"
        help_ = g.help if g in shown else argparse.SUPPRESS
        parser.add_argument(g.spelled, action=action, default=default, help=help_)


def globals_of(ops: Iterable[OperationInfo]) -> list[GlobalFlag]:
    """The global flags a command of `ops` takes (an operation, or a group's operations): the
    tenant flags only where one of them runs in a tenant."""
    in_tenant = any(o.needs_tenant for o in ops)
    return [g for g in GLOBALS if in_tenant or not g.in_tenant]


def is_bool(f: FieldInfo) -> bool:
    """Whether it is yes or no, and nothing else: a param of any JSON takes a bool too."""
    return set(union_members(f.type)) - {type(None)} == {bool}


def flag(f: FieldInfo) -> str:
    """A field as the CLI spells it: `--display-name`, or `NAME` for a positional one."""
    name = f.cli_name
    if f.positional:
        return name.upper()
    # an option block named like a global flag (FileSource.json) must not take its place:
    # --json-opts. Any other field named so is refused when its module is registered.
    opts = name in GLOBAL_FLAG_NAMES and is_option_block(f.type)
    return "--" + name.replace("_", "-") + ("-opts" if opts else "")


def by_flags(fields: Iterable[FieldInfo]) -> list[FieldInfo]:
    """`fields`, each positional one as a flag (`NAME` is `--name`): a call made again takes a
    word that way too, as the words before it need not be typed again."""
    return [dataclasses.replace(f, positional=False) if f.positional else f for f in fields]


def operation_flags(
    info: OperationInfo, fields: Iterable[FieldInfo], *, own: bool = False
) -> list[str]:
    """Every flag an operation's command takes: its fields' (`--no-x` too for a bool), then
    the global flags it takes and --help. In its `own` command, not after another operation's name,
    `--confirm` too when it can delete for good."""
    out: list[str] = [CONFIRM] if own and may_delete(info) else []
    for f in fields:
        if not f.positional:
            out += [flag(f), "--no-" + flag(f)[2:]] if is_bool(f) else [flag(f)]
    return [*out, *(g.spelled for g in globals_of([info])), HELP]
