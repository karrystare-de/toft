"""What the tests of a tool's zip share: a kit `demo`, a server on this computer in the place of
uv's releases, and a uv that makes up a Python and packages."""

from __future__ import annotations

import gzip
import hashlib
import io
import tarfile
import zipfile
from collections.abc import Callable
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from typing import Any

from toft.session import Session
from toft.testing import FakeRun

from .toolkit_helpers import folder, make_kit

UV = b"MZ uv as it was released" * 20_000
WHEEL = b"a wheel" * 500
MONDAY = datetime(2027, 1, 4, 9, 30).astimezone()
LAST_S = 60.0  # what a test waits for at most
SYSTEMS = ("windows", "linux")
LOCK = """\
version = 1
[[package]]
name = "toft-toolkit"
version = "0.1.0"
[package.optional-dependencies]
demo = [{ name = "demo-dep", extra = ["more"] }]
[[package]]
name = "demo-dep"
version = "1.0"
dependencies = [{ name = "only-windows", marker = "sys_platform == 'win32'" }]
wheels = [
    { url = "https://files.example/demo_dep-1.0-cp311-cp311-win_amd64.whl", size = 1 },
    { url = "https://files.example/demo_dep-1.0-cp312-cp312-win_amd64.whl", size = 3000 },
    { url = "https://x.example/demo_dep-1.0-cp312-cp312-manylinux_2_17_x86_64.whl", size = 5000 },
    { url = "https://x.example/demo_dep-1.0-cp312-cp312-manylinux_2_17_aarch64.whl", size = 7 },
]
[package.optional-dependencies]
more = [{ name = "demo-more" }]
[[package]]
name = "demo-more"
version = "1.0"
wheels = [{ url = "https://files.example/demo_more-1.0-py3-none-any.whl", size = 200 }]
[[package]]
name = "only-windows"
version = "1.0"
wheels = [{ url = "https://files.example/only_windows-1.0-py3-none-any.whl", size = 40 }]
"""


def demo_kit(root: Path, name: str = "demo") -> Path:
    folder = make_kit(root, name, "print('demo')\n", dependencies=["demo-dep"], where="tools")
    (root / "toolkit" / "pyproject.toml").write_text(
        '[project]\nname = "toft-kit"\n', encoding="utf-8", newline="\n"
    )
    (folder / ".env").write_text("# A value\nDEMO_VALUE=<value>\n", encoding="utf-8", newline="\n")
    (root / "uv.lock").write_text(LOCK, encoding="utf-8", newline="\n")
    return folder


def uv_archive(system: str) -> bytes:
    buf = io.BytesIO()
    if system == "windows":
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(zipfile.ZipInfo("uv.exe"), UV)
        return buf.getvalue()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo("uv-x86_64-unknown-linux-gnu/uv")
        info.size = len(UV)
        tar.addfile(info, io.BytesIO(UV))
    return gzip.compress(buf.getvalue(), mtime=0)


class Releases:
    """uv's releases, on 127.0.0.1. `asked`: the systems whose uv was fetched. `meanwhile` is
    called when half of an archive was sent; once `holds` is set, the rest waits for `go`."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.archives = {system: uv_archive(system) for system in SYSTEMS}
        self.sums = {s: hashlib.sha256(data).hexdigest() for s, data in self.archives.items()}
        self.status, self.holds = 200, False
        self.half, self.go = Event(), Event()
        self.meanwhile: Callable[[], Any] = lambda: None

        class Answers(BaseHTTPRequestHandler):
            def do_GET(answers) -> None:  # noqa: N805
                self._answer(answers)

            def log_message(answers, *args: Any) -> None:  # noqa: N805
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Answers)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        Thread(target=self._server.serve_forever, daemon=True).start()

    def _answer(self, to: BaseHTTPRequestHandler) -> None:
        system = "windows" if "windows" in to.path else "linux"
        self.asked.append(system)
        data = self.archives[system]
        to.send_response(self.status)
        to.send_header("Content-Length", str(len(data)))
        to.end_headers()
        middle = len(data) // 2
        try:
            to.wfile.write(data[:middle])
            to.wfile.flush()
            self.meanwhile()
            self.half.set()
            if self.holds:
                self.go.wait(60)
            to.wfile.write(data[middle:])
        except OSError:  # who asked has gone
            to.close_connection = True

    def close(self) -> None:
        self.go.set()
        self._server.shutdown()
        self._server.server_close()


def uv_makes(run: FakeRun) -> int | list[str]:
    """What uv does when it is asked for a Python or a kit's packages. toft's own download is no
    uv's: it runs as it is."""
    given = run.argv
    if "toft_kit.fetch" in given:
        return given
    if "--install-dir" in given:
        folder = Path(given[given.index("--install-dir") + 1]) / "cpython-3.12.13-demo"
        folder.mkdir(parents=True)
        (folder / "python.exe").write_bytes(b"a python")
    elif "compile" in given:
        Path(given[given.index("-o") + 1]).write_text("demo-dep==1.0\n", encoding="utf-8")
    elif "download" in given:
        whl = Path(given[given.index("-d") + 1]) / "demo_dep-1.0-cp312-none-any.whl"
        whl.write_bytes(WHEEL)
    return 0


def kept(s: Session) -> list[str]:
    """The files that are kept, from the toolkit's own scope on."""
    root = folder(s, "toolkit") / "zips"
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def on_its_way(s: Session) -> list[Path]:
    """The files in the cache that are not whole yet."""
    return [p for p in (folder(s, "toolkit") / "cache" / "part").rglob("*") if p.is_file()]
