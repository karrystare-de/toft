"""Start, list and stop the tenant's JupyterLab, rooted at its `notebooks` scope, open a
notebook in it or the folder in VS Code, write one for another module and put it into the trash
again, and test main's packages (see README.md). The
servers and VS Code's command are `toft.core.jupyter`'s, reached through the machine
(machine.py): this module asks storage for its scope, starts what the tenant needs there and
reports it, never with the server's token. The token goes only to a terminal, and to the
page that opens a notebook in the browser, in the tenant's private `temp/notebook/`: a start
prints the full URL to a terminal's stderr, and marks the token secret first, so the run's
log keeps it redacted."""

from __future__ import annotations

import dataclasses
import json
import sys
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core import jupyter
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.params import Params
from toft.core.paths import same_name_key
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext, read_tenants, toft_home
from toft.dispatch import DoctorNote, Handler, HandlerContext, Outcome, Request
from toft.notebook import document, drift, machine, registration

SCOPE = "notebooks"  # the module's scope (MODULE.scope), made on first use
RUNTIME = "notebook"  # the servers' runtime files, in the tenant's temp/
CONTENTS = "toft.notebook.types.jupyterlab.contents.InsideContentsManager"
KERNELS = "toft.notebook.types.jupyterlab.kernels.JobsGoOnKernelManager"
INSTALL_HINT = "Run: uv sync --extra main --extra notebook"
CODE_HINT = (
    "Install VS Code (https://code.visualstudio.com) and put its `code` command on PATH: its "
    "installer does on Windows and Linux; on macOS run 'Shell Command: Install code command in "
    "PATH' from VS Code's command palette. Then run this again."
)
VSCODE = ".vscode"  # VS Code's folder settings, in the notebooks folder
ENV_FILE = "toft.env"  # what VS Code's kernels get: `python.envFile` names it
PORTS = range(1, 65536)

type Report = dict[str, Any]


@dataclass(frozen=True, kw_only=True)
class StartParams(Params):
    port: int | None = field(
        default=None, metadata={"help": "The port to listen on, 1-65535 (default: a free one)."}
    )
    wait: bool = field(
        default=False,
        metadata={"help": "Run in the foreground, opening a browser, until Ctrl-C stops it."},
    )


@dataclass(frozen=True, kw_only=True)
class OpenParams(Params):
    notebook: str | None = field(
        default=None,
        metadata={
            "help": "A notebook in the folder, e.g. q3/orders.ipynb (default: the folder).",
            "positional": True,
        },
    )
    vscode: bool = field(
        default=False,
        metadata={"help": "Open the folder in VS Code, with main's Python as kernel."},
    )


