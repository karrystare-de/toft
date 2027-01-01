"""The toolkit's fixtures: a checkout of made-up kits (`kits`), a session that has them
(`start`, called once they are made), and `cli`, which runs `toft ...` against it."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from toft_kit import downloads

from toft import modules
from toft.dispatch import running
from toft.session import Session
from toft.testing import FakePrograms, TenantCli, inline_session, tenant_cli
from toft_toolkit.module import module_of

from .toolkit_helpers import ok
from .zip_helpers import SYSTEMS, Releases, demo_kit, uv_makes


@pytest.fixture
def kits(tmp_path) -> Path:
    """An empty checkout: `make_kit(kits, NAME, SCRIPT)` adds one."""
    root = tmp_path / "checkout"
    root.mkdir()
    return root


@pytest.fixture
def start(kits, monkeypatch) -> Iterator[Callable[[], Session]]:
    """Open the session, its toolkit the kits made so far, with the scopes `raw` and `work`."""
    opened: list[Session] = []

    def open_() -> Session:
        others = tuple(m for m in modules.MODULES if m.name != "toolkit")
        monkeypatch.setattr(modules, "MODULES", (*others, module_of(kits)), raising=False)
        session = inline_session()
        opened.append(session)
        for scope in ("raw", "work"):
            ok(session.dispatch("storage.create", scope=scope))
        return session

    yield open_
    for session in opened:
        session.close()


@pytest.fixture
def cli(monkeypatch, capsys) -> TenantCli:
    """`toft ...` in a new tenant, its jobs run inline: (exit code, stdout, stderr)."""
    return tenant_cli(capsys, monkeypatch)


# -- a kit as a zip (`zip_helpers`) ----------------------------------------------------------------


@pytest.fixture
def demo(kits) -> Path:
    return demo_kit(kits)


@pytest.fixture
def releases(monkeypatch) -> Iterator[Releases]:
    up = Releases()
    monkeypatch.setattr(downloads, "UV_RELEASES", up.url)
    monkeypatch.setattr(downloads, "find_program", lambda name: f"/usr/bin/{name}")
    for system in SYSTEMS:
        monkeypatch.setitem(downloads.UV_SHA256, system, up.sums[system])
        monkeypatch.setitem(downloads.UV_BYTES, system, len(up.archives[system]))
    yield up
    up.close()


@pytest.fixture
def uv(releases) -> Iterator[FakePrograms]:
    """This computer's uv, which makes up what it gets; toft's own download runs as it is."""
    fake = FakePrograms(running.current())
    fake.runs = uv_makes
    real = running.use(fake)
    yield fake
    running.use(real)
