"""The editors main's notebooks run in: a tenant's JupyterLab servers, and VS Code on its
notebooks folder (the design, "Notebooks"). The notebook module starts both through here.

- **Runtime files.** A tenant's servers keep theirs (`jpserver-<pid>.json`, the kernels'
  connection files, the config toft writes and the server's log) in the tenant's
  `temp/notebook/`, a private folder. A server is found through those files, and its
  liveness and shutdown go over its HTTP API, so they work the same on every platform (no
  signals), and never through a proxy (the token is in the request).
- **What keeps a server to its owner,** all in the config file toft writes for each start:
  it listens on 127.0.0.1 only, never as root, with a token toft makes, never disabled and
  never on its command line (anyone on the machine can read a command line); its terminal
  is off and its extension manager read-only, as either could install packages into main
  and break what toft fixed. Its own log shows the URL as `token=...` for a token from a
  config, and the log lines toft repeats are redacted too.
- **What its kernels get:** `TOFT_HOME`, `TOFT_TENANT` and the session's environment
  (`TOFT_ENVIRONMENT`), so `toft.init()` there opens the tenant with no argument, and the
  tenant's `temp/` as `TEMP`, `TMP` and `TMPDIR` (`kernel_variables`).
- **The seams.** `popen` and `launch` run processes, `alive` and `shutdown` call a server:
  tests replace them, so no unit test starts a process or listens anywhere.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import TEMP, locate, make_private_folder, write_atomic
from toft.core.tenant import (
    ENVIRONMENT_VARIABLE,
    HOME_VARIABLE,
    TENANT_VARIABLE,
    TenantContext,
    toft_home,
)

RUNTIME = "notebook"  # temp/notebook/: the tenant's servers' runtime files
CONFIG = "toft-server.json"  # the config toft writes for a start
LOG = "server.log"  # a server's output, when it runs in the background
INFO = "jpserver-*.json"  # what a running server writes about itself
LOCAL = "127.0.0.1"
START_TIMEOUT = 120.0  # seconds: a first start builds JupyterLab's caches
STOP_TIMEOUT = 30.0  # seconds a foreground server has to end once its shutdown is asked
POLL = 0.25
TOKEN = re.compile(r"(token=)[^\s&]+")
TEMP_VARIABLES = ("TEMP", "TMP", "TMPDIR")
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
    shows."""

    pid: int
    port: int
    url: str
    folder: str
    token: str = field(repr=False)

    @classmethod
    def read(cls, info: Mapping[str, Any]) -> Server | None:
        """The server a runtime file describes; None for a file that is not one."""
        keys = ("pid", "port", "url", "root_dir", "token")
        types = (int, int, str, str, str)
        if not all(isinstance(info.get(k), t) for k, t in zip(keys, types, strict=True)):
            return None
        return cls(info["pid"], info["port"], info["url"], info["root_dir"], info["token"])

    @property
    def lab_url(self) -> str:
        """JupyterLab's address, without the token: what a report may show."""
        return self.url.rstrip("/") + "/lab"

    @property
    def full_url(self) -> str:
        """The address that logs in: for a terminal's eyes only, never a report."""
        return f"{self.lab_url}?token={self.token}"

    def public(self) -> dict[str, Any]:
        """What a report may show of it: everything but the token."""
        return {"pid": self.pid, "port": self.port, "url": self.lab_url, "folder": self.folder}


@dataclass(frozen=True)
class Launched:
    """A server toft started, and its process: `log` is where its output goes when it runs
    in the background, None in the foreground."""

    server: Server
    process: Process = field(repr=False)
    log: str | None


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
    """Whether the server answers at all: an HTTP error (403, 5xx) is still a live server;
    only a failed connection means it is gone."""
    try:
        _call(server, "/api/status")
    except urllib.error.HTTPError:
        return True
    except OSError:
        return False
    return True


def shutdown(server: Server) -> None:
    """Ask the server to stop: it shuts its kernels down and removes its runtime file."""
    _call(server, "/api/shutdown", "POST")


def launch(argv: list[str], *, cwd: Path) -> int:
    """Run a short command and give its exit code: VS Code's `code`, which hands the folder
    to VS Code and ends. It gets main's process variables as they are: a VS Code it starts
    serves every folder, not only this tenant's (the tenant goes in the folder's env file)."""
    done = subprocess.run(
        argv,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=120,
        check=False,
    )
    return done.returncode