@dataclass(frozen=True, kw_only=True)
class WriteParams(Params):
    path: str = field(metadata={"help": "Where it goes in the folder, e.g. orders.ipynb."})
    cells: tuple[Any, ...] = field(
        metadata={
            "help": 'Its cells in order, each {"text": "..."} or {"code": "..."}.',
            "unrecorded": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class TrashParams(Params):
    notebook: str = field(
        metadata={"help": "A notebook in the folder, e.g. orders.ipynb.", "positional": True}
    )
    saved_in: int = field(
        default=0,
        metadata={"help": "How many pages of JupyterLab have it open with every cell saved."},
    )
    while_open: bool = field(
        default=False,
        metadata={"help": "Also when it is open in JupyterLab, where cells may not be saved."},
    )


def names(tenant: str) -> jupyter.Names:
    """What the notebook module calls its servers' runtime folder, failures and commands."""
    return jupyter.Names(
        runtime=RUNTIME,
        failed="NOTEBOOK_FAILED",
        slow="NOTEBOOK_SLOW",
        list_command=f"toft --tenant {tenant} notebook list",
        contents_manager=CONTENTS,
        kernel_manager=KERNELS,
    )


def not_installed(what: str, hint: str = INSTALL_HINT) -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED, "NOT_INSTALLED", f"{what} is not installed in main", hint
    )


def show(server: jupyter.Server) -> None:
    """The URL that logs in, to a terminal's stderr only: never to a notebook's output or a
    pipe."""
    if sys.stderr.isatty():
        print(f"JupyterLab: {server.full_url}", file=sys.stderr)


class _OnMachine(Handler):
    module = "notebook"

    def on_init(self, context: HandlerContext) -> None:
        self.machine = machine.current()


class _Notebook(_OnMachine):
    safety_tier = "S1"
    first_use: tuple[Issue, ...] = ()  # what storage said as it made the scope, for the outcome

    def folder(self) -> ScopedPath:
        """The tenant's notebooks scope: made by storage on its first use."""
        made = self.context.dispatch("storage.path", scope=SCOPE, write=True)
        self.first_use = made.warnings
        return made.value

    def servers(self) -> jupyter.Servers:
        tenant = self.context.tenant
        return jupyter.Servers(tenant, names(tenant.name), self.machine.processes)

    def command(self, words: str) -> str:
        """The CLI command `toft notebook <words>` for this tenant."""
        return f"toft --tenant {self.context.tenant.name} notebook {words}"

    def found(self, servers: jupyter.Servers) -> jupyter.Server | None:
        """The tenant's running server, for a start; NOTEBOOK_SILENT when it gives no answer
        now, as another one would write the same notebooks."""
        for server in servers.running(prune=True):
            if not server.answers:
                raise self.silent(servers, server)
            return server  # there is one per tenant
        return None

    def silent(self, servers: jupyter.Servers, server: jupyter.Server) -> HandlerError:
        """The server runs and gives no answer. `stop` ends its process, but for one that toft
        can't tell from another program that has its id by now."""
        name = self.context.tenant.name
        if servers.knows(server):
            hint = (
                "A busy computer can do that: wait a moment, then try again. To end it, with "
                f"every kernel it runs: {self.command('stop')}"
            )
        else:
            hint = (
                "A busy computer can do that: wait a moment, then try again. toft can't tell "
                f"whether process {server.pid} is JupyterLab. If it is, end it yourself; if it "
                f"is another program, delete {servers.file_of(server)}"
            )
        return HandlerError(
            ErrorCategory.EXTERNAL,
            "NOTEBOOK_SILENT",
            f"JupyterLab runs for {name} (process {server.pid}) and does not answer now",
            hint,
        )

    def need_jupyterlab(self) -> None:
        if not self.machine.importable("jupyterlab"):
            raise not_installed("JupyterLab")

    def synced(self, folder: ScopedPath | None, report: Report) -> Outcome:
        """`report`, after the tenant's notebook artifacts were brought in step with
        `folder` (see registration.py); nothing to do without a folder."""
        if folder is None:
            return Outcome(report=report)
        done = registration.sync(self.context, folder)
        return Outcome(
            report={**report, **done.report()},
            warnings=(*self.first_use, *done.warnings),
            artifacts=tuple(done.ids),
        )

    def notebook(self, folder: ScopedPath, notebook: str) -> str:
        """`notebook`, a notebook in the folder, as JupyterLab names it; NOTEBOOK_NOT_FOUND
        with the closest names otherwise."""
        parts = [part for part in notebook.replace("\\", "/").split("/") if part]
        if parts and folder.joinpath(*parts).is_file():
            return "/".join(parts)
        raise self.no_notebook(folder, notebook)

    def no_notebook(self, folder: ScopedPath, notebook: str) -> HandlerError:
        known, _ = registration.notebooks(folder)
        return HandlerError(
            ErrorCategory.NOT_FOUND,
            "NOTEBOOK_NOT_FOUND",
            f"no notebook {notebook!r} in {self.context.tenant.name}'s notebooks folder",
            f"{did_you_mean(notebook, known)} Its notebooks: {', '.join(known) or '(none)'}.",
        )

    def shown(self, server: jupyter.Server) -> Report:
        """`server` as a report shows it. Its token is marked secret first, then the full
        URL goes to a terminal."""
        self.context.mark_secret(server.token)
        show(server)
        return server.public()

    def started(
        self, servers: jupyter.Servers, root: ScopedPath, port: int | None
    ) -> tuple[jupyter.Server, Outcome]:
        """Start a server in the background rooted at `root`, after the artifacts' sync."""
        outcome = self.synced(root, {})
        launched = servers.start(root.os_path_to_write(), port=port, foreground=False)
        report = {**self.shown(launched.server), **outcome.report, "log": launched.log}
        return launched.server, dataclasses.replace(outcome, report=report)


class Start(_Notebook):
    """Start JupyterLab for this tenant, rooted at its notebooks folder (--wait: foreground).

    One server per tenant: a second start reports the running one."""

    name = "notebook.start"
    params_cls = StartParams
    history_keys = ("pid", "port", "url")

    def on_handle(self, request: Request) -> Outcome:
        p: StartParams = request.params
        if p.port is not None and p.port not in PORTS:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"port {p.port} is outside 1-65535",
                "Pass a port from 1 to 65535, or leave it out for a free one: "
                f"{self.command('start')}",
            )
        self.need_jupyterlab()
        root = self.folder()
        servers = self.servers()
        with servers.one_at_a_time():
            if (server := self.found(servers)) is not None:  # one server per tenant
                report = {**self.shown(server), "note": self.restart_note(server, p)}
                return self.synced(root, report)
            if not p.wait:
                return self.started(servers, root, p.port)[1]
            outcome = self.synced(root, {})  # before the server holds the call
            launched = servers.start(root.os_path_to_write(), port=p.port, foreground=True)
        report = {**self.shown(launched.server), **outcome.report}
        report["exit_code"] = servers.wait(launched)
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
    asks_first = "JupyterLab stops with every kernel it runs, and what they hold in memory is gone."
    # stopping changes no data: it works in an archived tenant too, where a server started
    # before the archive would go on writing; the artifacts' sync is skipped there
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        servers = self.servers()
        running = servers.running(prune=True)
        stopped = [s for s in running if servers.stop(s)]
        report: Report = {"stopped": [s.public() for s in stopped]}
        for server in running:
            if server not in stopped and not servers.gone(server):
                raise self.silent(servers, server)
        notes = [] if running else [f"no JupyterLab runs for {self.context.tenant.name}"]
        notes += [
            f"JupyterLab (process {s.pid}) was asked to stop and is still ending; "
            f"{self.command('list')} shows it until it is gone"
            for s in stopped
            if not servers.ended(s)
        ]
        tenant = self.context.tenant
        folder = None
        if tenant.archived or tenant.read_only:
            notes.append(
                f"the notebooks' artifacts are left as they are: {tenant.name} takes no change"
            )
        else:
            found = self.context.dispatch("storage.path", scope=SCOPE, check=False)
            folder = found.value if found.ok else None  # none until the scope is made
        if notes:
            report["note"] = "; ".join(notes)
        return self.synced(folder, report)


