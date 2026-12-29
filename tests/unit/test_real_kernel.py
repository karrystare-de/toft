"""`toft.testing.start_kernel`: jupyter_client picks a kernel's five ports before the kernel has
them, so on a computer where much runs one may be taken by then. No fault of toft's, so no test of
it fails there; a kernel that ends or hangs for another reason still fails."""

from __future__ import annotations

import socket
import time
from collections.abc import Iterator

import pytest
from jupyter_client.connect import LocalPortCache

from toft.testing import KERNEL_S, start_kernel


@pytest.fixture(autouse=True)
def own_folders(tmp_path, monkeypatch) -> None:
    for name in ("IPYTHONDIR", "JUPYTER_CONFIG_DIR", "JUPYTER_DATA_DIR", "JUPYTER_RUNTIME_DIR"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))


@pytest.fixture
def taken() -> Iterator[int]:
    """A port that another program has."""
    with socket.create_server(("127.0.0.1", 0)) as other:
        yield other.getsockname()[1]


@pytest.mark.parametrize("which", [0, 1, 3], ids=["it ends", "it hangs", "it half works"])
def test_a_kernel_whose_port_was_taken_is_started_once_more(taken, which, tmp_path, monkeypatch):
    picks, picked = LocalPortCache.find_available_port, []

    def picks_a_taken_one(self: LocalPortCache, ip: str) -> int:
        picked.append(taken if len(picked) == which else picks(self, ip))
        return picked[-1]

    monkeypatch.setattr(LocalPortCache, "find_available_port", picks_a_taken_one)
    said: list[str] = []
    began = time.monotonic()
    manager, client = start_kernel(cwd=str(tmp_path))
    assert time.monotonic() - began < KERNEL_S  # what it said is enough
    try:
        client.execute_interactive(
            "print(1 + 1)", timeout=60, output_hook=lambda m: said.append(m["content"].get("text"))
        )
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=True)
    assert "2\n" in said and len(picked) == 10


def test_a_kernel_that_ends_for_another_reason_is_not_started_again(tmp_path):
    (tmp_path / "ipykernel_launcher.py").write_text(
        "open('started.txt', 'a').write('once ')\nraise SystemExit('no kernel today')",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="no kernel today"):
        start_kernel(cwd=str(tmp_path))
    assert (tmp_path / "started.txt").read_text(encoding="utf-8") == "once "
