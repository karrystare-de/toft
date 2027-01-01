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
from queue import SimpleQueue
from typing import TYPE_CHECKING, Any

from toft.cli.flags import add_globals
from toft.cli.render import EXIT_TERMINATED, json_text, render
from toft.console.levels import passing, reader
from toft.console.run_script import refuse_checkout, toft_here
from toft.contracts import Issue
from toft.core.checkout import INSTALL
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.tenant import default_environment, resolve_tenant, toft_home, worked_in
from toft.dispatch import ModuleSpec, failed_result
from toft.session import Session, TenantCommands

if TYPE_CHECKING:
    from toft.console.server import Console

COMMAND = "console"
HELP = "start the console, toft's web app, and open it in your browser"
DESCRIPTION = """\
Start the console, toft's web app, and open it in your browser. It answers on 127.0.0.1 only, on
the same port at each start, and only a browser that was let in by its link. While that port is
taken it answers on another, and says so. Each link works once, and the terminal shows a fresh one
when it was used. --tenant picks the level it opens at; the switcher in its page has every other.
Its page is light or dark as the computer is, or as you pick at the foot of the menu. Ctrl-C stops
it and closes its sessions; the jobs and the JupyterLab it started go on. A tab that was open goes
on once you opened the link of the next start. More: src/toft/console/README.md.
"""
OPENED = "It is open in your browser. Ctrl-C stops it."
IF_CLOSED = (
    "For another browser, or for this one once you closed it, open this link. It works once:"
)
NOT_OPENED = "Ctrl-C stops it."
OPEN = "Open this link in your browser. It works once, and lets in whoever opens it first:"
SAID_S = 2.0  # how long a stopped console waits for a print that is under way
USED = "That link was used. A fresh one, for another browser or this one once closed:"


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.description = DESCRIPTION
    add_globals(parser, top=False)
    parser.add_argument(
        "--no-browser", action="store_true", help="print the link instead of opening the browser"
    )


def run(args: argparse.Namespace, specs: Sequence[ModuleSpec]) -> int:
    """Serve until Ctrl-C (exit 0) or SIGTERM."""
    try:
        console = _console(args, specs)
    except HandlerError as exc:
        return render(failed_result(COMMAND, exc), as_json=args.json)

    used: SimpleQueue[bool] = SimpleQueue()  # True: a link was used; False: it stopped
    links = _Links()

    def say_where() -> None:
        # a browser that runs in the terminal returns when it is closed, and a terminal may be
        # held (Ctrl-S): the server waits for neither
        threading.Thread(target=_open, args=(console, args, used, links), daemon=True).start()

    try:
        with _stopped_by_signals(console) as terminated:
            asyncio.run(console.serve(say_where, link_used=lambda: used.put(True)))
    finally:
        used.put(False)
        links.stop()
    if not args.json:
        print("The console stopped, and its sessions are closed.")
    return EXIT_TERMINATED if terminated else 0


def _console(args: argparse.Namespace, specs: Sequence[ModuleSpec]) -> Console:
    """The console, whose sessions and whose screens have the same modules, `specs`."""
    try:
        from toft.console.server import Console
    except ModuleNotFoundError as exc:
        if (exc.name or "").partition(".")[0] != "tornado":
            raise
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "CONSOLE_NOT_INSTALLED",
            "the console's server (tornado) is not installed",
            INSTALL,
        ) from None
    from toft.console import address, pages
    from toft.console.tidy import Tidy

    home = toft_home()
    refuse_checkout(home)
    selected = _tenant(home, args.tenant) if args.tenant else None
    # what each session of it takes: one told by TOFT_ENVIRONMENT is said in a copied command too
    environment = default_environment() if args.environment is None else args.environment

    def open_session(level: str) -> Session:
        return open_in(level, environment)

    def open_in(level: str, other: str | None) -> Session:
        return Session(level, other, specs=specs, opened_by="console")

    def open_reader(level: str, other: str | None = None) -> Session:
        return reader(level, other or environment, specs)

    def open_commands() -> TenantCommands:
        return TenantCommands(specs=specs, opened_by="console")

    return Console(
        specs=specs,
        open_session=open_session,
        open_reader=open_reader,
        open_passing=lambda level: passing(level, environment, specs),
        open_in=open_in,
        open_commands=open_commands,
        tidy=Tidy(open_commands, open_reader, open_session, _untidied),
        unkept=_unkept,
        pages=pages.Pages.read(pages.WEB),
        selected=selected,
        toft=toft_here(),
        environment=environment,
        worked=lambda level: worked_in(home, level),
        at=address.take(home),  # last: what is refused before keeps no address
    )