class List(_Notebook):
    """List this tenant's running JupyterLab servers (pid, port, URL without its token).

    `answers` is false for one that runs and gives no answer now."""

    name = "notebook.list"
    safety_tier = "S0"
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"servers": [s.public() for s in self.servers().running()]})


class Reach(_Notebook):
    """Say how the console's server reaches this tenant's JupyterLab, its token included.

    The token is in the value, which no result shows and no run keeps; the report has what
    `notebook.list` says of it, or None when none runs. NOT_INSTALLED when none could. One that
    gives no answer now is where it was: a page that is open there goes on once it does."""

    name = "notebook.reach"
    safety_tier = "S0"
    reads_only = True
    hidden = True

    def on_handle(self, request: Request) -> Outcome:
        running = self.servers().running()
        if not running:
            self.need_jupyterlab()
            return Outcome(report={"server": None})
        server = running[0]
        self.context.mark_secret(server.token)
        return Outcome(report={"server": server.public()}, value=server)


class Open(_Notebook):
    """Open a notebook, or the folder, in JupyterLab in the browser (--vscode: in VS Code).

    JupyterLab is started as `start` does when none runs; VS Code opens the folder on main's
    Python."""

    name = "notebook.open"
    params_cls = OpenParams
    history_keys = ("folder", "editor", "url")

    def on_handle(self, request: Request) -> Outcome:
        p: OpenParams = request.params
        if not p.vscode:
            return self.browser(p.notebook)
        if p.notebook is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "VS Code opens the notebooks folder, not one notebook",
                "Leave out the notebook and open it from VS Code's explorer: "
                f"{self.command('open --vscode')}; or leave out --vscode to open it in "
                "JupyterLab.",
            )
        return self.vscode()

    def browser(self, notebook: str | None) -> Outcome:
        self.need_jupyterlab()
        folder = self.folder()
        path = self.notebook(folder, notebook) if notebook else ""
        servers = self.servers()
        with servers.one_at_a_time():
            running = self.found(servers)
            if running is not None:
                server, outcome = running, self.synced(folder, self.shown(running))
            else:
                server, outcome = self.started(servers, folder, None)
        self.machine.open_browser(servers.redirect(server, path))
        report = {
            **outcome.report,
            "folder": server.folder,
            "editor": "jupyterlab",
            "url": server.page_url(path),
            "started": running is None,
        }
        return dataclasses.replace(outcome, report=report)

    def vscode(self) -> Outcome:
        code = self.machine.find_code()
        if code is None:
            raise not_installed("VS Code's `code` command", CODE_HINT)
        if not self.machine.importable("ipykernel"):
            raise not_installed("ipykernel (main's kernel in VS Code)")
        folder = self.folder()
        kept = self.settings(folder / VSCODE)
        where = folder.os_path_to_write()
        # one constant argument, the folder as cwd: `code` is a batch file on Windows, where
        # a path in its arguments could be read as commands
        exit_code = self.machine.launch([code, "."], cwd=where)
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