def find_code() -> str | None:
    """VS Code's `code` command, or None when it is not on PATH."""
    return shutil.which("code")


# -- what a tenant's kernels get --------------------------------------------------------------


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


def _environment(variables: Mapping[str, str]) -> dict[str, str]:
    """Main's process variables with `variables` over them, and no environment but theirs."""
    kept = {k: v for k, v in os.environ.items() if k.upper() != ENVIRONMENT_VARIABLE}
    return {**kept, **variables}


def settings(root: str, port: int | None, token: str, *, browser: bool) -> dict[str, Any]:
    """The config a server starts with (the module's docstring says why each is there):
    rooted at `root`, on `port` (else a free one), behind `token`, opening a browser only
    when `browser`."""
    server: dict[str, Any] = {
        "ip": LOCAL,
        "allow_remote_access": False,
        "allow_root": False,
        "terminals_enabled": False,
        "root_dir": root,
        "open_browser": browser,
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
    """A tenant's JupyterLab servers, through their runtime files in its `temp/notebook/`."""

    def __init__(self, tenant: TenantContext) -> None:
        self._tenant = tenant
        self._folder = Path(tenant.temp) / RUNTIME

    def running(self, *, prune: bool = False) -> list[Server]:
        """The servers that answer, by their runtime files' names. `prune` removes the files
        of those that do not (a server that crashed leaves its file)."""
        found = []
        for file in sorted(self._folder.glob(INFO)) if self._folder.is_dir() else []:
            server = _read(file)
            if server is not None and alive(server):
                found.append(server)
            elif prune:
                file.unlink(missing_ok=True)
        return found

    def start(self, root: Path, *, port: int | None, foreground: bool) -> Launched:
        """Start a server rooted at `root` (the notebooks scope's folder), wait until it
        answers and give it. In the foreground its output goes to the terminal and it opens
        a browser; in the background its output goes to its log."""
        folder = self._made()
        token = secrets.token_urlsafe(32)
        config = folder / CONFIG
        chosen = settings(str(root), port, token, browser=foreground)
        write_atomic(config, json.dumps(chosen, indent=2).encode("utf-8"))
        variables = {**kernel_variables(self._tenant), "JUPYTER_RUNTIME_DIR": str(folder)}
        argv = [sys.executable, "-m", "jupyterlab", f"--config={config}"]
        log = None if foreground else folder / LOG
        before = set(folder.glob(INFO))
        process = popen(argv, cwd=root, env=_environment(variables), log=log)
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
            shutdown(server)
        except urllib.error.HTTPError:
            return True  # it answered: it is shutting down
        except OSError:
            return False
        return True

    def _made(self) -> Path:
        """The runtime folder, made private when missing, and refused when a link on its
        way leads elsewhere: a server would write its token there."""
        for folder in (Path(self._tenant.temp), self._folder):
            if not os.path.isdir(folder):
                with contextlib.suppress(FileExistsError):  # made meanwhile; a file: below
                    make_private_folder(folder)
        where = locate(toft_home(), self._tenant.name, self._folder)
        if (where.area, where.rest.casefold()) != (TEMP, RUNTIME) or not self._folder.is_dir():
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "PATH_OUTSIDE_SCOPE",
                "the tenant's temp/notebook folder leads elsewhere through a link, or is a file",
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
                if server is not None and alive(server):
                    return server
            code = process.poll()
            if code is not None:
                raise HandlerError(
                    ErrorCategory.EXTERNAL,
                    "NOTEBOOK_FAILED",
                    f"JupyterLab stopped while starting (exit code {code})",
                    _log_hint(log),
                )
            if time.monotonic() >= deadline:
                where = log or "its output above"
                raise HandlerError(
                    ErrorCategory.EXTERNAL,
                    "NOTEBOOK_SLOW",
                    f"JupyterLab did not answer within {START_TIMEOUT:g}s",
                    f"It may still be starting: see {where}, then list the running servers: "
                    f"toft --tenant {self._tenant.name} notebook list",
                )
            time.sleep(POLL)


def _read(file: Path) -> Server | None:
    try:
        info = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # still being written, or no server's
    return Server.read(info) if isinstance(info, dict) else None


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
