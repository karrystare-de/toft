"""`toft console`: start the console, open it in the browser, and close its sessions when it
stops (Ctrl-C). The server's library is imported only here, when the command runs, so the CLI
starts without it."""

from __future__ import annotations

import argparse
import asyncio
import signal
import sys
import threading
import webbrowser
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from toft.cli.flags import add_globals
from toft.cli.render import EXIT_TERMINATED, json_text, render
from toft.core.checkout import checkout
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import resolve_tenant, toft_home
from toft.dispatch import OperationInfo, failed_result
from toft.session import Session, TenantCommands

if TYPE_CHECKING:
    from toft.console.server import Console

COMMAND = "console"
HELP = "start the console, toft's web app, and open it in your browser"
DESCRIPTION = """\
Start the console, toft's web app, and open it in your browser. It answers on 127.0.0.1 only, on
a port the system picks, and only the browser that opened its link, which holds a token made at
each start. --tenant picks the level it opens at; the switcher in its page has every other.
Ctrl-C stops it and closes its sessions; jobs it started go on. More: src/toft/console/README.md.
"""
OPENED = "It is open in your browser."
NOT_OPENED = "Open this link in your browser. Whoever has it can use the console while it runs:"
STOPS = "Ctrl-C stops it."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.description = DESCRIPTION
    add_globals(parser, top=False)
    parser.add_argument(
        "--no-browser", action="store_true", help="print the link instead of opening the browser"
    )


def run(args: argparse.Namespace, ops: Sequence[OperationInfo]) -> int:
    """Serve until Ctrl-C (exit 0) or SIGTERM."""
    try:
        console = _console(args)
    except HandlerError as exc:
        return render(failed_result(COMMAND, exc), as_json=args.json)

    def say_where() -> None:
        # a browser that runs in the terminal returns when it is closed: never waited for
        threading.Thread(target=_open, args=(console, args), daemon=True).start()

    with _stopped_by_signals(console) as terminated:
        asyncio.run(console.serve(say_where))
    if not args.json:
        print("The console stopped, and its sessions are closed.")
    return EXIT_TERMINATED if terminated else 0


def _refuse_checkout(home: Path) -> None:
    """The run scripts take the folder they are run in as toft's home: never the checkout,
    where what toft keeps would end in the repository."""
    root = checkout()
    if root is not None and home.resolve().is_relative_to(root):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "HOME_IN_CHECKOUT",
            "toft's home would be in its own checkout",
            "Go to your work folder first, and start it from there: run.sh or run.bat by its "
            "whole path. TOFT_HOME names a home of its own.",
        )


def _console(args: argparse.Namespace) -> Console:
    try:
        from toft.console.server import Console
    except ModuleNotFoundError as exc:
        if (exc.name or "").partition(".")[0] != "tornado":
            raise
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "CONSOLE_NOT_INSTALLED",
            "the console's server (tornado) is not installed",
            "Install main's packages: uv sync --extra main (in a checkout: uv sync "
            "--all-packages --all-extras).",
        ) from None
    from toft.console import pages

    home = toft_home()
    _refuse_checkout(home)
    selected = resolve_tenant(home, args.tenant).name if args.tenant else None
    environment = args.environment
    return Console(
        open_session=lambda level: Session(level, environment, opened_by="console"),
        open_commands=TenantCommands,
        pages=pages.Pages.read(pages.WEB),
        selected=selected,
    )


def _open(console: Console, args: argparse.Namespace) -> None:
    """Open the browser, and say where the console is: with its link, which holds the token,
    only when the browser does not have it, or a terminal shows it to the owner alone."""
    opened = not args.no_browser and _browser_opens(console.link)
    shown = not opened or sys.stdout.isatty()
    if args.json:
        where: dict[str, Any] = {"address": f"{console.origin}/", "opened": opened}
        print(json_text(where | ({"link": console.link} if shown else {})), flush=True)
        return
    lines = [f"The console runs at {console.origin}/. {OPENED if opened else STOPS}"]
    if opened:
        lines.append(f"{STOPS}{' Closed its page? Open this link:' if shown else ''}")
    else:
        lines.append(NOT_OPENED)
    if shown:
        lines.append(f"  {console.link}")
    print("\n".join(lines), flush=True)


def _browser_opens(link: str) -> bool:
    try:
        return webbrowser.open(link)
    except (webbrowser.Error, OSError):
        return False


@contextmanager
def _stopped_by_signals(console: Console) -> Iterator[list[int]]:
    """Ctrl-C (Ctrl-Break too) and SIGTERM stop the console, which then closes its sessions; a
    second one stops at once. Gives the SIGTERM it got, if any."""
    terminated: list[int] = []
    names = ("SIGINT", "SIGBREAK", "SIGTERM")  # SIGBREAK is Windows' only
    caught = [getattr(signal, name) for name in names if hasattr(signal, name)]
    before = {}

    def stop(signum: int, frame: object) -> None:
        if signum == signal.SIGTERM:
            terminated.append(signum)
        for number, handler in before.items():
            signal.signal(number, handler)
        console.stop()

    if threading.current_thread() is threading.main_thread():
        before = {number: signal.signal(number, stop) for number in caught}
    try:
        yield terminated
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
