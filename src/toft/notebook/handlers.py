"""Start, list and stop the tenant's JupyterLab, rooted at its `notebooks` scope (see
README.md). The servers themselves are `toft.core.jupyter`'s: this module asks storage for
its scope, starts what the tenant needs there and reports it, never with the server's token.
The token goes only to a terminal: a start prints the full URL to a terminal's stderr, and
marks the token secret first, so the run's log keeps it redacted."""

from __future__ import annotations

import dataclasses
import importlib.util
import sys
from dataclasses import dataclass, field
from typing import Any

from toft.core import jupyter
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import Handler, Outcome, Request
from toft.notebook import registry

SCOPE = "notebooks"  # the module's scope (MODULE.scope), made on first use
INSTALL_HINT = "Run: uv sync --extra main --extra notebook"

type Report = dict[str, Any]


@dataclass(frozen=True, kw_only=True)
class StartParams(Params):
    port: int | None = field(
        default=None, metadata={"help": "The port to listen on (default: a free one)."}
    )
    wait: bool = field(
        default=False,
        metadata={"help": "Run in the foreground, opening a browser, until Ctrl-C stops it."},
    )


def installed(name: str) -> bool:
    """Whether package `name` can be imported in main (JupyterLab is the `notebook` extra)."""
    return importlib.util.find_spec(name) is not None


def not_installed(what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED, "NOT_INSTALLED", f"{what} is not installed in main", INSTALL_HINT
    )


def show(server: jupyter.Server) -> None:
    """The URL that logs in, to a terminal's stderr only: never to a notebook's output or a
    pipe."""
    if sys.stderr.isatty():
        print(f"JupyterLab: {server.full_url}", file=sys.stderr)


class _Notebook(Handler):
    module = "notebook"
    safety_tier = "S1"

    def folder(self) -> ScopedPath:
        """The tenant's notebooks scope: made by storage on its first use."""
        return self.context.dispatch("storage.path", scope=SCOPE, write=True).value

    def servers(self) -> jupyter.Servers:
        return jupyter.Servers(self.context.tenant)

    def command(self, words: str) -> str:
        """The CLI command `toft notebook <words>` for this tenant."""
        return f"toft --tenant {self.context.tenant.name} notebook {words}"

    def synced(self, folder: ScopedPath | None, report: Report) -> Outcome:
        """`report`, after the tenant's notebook artifacts were brought in step with
        `folder` (see registry.py); nothing to do without a folder."""
        if folder is None:
            return Outcome(report=report)
        done = registry.sync(self.context, folder)
        return Outcome(
            report={**report, **done.report()},
            warnings=tuple(done.warnings),
            artifacts=tuple(done.ids),
        )

    def shown(self, server: jupyter.Server) -> Report:
        """`server` as a report shows it. Its token is marked secret first, then the full
        URL goes to a terminal."""
        self.context.mark_secret(server.token)
        show(server)
        return server.public()


class Start(_Notebook):
    """Start JupyterLab for this tenant, rooted at its notebooks folder (in the background,
    unless --wait)."""

    name = "notebook.start"
    params_cls = StartParams
    history_keys = ("pid", "port", "url")

    def on_handle(self, request: Request) -> Outcome:
        p: StartParams = request.params
        if not installed("jupyterlab"):
            raise not_installed("JupyterLab")
        root = self.folder()
        servers = self.servers()
        running = servers.running(prune=True)
        if running:  # one server per tenant
            server = running[0]
            report = {**self.shown(server), "note": self.restart_note(server, p)}
            return self.synced(root, report)
        outcome = self.synced(root, {})  # before a foreground server holds the call
        launched = servers.start(root.os_path_to_write(), port=p.port, foreground=p.wait)
        report = {**self.shown(launched.server), **outcome.report}
        if p.wait:
            report["exit_code"] = servers.wait(launched)
        else:
            report["log"] = launched.log
        return dataclasses.replace(outcome, report=report)

    def restart_note(self, server: jupyter.Server, p: StartParams) -> str:
        """What a start says of the server that runs already."""
        stop = self.command("stop")
        if p.port is not None and p.port != server.port:
            return (
                f"already running on port {server.port}, not {p.port}; to move it: {stop}, "
                f"then {self.command(f'start --port {p.port}')}"
            )
        return f"already running; to restart it: {stop}, then {self.command('start')}"


class Stop(_Notebook):
    """Stop this tenant's JupyterLab."""

    name = "notebook.stop"

    def on_handle(self, request: Request) -> Outcome:
        servers = self.servers()
        running = servers.running(prune=True)
        report: Report = {"stopped": [s.public() for s in running if servers.stop(s)]}
        if not running:
            report["note"] = f"no JupyterLab runs for {self.context.tenant.name}"
        folder = self.context.dispatch("storage.path", scope=SCOPE, check=False)
        return self.synced(folder.value if folder.ok else None, report)  # none until made


class List(_Notebook):
    """List this tenant's running JupyterLab servers (pid, port, URL without its token)."""

    name = "notebook.list"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"servers": [s.public() for s in self.servers().running()]})


HANDLERS = (Start, Stop, List)