class Doctor(_OnMachine):
    """Test main's packages against toft's lock, and find servers of archived tenants.

    A cell's `!pip install` or `!pip uninstall` changes main's packages."""

    name = "notebook.doctor"
    safety_tier = "S0"
    needs_tenant = False  # main's packages, and every tenant's servers

    def on_handle(self, request: Request) -> Outcome:
        notes: list[DoctorNote] = []
        if self.machine.find_code() is None:
            notes.append(
                DoctorNote(
                    code="VSCODE_NOT_INSTALLED",
                    message="VS Code's `code` command is not on PATH: notebook open --vscode "
                    "and storage open need it (JupyterLab and every other operation do not)",
                    hint=CODE_HINT,
                )
            )
        findings, report = self.drift(notes)
        findings += self.archived_servers()
        return Outcome(report={**report, "notes": notes}, warnings=tuple(findings))

    def drift(self, notes: list[DoctorNote]) -> tuple[list[Issue], Report]:
        """A PACKAGE_DRIFT finding per package out of step with the lock."""
        data = self.machine.lock()
        if data is None:
            notes.append(
                DoctorNote(
                    code="NOT_A_CHECKOUT",
                    message="main is not installed from toft's checkout, so there is no lock "
                    "to hold its packages to",
                    hint="Install toft from its repository: clone it and run uv sync in it.",
                )
            )
            return [], {"drifted": []}
        lock = drift.Lock.read(data)
        packages = drift.named(self.machine.packages())
        drifted = drift.drifted(packages, lock)
        fix = f"In toft's checkout, run: {drift.sync_command(packages, lock)}"
        shown = [
            {"name": d.name, "installed": d.installed, "locked": list(d.locked)} for d in drifted
        ]
        return [Issue("PACKAGE_DRIFT", d.text(), fix) for d in drifted], {"drifted": shown}

    def archived_servers(self) -> list[Issue]:
        """A finding per JupyterLab that runs for an archived tenant: it may write there."""
        home = toft_home()
        found = []
        for record in read_tenants(home):
            if record.status != "archived":
                continue
            tenant = TenantContext.at(home, record.name, archived=True)
            servers = jupyter.Servers(tenant, names(tenant.name), self.machine.processes)
            found += [
                Issue(
                    "NOTEBOOK_IN_ARCHIVED_TENANT",
                    f"JupyterLab (pid {server.pid}) runs for {tenant.name}, which is archived, "
                    "and may still save notebooks there",
                    f"Stop it: toft --tenant {tenant.name} notebook stop",
                )
                for server in servers.running()
            ]
        return found


