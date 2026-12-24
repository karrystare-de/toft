"""JupyterLab servers for a tenant, and VS Code's `code` command (the design, "Notebooks").
The notebook module runs main's notebooks through here; it names its own folder, codes and
commands (`Names`), so another module can run its servers the same way.

- **Runtime files.** A module's servers keep theirs (`jpserver-<pid>.json`, the kernels'
  connection files, the config toft writes, the server's log, and the server's own Jupyter
  config, data and temporary folders) in a private folder in the tenant's `temp/`
  (`Names.runtime`). The temporary folder is emptied as a server starts (none runs then;
  Windows refuses to remove a folder a running server holds), so what a server leaves there
  (a blank config folder each start) never piles up. A server is
  found through those files, and its liveness and shutdown go over its HTTP API, so they
  work the same on every platform (no signals), never through a proxy (the token is in the
  request).
- **What keeps a server to its owner.** Its token is in the config file toft writes for each
  start, never on its command line (anyone on the machine can read a command line). The
  settings that guard it are pinned on its command line (`PINNED`), which no config file
  overrides: 127.0.0.1 only, never as root, no other origin, XSRF checked, the terminal off,
  the extension manager read-only, toft's identity provider and authorizer, the caller's
  contents manager, and the server extensions by name (`EXTENSIONS`; the terminal's only
  when the caller turns it on). And no other Jupyter config is read at all: the server gets
  Jupyter folders of its own and `JUPYTER_NO_CONFIG`, and none of the caller's `JUPYTER_*`
  variables, so a `jupyter_config.json` in the user's, the system's or a variable's folder
  changes nothing, and nothing the server writes reaches the user's own Jupyter folders.
- **What its kernels get** (`kernel_variables`): `TOFT_HOME`, `TOFT_TENANT` and the
  session's environment (`TOFT_ENVIRONMENT`), so `toft.init()` there opens the tenant with no
  argument, and the tenant's `temp/` as `TEMP`, `TMP` and `TMPDIR`. The server runs with
  the first three, and the last through the kernel spec toft writes in its data folder
  (`KERNEL`), which it finds before the virtual environment's.
- **The seams.** `Processes` starts a server and calls it (`LOCAL` is the real one), and
  `launch`, `find_code` and `open_browser` run VS Code and the browser: tests replace them, so
  no unit test starts a process or listens anywhere.
"""

from __future__ import annotations

import contextlib
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import try_lock, unlock, wait_for
from toft.core.paths import (
    TEMP,
    held_open,
    locate,
    make_private_folder,
    while_held,
    write_atomic,
)
from toft.core.tenant import (
    ENVIRONMENT_VARIABLE,
    HOME_VARIABLE,
    TENANT_VARIABLE,
    TenantContext,
    toft_home,
)

CONFIG = "toft-server.json"
OPEN_PAGE = "toft-open.html"  # opens a server's page in the browser, logged in
LOG = "server.log"  # a server's output, when it runs in the background
STARTING = "start.lock"  # held while a server is looked for and started
INFO = "jpserver-*.json"  # what a running server writes about itself
LOOPBACK = "127.0.0.1"
START_TIMEOUT = 120.0  # seconds: a first start builds JupyterLab's caches
STOP_TIMEOUT = 30.0  # seconds a server has to end once its shutdown is asked
LET_GO = 5.0  # seconds one that answers no more has to let go of its temporary folder
POLL = 0.25
TOKEN = re.compile(r"(token=)[^\s&]+")
TEMP_VARIABLES = ("TEMP", "TMP", "TMPDIR")
SERVER_TEMP = "tmp"  # a server's temporary folder, in its runtime folder
KERNEL = "python3"  # the kernel spec toft writes, in place of main's own (ipykernel's)
# the server extensions a server runs, by name: JupyterLab, its code intelligence and the
# classic notebook's routes; the terminal's only when the caller turns the terminal on
EXTENSIONS = ("jupyterlab", "jupyter_lsp", "notebook_shim")
TERMINAL = "jupyter_server_terminals"
# the caller's variables a server never inherits: Jupyter's own, which would point it at other
# config, data or kernels, and a running server's or kernel's
FOREIGN = ("JUPYTER_", "JPY_")
# the settings that guard a server, on its command line, which wins over every config file
PINNED: dict[str, str] = {
    "ServerApp.ip": LOOPBACK,
    "ServerApp.allow_remote_access": "False",
    "ServerApp.local_hostnames": "localhost",
    "ServerApp.allow_origin": "",
    "ServerApp.allow_origin_pat": "",
    "ServerApp.disable_check_xsrf": "False",
    "ServerApp.allow_root": "False",
    "ServerApp.identity_provider_class": "jupyter_server.auth.identity.PasswordIdentityProvider",
    "ServerApp.authorizer_class": "jupyter_server.auth.authorizer.AllowAllAuthorizer",
    "PasswordIdentityProvider.hashed_password": "",
    "PasswordIdentityProvider.allow_password_change": "False",
    "LabApp.extension_manager": "readonly",
}
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Process(Protocol):
    """What `popen` gives back: a started process."""

    pid: int

    def poll(self) -> int | None: ...

    def wait(self, timeout: float | None = None) -> int: ...


