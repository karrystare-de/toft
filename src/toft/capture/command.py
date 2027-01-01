"""What `toft capture` takes beside the thought itself: a window to type it in, and a key that opens
that window. The rest of the command is the operation `inbox.capture`, as anywhere (`toft.cli`)."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from typing import Any

from toft.capture import shortcut, start
from toft.contracts import ExecutionResult, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.tenant import toft_home
from toft.dispatch import ModuleSpec

COMMAND = "capture"
WINDOW, SHORTCUT, DRY_RUN = "--window", "--shortcut", "--dry-run"
FLAGS = (WINDOW, SHORTCUT, DRY_RUN)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("in a window of its own, over the program you are in")
    group.add_argument(
        WINDOW,
        action="store_true",
        help="Open a small window to type it in. With --tenant it begins in that level, else in "
        "the one you last worked in.",
    )
    group.add_argument(
        SHORTCUT,
        nargs="?",
        const=shortcut.KEY,
        metavar="KEY",
        help="Have Windows open that window by a key, from any program: a shortcut in the Start "
        f"menu. The key is {shortcut.KEY}, or another letter that you give: Ctrl+Alt+K. "
        f"`{SHORTCUT} {shortcut.REMOVE}` takes it away.",
    )
    group.add_argument(
        DRY_RUN, action="store_true", help=f"With {SHORTCUT}: say what it would do, and do nothing."
    )


def run(
    args: argparse.Namespace, given: Sequence[str], specs: Sequence[ModuleSpec]
) -> tuple[ExecutionResult, str] | None:
    """Do what these arguments ask for: the result, and what to say of it in a terminal. None when
    they are the operation's own. `given` are its params that were typed, and the window captures
    with the modules `specs`."""
    if not (args.window or args.shortcut is not None or args.dry_run):
        return None
    if args.window and args.shortcut is not None:
        raise _wrong(f"{WINDOW} and {SHORTCUT} are two commands", "Give one of them.")
    if args.shortcut is None and args.dry_run:
        raise _wrong(f"{DRY_RUN} goes with {SHORTCUT}", f"Run: toft {COMMAND} --help")
    word = WINDOW if args.window else SHORTCUT
    if given:
        raise _wrong(f"{word} takes no {given[0]}", "Leave it out: the window asks for it.")
    if args.environment is not None:
        raise _wrong(f"{word} takes no --environment", "Leave it out.")
    if args.window:
        return _window(args.tenant, specs)
    if args.tenant is not None:
        raise _wrong(
            f"{SHORTCUT} takes no --tenant",
            "Leave it out: the window begins in the level you last worked in.",
        )
    return _shortcut(args.shortcut, args.dry_run)


def offered(before: str | None) -> list[str]:
    return [shortcut.KEY, shortcut.REMOVE] if before == SHORTCUT else []


def _wrong(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_ARGS", message, hint)


def _window(tenant: str | None, specs: Sequence[ModuleSpec]) -> tuple[ExecutionResult, str]:
    is_new = start.run(toft_home(), tenant, specs)
    said = "" if is_new else start.WAS_OPEN
    return _done({"window": "closed" if is_new else "in front"}), said


def _shortcut(said: str, dry_run: bool) -> tuple[ExecutionResult, str]:
    home = toft_home()
    if said.strip().lower() == shortcut.REMOVE:
        gone = shortcut.remove(home, dry_run=dry_run)
        report = {"shortcut": str(gone.path), "key": gone.key, "removed": not dry_run}
        did = "This would take away" if dry_run else "Took away"
        return _done(report | {"dry_run": dry_run}), f"{did} the shortcut {gone.path.stem}."
    made = shortcut.make(home, said, dry_run=dry_run)
    report = {"shortcut": str(made.path), "key": made.key, "was": made.was}
    report |= {"command": made.command, "made": not dry_run, "dry_run": dry_run}
    if dry_run:
        return _done(report), f"This would make {made.path}, which {made.key} opens."
    lines = [
        f"{made.key} opens the capture window now, from any program.",
        f"  the shortcut  {made.path}",
        f"  another key   toft capture {SHORTCUT} Ctrl+Alt+K",
        f"  take it away  toft capture {SHORTCUT} {shortcut.REMOVE}",
    ]
    if made.was not in (None, made.key):
        lines.insert(1, f"  before        {made.was}")
    return _done(report), "\n".join(lines)


def _done(report: dict[str, Any]) -> ExecutionResult:
    """toft's own command, as `toft doctor` is: it is no operation, so nothing is
    recorded under its run id."""
    return ExecutionResult(run_id=new_id(), operation=COMMAND, status=Status.SUCCESS, report=report)
