"""Start, list and stop the tenant's JupyterLab, rooted at its `notebooks` scope, or open that
scope in VS Code (see README.md). The servers and VS Code's command are `toft.core.jupyter`'s:
this module asks storage for its scope, starts what the tenant needs there and reports it,
never with the server's token. The token goes only to a terminal: a start prints the full
URL to a terminal's stderr, and marks the token secret first, so the run's log keeps it
redacted."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core import drift, jupyter
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import DoctorNote, Handler, Outcome, Request
from toft.notebook import registry

SCOPE = "notebooks"  # the module's scope (MODULE.scope), made on first use
INSTALL_HINT = "Run: uv sync --extra main --extra notebook"
CODE_HINT = (
    "Install VS Code (https://code.visualstudio.com) and put its `code` command on PATH: its "
    "installer does on Windows and Linux; on macOS run 'Shell Command: Install code command in "
    "PATH' from VS Code's command palette. Then run this again."
)
VSCODE = ".vscode"  # VS Code's folder settings, in the notebooks folder
ENV_FILE = "toft.env"  # what VS Code's kernels get: `python.envFile` names it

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


@dataclass(frozen=True, kw_only=True)
class OpenParams(Params):
    vscode: bool = field(
        default=False, metadata={"help": "Open it in VS Code, with main's Python as kernel."}
    )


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


class Open(_Notebook):
    """Open this tenant's notebooks folder in VS Code (--vscode), with main's Python as the
    kernel and the tenant set."""

    name = "notebook.open"
    params_cls = OpenParams
    history_keys = ("folder", "editor")

    def on_handle(self, request: Request) -> Outcome:
        p: OpenParams = request.params
        if not p.vscode:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "EDITOR_REQUIRED",
                "which editor? VS Code is the one notebook.open opens",
                f"Run: {self.command('open --vscode')} (or, for JupyterLab: "
                f"{self.command('start')})",
            )
        code = jupyter.find_code()
        if code is None:
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "NOT_INSTALLED",
                "VS Code's `code` command is not on PATH",
                CODE_HINT,
            )
        if not installed("ipykernel"):
            raise not_installed("ipykernel (main's kernel in VS Code)")
        folder = self.folder()
        kept = self.settings(folder / VSCODE)
        where = folder.os_path_to_write()
        # one constant argument, the folder as cwd: `code` is a batch file on Windows, where
        # a path in its arguments could be read as commands
        exit_code = jupyter.launch([code, "."], cwd=where)
        if exit_code != 0:
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                "EDITOR_FAILED",
                f"VS Code's `code` command ended with exit code {exit_code}",
                f"Run `code .` in {where} to see why.",
            )
        report = {"folder": str(where), "editor": "vscode", "python": sys.executable}
        outcome = self.synced(folder, report)
        return dataclasses.replace(outcome, warnings=(*kept, *outcome.warnings))

    def settings(self, vscode: ScopedPath) -> tuple[Issue, ...]:
        """Write what VS Code needs into the folder's `.vscode/`: the env file, and the two
        settings naming main's Python and that file, kept with one's own settings. Settings
        toft can't read (VS Code allows comments) are kept as they are, with a warning
        saying what to add."""
        vscode.mkdir(exist_ok=True)
        lines = [f"{k}={v}" for k, v in jupyter.kernel_variables(self.context.tenant).items()]
        (vscode / ENV_FILE).write_text("\n".join(lines) + "\n")
        wanted = {
            "python.defaultInterpreterPath": sys.executable,
            "python.envFile": f"${{workspaceFolder}}/{VSCODE}/{ENV_FILE}",
        }
        file = vscode / "settings.json"
        have: object = {}
        if file.exists():
            try:
                have = json.loads(file.read_text())
            except ValueError:
                have = None
        if not isinstance(have, dict):
            shown = json.dumps(wanted, indent=2)
            return (
                Issue(
                    "VSCODE_SETTINGS_KEPT",
                    f"{VSCODE}/settings.json is not plain JSON, so toft left it as it is",
                    f"Add these settings to it yourself: {shown}",
                ),
            )
        if any(have.get(k) != v for k, v in wanted.items()):
            file.write_text(json.dumps({**have, **wanted}, indent=2) + "\n")
        return ()


class Doctor(Handler):
    """Test main's packages against the repository's lock: a `!pip install` from a cell can
    change them."""

    name = "notebook.doctor"
    module = "notebook"
    safety_tier = "S0"
    needs_tenant = False  # main's packages: it runs with no tenant chosen too

    def on_handle(self, request: Request) -> Outcome:
        notes: list[DoctorNote] = []
        if jupyter.find_code() is None:
            notes.append(
                DoctorNote(
                    code="VSCODE_NOT_INSTALLED",
                    message="VS Code's `code` command is not on PATH: notebook open --vscode "
                    "needs it (JupyterLab does not)",
                    hint=CODE_HINT,
                )
            )
        checkout = drift.checkout()
        if checkout is None:
            notes.append(
                DoctorNote(
                    code="NOT_A_CHECKOUT",
                    message="main is not installed from toft's checkout, so there is no lock "
                    "to hold its packages to",
                    hint="Install toft from its repository: clone it and run uv sync in it.",
                )
            )
            return Outcome(report={"drifted": [], "notes": notes})
        lock = drift.read_lock(checkout / drift.LOCK)
        packages = drift.installed()
        drifted = drift.drifted(packages, lock)
        fix = f"In toft's checkout, run: {drift.sync_command(packages, lock)}"
        findings = tuple(Issue("PACKAGE_DRIFT", _drift_text(d), fix) for d in drifted)
        shown = [
            {"name": d.name, "installed": d.installed, "locked": list(d.locked)} for d in drifted
        ]
        return Outcome(report={"drifted": shown, "notes": notes}, warnings=findings)


def _drift_text(found: drift.Drift) -> str:
    """What a finding says of one drifted package."""
    have = f"{found.name} {found.installed} is installed in main"
    if not found.locked:
        return f"{have}, and the lock does not hold it (a !pip install from a cell?)"
    return f"{have}, and the lock holds {', '.join(found.locked)}"


HANDLERS = (Start, Stop, List, Open, Doctor)
