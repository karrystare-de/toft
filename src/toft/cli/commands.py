"""toft's own commands beside the modules' command groups (`toft completion`, `toft doctor`,
`toft console`): one table, which the parser, shell completion and the unknown-flag hint read. And
the short words for an operation that is typed often (`toft use`, `SHORT`). All of their names are
`toft.dispatch.CLI_COMMANDS`, which no module may take (MODULE_NAME_RESERVED), so a plugin never
hides one."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from toft.capture import command as capture
from toft.cli.doctor import doctor
from toft.cli.flags import GLOBALS, HELP, add_globals
from toft.cli.render import say
from toft.cli.scripts import SCRIPTS, SHELLS, unix_lines
from toft.console import command as console
from toft.contracts import ExecutionResult
from toft.dispatch import ModuleSpec, OperationInfo


@dataclass(frozen=True)
class TopCommand:
    """A command of toft's own: its name and help, the arguments its parser takes, what runs
    it (its exit code) with the modules that this call of toft has, the flags it takes, and the
    words its one positional takes."""

    name: str
    help: str
    add_arguments: Callable[[argparse.ArgumentParser], None]
    run: Callable[[argparse.Namespace, Sequence[ModuleSpec]], int]
    flags: tuple[str, ...]
    choices: tuple[str, ...] = ()

    def offered(self, typed: Sequence[str]) -> list[str]:
        """What completion offers after the command, given the words typed after it."""
        if self.choices:
            return [] if typed else list(self.choices)
        return list(self.flags)


def _shell(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("shell", choices=SHELLS)


def _print_script(args: argparse.Namespace, specs: Sequence[ModuleSpec]) -> int:
    unix_lines()
    say(SCRIPTS[args.shell].removesuffix("\n"))
    return 0


def _globals_only(parser: argparse.ArgumentParser) -> None:
    add_globals(parser, top=False)


TOP_COMMANDS = (
    TopCommand(
        "completion",
        "print a shell completion script",
        _shell,
        _print_script,
        flags=(HELP,),
        choices=SHELLS,
    ),
    TopCommand(
        "doctor",
        "run every module's doctor and print each finding with its fix; exits 5 when any "
        "doctor finds something, 0 when all are clean",
        _globals_only,
        doctor,
        flags=(*(g.spelled for g in GLOBALS), HELP),
    ),
    TopCommand(
        console.COMMAND,
        console.HELP,
        console.add_arguments,
        console.run,
        flags=("--no-browser", *(g.spelled for g in GLOBALS), HELP),
    ),
)
_BY_NAME = {c.name: c for c in TOP_COMMANDS}
# a word after `toft` that stands for one operation, with its params, its help and its Tab
SHORT = {
    "use": "tenant.use_here",
    "today": "day.show",
    capture.COMMAND: "inbox.capture",
    "log": "docs.daily_line",
}


class Beside(Protocol):
    """What a short word takes beside its operation's params, and does itself."""

    FLAGS: Sequence[str]

    def add_arguments(self, parser: argparse.ArgumentParser) -> None: ...

    def run(
        self, args: argparse.Namespace, given: Sequence[str], specs: Sequence[ModuleSpec]
    ) -> tuple[ExecutionResult, str] | None:
        """Its result, and what to say of it in a terminal; None when the arguments are the
        operation's own. `given` are the params that were typed, and `specs` the modules that
        this call of toft has. Raises HandlerError."""
        ...

    def offered(self, before: str | None) -> list[str]:
        """What Tab offers after the word `before`, when that is a flag of its own."""
        ...


BESIDE: dict[str, Beside] = {capture.COMMAND: capture}
# an operation typed with nothing after it, and the look that this stands for: `toft storage trash`
# shows the trash, as `toft storage trash SCOPE` puts something in it
ALONE = {"storage.trash": "storage.trash_list"}


def top_command(name: str | None) -> TopCommand | None:
    """The command of toft's own named `name`; None for a command group or no command."""
    return _BY_NAME.get(name) if name else None


def meant(info: OperationInfo, given: bool, ops: Sequence[OperationInfo]) -> OperationInfo:
    """The operation that a command runs: `info`, or the one it stands for when nothing was
    `given` to it (`ALONE`)."""
    operation = None if given else ALONE.get(info.name)
    return next((o for o in ops if o.name == operation), info)


def short_for(name: str | None, ops: Sequence[OperationInfo]) -> OperationInfo | None:
    """The operation that `name` is the short word for."""
    operation = SHORT.get(name) if name else None
    return next((o for o in ops if o.name == operation), None)