def _untidied(level: str, why: Issue, gc: str | None) -> None:
    """Say in the terminal that the trash of a level stayed as it was, or its old zips."""
    from toft.console.tidy import ZIPS

    of = f" of {level}" if level else ""
    if gc == ZIPS:
        print(
            f"warning: zips of kits{of} whose seven days are over were not deleted "
            f"({why.code}: {why.message}). The next toft toolkit zip deletes them.",
            file=sys.stderr,
            flush=True,
        )
        return
    again = f"toft --tenant {level} docs gc" if level else "toft docs gc, in each tenant"
    print(
        f"warning: documents{of} whose 30 days in the trash are over were not deleted "
        f"({why.code}: {why.message}). {why.hint or ''} Then: {again}",
        file=sys.stderr,
        flush=True,
    )


def _unkept(level: str, id_: str, why: Issue) -> None:
    """Say in the terminal that what a page left as it closed is lost, and never what it said."""
    # both as an address gave them
    of = id_.rpartition(":")[2]  # of a form, `drafts` has both its operation and that
    which = "a document, a query or a form"
    if is_id(of):
        which = f"document or query {of}" if of == id_ else f"the form of artifact {of}"
    where = level if level.isprintable() else "a level"
    print(
        f"warning: what was typed last in {which} of {where}, on a page that was closed, could "
        f"not be kept ({why.code}: {why.message}). Look what is missing there, and type it again.",
        file=sys.stderr,
        flush=True,
    )


def _tenant(home: Path, name: str) -> str:
    try:
        return resolve_tenant(home, name).name
    except HandlerError as exc:  # a new folder has none: say how to make one here
        exc.hint = (exc.hint or "").replace("Run: toft ", f"Run: {toft_here()} ")
        raise


class _Links:
    """Where the console is, printed on a thread of its own, and nothing once it stopped: its
    links work no more then."""

    def __init__(self) -> None:
        self._printing, self._stopped = threading.Lock(), False

    def print(self, text: str) -> None:
        with self._printing:
            if not self._stopped:
                print(text, flush=True)

    def stop(self) -> None:
        """Print no more. One that is under way ends first, as Python aborts when it ends while
        a thread prints; but a terminal may be held for good."""
        self._stopped = True
        if self._printing.acquire(timeout=SAID_S):
            self._printing.release()


def _open(
    console: Console, args: argparse.Namespace, used: SimpleQueue[bool], links: _Links
) -> None:
    """Open the browser, say where the console is, and give a fresh link each time one was
    used. A link lets its first browser in, so it is printed only when the browser did not get
    it, or to a terminal, which shows it to the owner alone."""
    opened = not args.no_browser and _browser_opens(console.link)
    shown = not opened or sys.stdout.isatty()
    link = console.link  # a fresh one, when the browser was quick
    where: dict[str, Any] = {"address": f"{console.origin}/"}
    if args.json:
        told = console.at.told()
        usual = {"why": told["why"], "said": told["said"]} if told["why"] else {}
        if told["usual"]:
            usual["usual_address"] = told["usual"]
        first = {**where, **usual, "opened": opened, **({"link": link} if shown else {})}
        links.print(json_text(first))
    else:
        lines = [f"The console runs at {where['address']}. {OPENED if opened else NOT_OPENED}"]
        if console.at.said:
            lines.append(console.at.said)
        if shown:
            lines += [IF_CLOSED if opened else OPEN, f"  {link}"]
        links.print("\n".join(lines))
    while shown and used.get():
        if link == console.link:
            continue  # it was printed already
        link = console.link
        links.print(json_text({**where, "link": link}) if args.json else f"{USED}\n  {link}")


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