@dataclass(frozen=True)
class Server:
    """One running JupyterLab, as its runtime file tells: its process, port, base URL
    (`http://127.0.0.1:8888/`), its root folder and its token, which only `full_url`
    shows; `since`: when it wrote that file, as it began to answer."""

    pid: int
    port: int
    url: str
    folder: str
    token: str = field(repr=False)
    since: str | None = None

    @classmethod
    def read(cls, info: Mapping[str, Any], since: str | None = None) -> Server | None:
        """The server a runtime file describes; None for a file that is not one."""
        keys = ("pid", "port", "url", "root_dir", "token")
        types = (int, int, str, str, str)
        if not all(isinstance(info.get(k), t) for k, t in zip(keys, types, strict=True)):
            return None
        return cls(info["pid"], info["port"], info["url"], info["root_dir"], info["token"], since)

    @property
    def lab_url(self) -> str:
        """JupyterLab's address, without the token: what a report may show."""
        return self.url.rstrip("/") + "/lab"

    @property
    def full_url(self) -> str:
        """The address that logs in: for a terminal's eyes only, never a report."""
        return self.login_url()

    def page_url(self, path: str = "") -> str:
        """JupyterLab's address of `path` (a notebook, by its path in the root), or of the
        root, without the token."""
        return f"{self.lab_url}/tree/{urllib.parse.quote(path)}" if path else self.lab_url

    def login_url(self, path: str = "") -> str:
        """`page_url(path)` with the token: for a terminal or a private page only."""
        return f"{self.page_url(path)}?token={urllib.parse.quote(self.token)}"

    def public(self) -> dict[str, Any]:
        """What a report may show of it: everything but the token."""
        return {
            "pid": self.pid,
            "port": self.port,
            "url": self.lab_url,
            "folder": self.folder,
            "since": self.since,
        }


@dataclass(frozen=True)
class Launched:
    """A server toft started, and its process: `log` is where its output goes when it runs
    in the background, None in the foreground."""

    server: Server
    process: Process = field(repr=False)
    log: str | None


@dataclass(frozen=True)
class Names:
    """What the module running the servers calls things: the folder in the tenant's `temp/`
    for their runtime files, the codes of a start that fails or is slow, the command that
    lists its servers, and its contents manager and kernel manager (classes of its own
    in `jupyter_server`'s place, by import path), if it has them."""

    runtime: str
    failed: str
    slow: str
    list_command: str
    contents_manager: str | None = None
    kernel_manager: str | None = None


class Processes(Protocol):
    """How servers are started and called: `LOCAL` for real, a fake in tests."""

    def popen(
        self, argv: list[str], *, cwd: Path, env: Mapping[str, str], log: Path | None
    ) -> Process: ...

    def alive(self, server: Server) -> bool: ...

    def shutdown(self, server: Server) -> None: ...


# -- the seams --------------------------------------------------------------------------------