class Write(_Notebook):
    """Write a new notebook into the folder, for a module that lays one out (`pipeline.new`).

    A file that is there is never written over, and a reader never sees half of a new one. It is
    written without JupyterLab too, with a warning (NOT_INSTALLED) that nothing here opens it."""

    name = "notebook.write"
    params_cls = WriteParams
    hidden = True
    child_only = True
    history_keys = ("notebook",)

    def on_handle(self, request: Request) -> Outcome:
        p: WriteParams = request.params
        if not registration.is_notebook(p.path):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`path` names no notebook",
                "End it with a name and .ipynb: orders.ipynb.",
            )
        data = document.written(p.cells)
        self.folder()
        made = self.context.dispatch("storage.write_file", data, scope=SCOPE, path=p.path).report
        done = registration.keep(self.context, made["rel_path"])
        missing = () if self.machine.importable("jupyterlab") else (_opens_nothing(),)
        return Outcome(
            report={"notebook": made["rel_path"], "path": made["path"]},
            warnings=(*self.first_use, *missing, *done.warnings),
            artifacts=tuple(done.ids),
        )


def _opens_nothing() -> Issue:
    return Issue.from_error(
        not_installed("JupyterLab", f"{INSTALL_HINT}. VS Code opens it without that.")
    )


class Trash(_Notebook):
    """Put a notebook into the trash, for the console's Undo of making one.

    What is typed in JupyterLab and not saved is in no file: only the page that has it open knows.
    So one that is open in more pages than the caller knows to have it saved (`saved_in`) is left as
    it is (NOTEBOOK_OPEN) unless `while_open`. JupyterLab tells of those with a kernel. One that is
    open without, or in VS Code, is not known to be."""

    name = "notebook.trash"
    params_cls = TrashParams
    hidden = True
    asks_first = "The notebook goes to the trash, and no operation brings one back from there."
    history_keys = ("trash_id",)

    def on_handle(self, request: Request) -> Outcome:
        p: TrashParams = request.params
        folder = self.folder()
        name = self.notebook(folder, p.notebook)
        if not registration.is_notebook(name):
            raise self.no_notebook(folder, p.notebook)
        if not p.while_open:
            self.refuse_open(name, p.saved_in)
        gone = self.context.dispatch("storage.trash", scope=SCOPE, path=name).report
        return self.synced(folder, {"notebook": name, "trash_id": gone["trash_id"]})

    def refuse_open(self, name: str, saved_in: int) -> None:
        for server in self.servers().running():
            try:
                pages = self.machine.processes.opened(server)
            except (OSError, ValueError):
                raise _maybe_open(
                    f"JupyterLab gives no answer now, so toft can't tell whether {name} is open "
                    "there with cells that are not saved",
                    "Wait a moment, then try again.",
                ) from None
            its = same_name_key(name)
            if sum(n for path, n in pages.items() if same_name_key(path) == its) > saved_in:
                raise _maybe_open(
                    f"JupyterLab has {name} open, where cells of it may not be saved",
                    "Look there first, in each tab: what is not saved would be lost.",
                )


def _maybe_open(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.CONFLICT, "NOTEBOOK_OPEN", message, hint)


HANDLERS = (Start, Stop, List, Reach, Open, Write, Trash, Doctor)