def popen(argv: list[str], *, cwd: Path, env: Mapping[str, str], log: Path | None) -> Process:
    """Start a server. With a `log`, in the background: detached from this process and its
    terminal, its output to `log`. Without one, in the foreground: its output to the
    terminal, in a process group of its own, so Ctrl-C reaches toft, which stops it."""
    kwargs: dict[str, Any] = {"cwd": cwd, "env": dict(env), "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        if log is not None:  # a console of its own, hidden: closing the terminal spares it
            flags |= subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
        kwargs["creationflags"] = flags
    elif log is not None:
        kwargs["start_new_session"] = True
    else:
        kwargs["process_group"] = 0
    if log is None:
        return subprocess.Popen(argv, **kwargs)
    with open(log, "ab") as out:
        return subprocess.Popen(argv, stdout=out, stderr=subprocess.STDOUT, **kwargs)


def _call(server: Server, path: str, method: str = "GET") -> None:
    request = urllib.request.Request(
        server.url.rstrip("/") + path,
        method=method,
        headers={"Authorization": f"token {server.token}"},
    )
    with _NO_PROXY.open(request, timeout=5):  # the server's own local address
        pass


def alive(server: Server) -> bool:
    """Whether the server answers: an HTTP error (5xx) is still a live server, a failed
    connection means it is gone, and so does an answer that refuses its token. That one is
    another server's, on the port of one that was killed and left its runtime file."""
    try:
        _call(server, "/api/status")
    except urllib.error.HTTPError as exc:
        return exc.code not in (401, 403)
    except OSError:
        return False
    return True


def shutdown(server: Server) -> None:
    """Ask the server to stop: it shuts its kernels down and removes its runtime file."""
    _call(server, "/api/shutdown", "POST")


class _Local:
    """Real processes and HTTP calls."""

    def popen(
        self, argv: list[str], *, cwd: Path, env: Mapping[str, str], log: Path | None
    ) -> Process:
        return popen(argv, cwd=cwd, env=env, log=log)

    def alive(self, server: Server) -> bool:
        return alive(server)

    def shutdown(self, server: Server) -> None:
        shutdown(server)


LOCAL: Processes = _Local()


def launch(argv: list[str], *, cwd: Path, env: Mapping[str, str] | None = None) -> int:
    """Run a short command and give its exit code: VS Code's `code`, which hands the folder
    to VS Code and ends. It gets `env`, or main's process variables as they are: a VS Code it
    starts serves every folder, not only this tenant's (the tenant goes in the folder's env
    file). TimeoutExpired when it has not ended within LAUNCH_TIMEOUT seconds; OSError when
    it can't start."""
    done = subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=LAUNCH_TIMEOUT,
        check=False,
    )
    return done.returncode


LAUNCH_TIMEOUT = 120  # seconds: `code` hands the folder to VS Code and ends


def find_code() -> str | None:
    """VS Code's `code` command, or None when it is not on PATH."""
    return shutil.which("code")


def open_browser(page: Path) -> None:
    """Open a local page (a server's redirect file) in the default browser."""
    webbrowser.open(page.as_uri())


# -- what a tenant's kernels get --------------------------------------------------------------


def within_root(os_path: str, root: str) -> bool:
    """Whether `os_path`, a file a server serves, lies in its `root` once links and junctions
    are followed: a contents manager refuses any other (the notebook module's)."""
    real = os.path.normcase(os.path.realpath(os_path))
    top = os.path.normcase(os.path.realpath(root))
    return real == top or real.startswith(top.rstrip(os.sep) + os.sep)


def kernel_variables(tenant: TenantContext) -> dict[str, str]:
    """The process variables a kernel for `tenant` gets: toft's home, the tenant, the
    session's environment when there is one, and the tenant's `temp/` for temporary
    files."""
    temp = str(Path(tenant.temp).resolve())
    found = {
        HOME_VARIABLE: str(toft_home().resolve()),
        TENANT_VARIABLE: tenant.name,
        **dict.fromkeys(TEMP_VARIABLES, temp),
    }
    if tenant.environment is not None:
        found[ENVIRONMENT_VARIABLE] = tenant.environment
    return found


def _process_variables(variables: Mapping[str, str]) -> dict[str, str]:
    """Main's process variables, without its environment and its Jupyter variables
    (`FOREIGN`), with `variables` over them."""
    kept = {
        k: v
        for k, v in os.environ.items()
        if k.upper() != ENVIRONMENT_VARIABLE and not k.upper().startswith(FOREIGN)
    }
    return {**kept, **variables}


def jupyter_variables(runtime: Path) -> dict[str, str]:
    """The Jupyter folders a server keeps to itself, all in its runtime folder, its own data
    folder first (so toft's kernel spec is the one found), no other Jupyter config read
    (`JUPYTER_NO_CONFIG`), and its temporary files in its runtime folder too."""
    return {
        "JUPYTER_RUNTIME_DIR": str(runtime),
        "JUPYTER_CONFIG_DIR": str(runtime / "config"),
        "JUPYTER_DATA_DIR": str(runtime / "data"),
        "JUPYTER_CONFIG_PATH": "",
        "JUPYTER_PATH": "",
        "JUPYTER_PREFER_ENV_PATH": "0",
        "JUPYTER_NO_CONFIG": "1",
        **dict.fromkeys(TEMP_VARIABLES, str(runtime / SERVER_TEMP)),
    }


def kernel_spec(tenant: TenantContext) -> dict[str, Any]:
    """The kernel spec a server's kernels start from: main's Python with ipykernel, as
    ipykernel's own spec has it, and the tenant's `temp/` for their temporary files."""
    temp = kernel_variables(tenant)
    return {
        "argv": [sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"],
        "display_name": "Python 3 (ipykernel)",
        "language": "python",
        "metadata": {"debugger": True},
        "env": {name: temp[name] for name in TEMP_VARIABLES},
    }


def pinned(names: Names, *, browser: bool, terminal: bool = False) -> list[str]:
    """The command-line words that pin a server's guarding settings (`PINNED`), its server
    extensions (`EXTENSIONS`, and the terminal's when `terminal` is on, refused otherwise),
    its contents and kernel managers and whether it opens a browser."""
    extensions = {**dict.fromkeys(EXTENSIONS, True), TERMINAL: terminal}
    words = {
        **PINNED,
        "ServerApp.terminals_enabled": str(terminal),
        "ServerApp.jpserver_extensions": repr(extensions),
        "ServerApp.open_browser": str(browser),
    }
    if names.contents_manager:
        words["ServerApp.contents_manager_class"] = names.contents_manager
    if names.kernel_manager:
        words["AsyncMappingKernelManager.kernel_manager_class"] = names.kernel_manager
    return [f"--{key}={value}" for key, value in words.items()]


def settings(root: str, port: int | None, token: str, *, terminal: bool = False) -> dict[str, Any]:
    """The config file a server starts with: rooted at `root`, on `port` (else a free one),
    behind `token`. The guarding settings are in it too, and pinned on its command line."""
    server: dict[str, Any] = {
        "ip": LOOPBACK,
        "allow_remote_access": False,
        "allow_root": False,
        "terminals_enabled": terminal,
        "root_dir": root,
    }
    if port is not None:
        server |= {"port": port, "port_retries": 0}
    return {
        "ServerApp": server,
        "IdentityProvider": {"token": token},
        "LabApp": {"extension_manager": "readonly"},
    }


# -- a tenant's servers -----------------------------------------------------------------------


class Servers:
    """A tenant's JupyterLab servers, through their runtime files in its `temp/<runtime>/`."""

    def __init__(self, tenant: TenantContext, names: Names, processes: Processes = LOCAL) -> None:
        self._tenant = tenant
        self._names = names
        self._processes = processes
        self._folder = Path(tenant.temp) / names.runtime

    def running(self, *, prune: bool = False) -> list[Server]:
        """The servers that answer, by their runtime files' names. `prune` removes the files
        of those that do not (a server that crashed leaves its file)."""
        found = []
        for file in sorted(self._folder.glob(INFO)) if self._folder.is_dir() else []:
            server = _read(file)
            if server is not None and self._processes.alive(server):
                found.append(server)
            elif prune:
                file.unlink(missing_ok=True)
        return found

    @contextlib.contextmanager
    def one_at_a_time(self) -> Iterator[None]:
        """No other start of the tenant's looks for a server, or starts one, in this block: two
        at once (two pages of the console, or one and a terminal) would each find none. It waits
        for one that goes on; the code of a slow start when that takes too long."""
        path = self._made() / STARTING
        lock = wait_for(lambda: try_lock(path), wait_s=START_TIMEOUT, every_s=POLL)
        if lock is None:
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                self._names.slow,
                f"another start of JupyterLab goes on for {START_TIMEOUT:g}s already",
                f"It may still be starting: list the running servers: {self._names.list_command}",
            )
        try:
            yield
        finally:
            unlock(lock)

    def start(
        self, root: Path, *, port: int | None, foreground: bool, terminal: bool = False
    ) -> Launched:
        """Start a server rooted at `root` (the folder its file browser shows), wait until it
        answers and give it. In the foreground its output goes to the terminal and it opens
        a browser; in the background its output goes to its log. Its terminal is off unless
        `terminal`."""
        folder = self._made()
        token = secrets.token_urlsafe(32)
        config = folder / CONFIG
        found = settings(str(root), port, token, terminal=terminal)
        write_atomic(config, json.dumps(found, indent=2).encode())
        self._emptied(folder / SERVER_TEMP)
        make_private_folder(folder / SERVER_TEMP)
        self._write_kernel_spec(folder)
        variables = {**kernel_variables(self._tenant), **jupyter_variables(folder)}
        argv = [
            sys.executable,
            "-m",
            "jupyterlab",
            f"--config={config}",
            *pinned(self._names, browser=foreground, terminal=terminal),
        ]
        log = None if foreground else folder / LOG
        before = set(folder.glob(INFO))
        env = _process_variables(variables)
        process = self._processes.popen(argv, cwd=root, env=env, log=log)
        server = self._answering(before, process, log)
        return Launched(server, process, None if log is None else str(log))

    def wait(self, launched: Launched) -> int:
        """Wait for a foreground server to end, and give its exit code. Whatever stops the
        wait (Ctrl-C, SIGTERM) stops the server first, then goes on."""
        try:
            return launched.process.wait()
        except BaseException:
            self.stop(launched.server)
            # past the timeout it is still shutting down, its kernels first: let it
            with contextlib.suppress(subprocess.TimeoutExpired):
                launched.process.wait(timeout=STOP_TIMEOUT)
            raise

    def stop(self, server: Server) -> bool:
        """Ask `server` to stop; False when it can't be reached (it is gone already)."""
        try:
            self._processes.shutdown(server)
        except urllib.error.HTTPError:
            return True  # it answered: it is shutting down
        except OSError:
            return False
        return True

    def ended(self, server: Server) -> bool:
        """Wait until `server`, asked to stop, answers no more: it shuts its kernels down first,
        and a start that finds it meanwhile would take it for one that runs. False when it still
        answers after `STOP_TIMEOUT` seconds."""
        deadline = time.monotonic() + STOP_TIMEOUT
        while self._processes.alive(server):
            if time.monotonic() >= deadline:
                return False
            time.sleep(POLL)
        return True

    def redirect(self, server: Server, path: str = "") -> Path:
        """A private page in the runtime folder that opens `server`'s page of `path` logged
        in, for the browser: the token goes in no command line and no report."""
        page = self._made() / OPEN_PAGE
        url = html.escape(server.login_url(path), quote=True)
        text = (
            '<!DOCTYPE html><html><head><meta charset="utf-8">'
            f'<meta http-equiv="refresh" content="0;url={url}"><title>JupyterLab</title>'
            f'</head><body><a href="{url}">Open JupyterLab</a></body></html>\n'
        )
        write_atomic(page, text.encode("utf-8"))
        return page

    def _write_kernel_spec(self, folder: Path) -> None:
        """Toft's kernel spec, in the server's data folder (`kernel_spec`)."""
        spec = folder / "data" / "kernels" / KERNEL
        spec.mkdir(parents=True, exist_ok=True)
        text = json.dumps(kernel_spec(self._tenant), indent=2)
        write_atomic(spec / "kernel.json", text.encode("utf-8"))

    def _emptied(self, folder: Path) -> None:
        """Remove `folder`, a server's temporary folder, with what is in it, before a start:
        links in it are removed, never followed, and a link in its place is refused
        (shutil.rmtree's rules, junctions included). On Windows a server that just stopped can
        hold it for a moment more: it is tried again for `LET_GO` seconds."""
        try:
            while_held(lambda: shutil.rmtree(folder), for_s=LET_GO)
        except FileNotFoundError:
            return  # none yet
        except PermissionError as exc:
            if not held_open(exc):
                raise
            raise HandlerError(
                ErrorCategory.CONFLICT,
                self._names.failed,
                f"a JupyterLab still holds its temporary folder, {folder}",
                f"One may still be stopping: wait a moment, then start again; "
                f"{self._names.list_command} shows the running ones.",
            ) from exc

    def _made(self) -> Path:
        """The runtime folder, made private when missing, and refused when a link on its
        way leads elsewhere: a server would write its token there."""
        for folder in (Path(self._tenant.temp), self._folder):
            if not os.path.isdir(folder):
                with contextlib.suppress(FileExistsError):  # made meanwhile; a file: below
                    make_private_folder(folder)
        where = locate(toft_home(), self._tenant.name, self._folder)
        wanted = (TEMP, self._names.runtime.casefold())
        if (where.area, where.rest.casefold()) != wanted or not self._folder.is_dir():
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "PATH_OUTSIDE_SCOPE",
                f"the tenant's temp/{self._names.runtime} folder leads elsewhere through a link, "
                "or is a file",
                f"Remove the link (or junction, or file) at {self._folder} itself, never what "
                "it leads to, then run the command again.",
            )
        return self._folder

    def _answering(self, before: set[Path], process: Process, log: Path | None) -> Server:
        """The server `process` started, once it wrote its runtime file and answers. That
        is the runtime file new since the start: on Windows a venv's python.exe runs Python
        in a process of its own, so the server's pid is not the one started."""
        deadline = time.monotonic() + START_TIMEOUT
        while True:
            for file in sorted(set(self._folder.glob(INFO)) - before):
                server = _read(file)
                if server is not None and self._processes.alive(server):
                    return server
            code = process.poll()
            if code is not None:
                raise HandlerError(
                    ErrorCategory.EXTERNAL,
                    self._names.failed,
                    f"JupyterLab stopped while starting (exit code {code})",
                    _log_hint(log),
                )
            if time.monotonic() >= deadline:
                where = log or "its output above"
                raise HandlerError(
                    ErrorCategory.EXTERNAL,
                    self._names.slow,
                    f"JupyterLab did not answer within {START_TIMEOUT:g}s",
                    f"It may still be starting: see {where}, then list the running servers: "
                    f"{self._names.list_command}",
                )
            time.sleep(POLL)


def _read(file: Path) -> Server | None:
    try:
        info = json.loads(file.read_text(encoding="utf-8"))
        written = datetime.fromtimestamp(file.stat().st_mtime, UTC)
    except (OSError, ValueError):
        return None  # still being written, or no server's
    since = written.isoformat(timespec="seconds")
    return Server.read(info, since) if isinstance(info, dict) else None


def _log_hint(log: Path | None) -> str:
    if log is None:
        return "Its output is above: fix what it says, then start it again."
    return f"Its log ends: {log_tail(log)} (all of it: {log})"


def log_tail(log: Path, lines: int = 5) -> str:
    """The log's last lines, each token in them redacted (a server may log its login URL)."""
    try:
        text = log.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
    except OSError:
        return ""
    return TOKEN.sub(r"\1***", " | ".join(t.strip() for t in text if t.strip()))
