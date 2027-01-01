"""`toft.testing.start_kernel`: jupyter_client picks a kernel's five ports before the kernel has
them, so on a computer where much runs one may be taken by then. No fault of toft's, so no test of
it fails there; a kernel that ends or hangs for another reason still fails."""

from __future__ import annotations

import random
import socket
import threading
import time
from collections.abc import Callable, Iterator
from subprocess import Popen
from typing import IO, Any

import pytest
from jupyter_client.blocking import BlockingKernelClient
from jupyter_client.connect import LocalPortCache
from jupyter_client.manager import KernelManager

from toft import testing
from toft.testing import KERNEL_S, _PortTaken, start_kernel


@pytest.fixture(autouse=True)
def own_folders(tmp_path, monkeypatch) -> None:
    for name in ("IPYTHONDIR", "JUPYTER_CONFIG_DIR", "JUPYTER_DATA_DIR", "JUPYTER_RUNTIME_DIR"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))


@pytest.fixture
def taken() -> Iterator[int]:
    """A port that another program has."""
    with socket.create_server(("127.0.0.1", 0)) as other:
        yield other.getsockname()[1]


def nobody_s() -> Iterator[int]:
    """Free ports that no other program gets by chance: a system hands out those from 32768 on."""
    for port in random.sample(range(20_000, 30_000), 500):
        try:
            with socket.socket() as one:
                one.bind(("127.0.0.1", port))
        except OSError:
            continue
        yield port


@pytest.fixture
def picked(taken, monkeypatch) -> Callable[..., list[int]]:
    """`picked(which, starts)`: the ports that are picked from now on, five for each start of a
    kernel. Of the first `starts` the one at `which` is taken, as if meanwhile."""
    free, ports = nobody_s(), list[int]()

    def plant(which: int, starts: int) -> list[int]:
        def pick(self: LocalPortCache, ip: str) -> int:
            start, at = divmod(len(ports), 5)
            ports.append(taken if at == which and start < starts else next(free))
            return ports[-1]

        monkeypatch.setattr(LocalPortCache, "find_available_port", pick)
        return ports

    return plant


@pytest.mark.parametrize(
    ("which", "starts"),
    [(0, 1), (1, 1), (3, 1), (0, 2)],
    ids=["it ends", "it hangs", "it half works", "twice"],
)
def test_a_kernel_whose_port_was_taken_is_started_again(picked, which, starts, tmp_path):
    ports = picked(which, starts)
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
    assert "2\n" in said and len(ports) == 5 * (starts + 1)


def test_one_without_a_heartbeat_is_none_though_it_says_so_only_after_its_first_answer(
    picked, tmp_path, monkeypatch
):
    """Its heartbeat is a thread of its own, so on a slow computer the kernel has answered before
    what the thread said has come here."""
    ports, hear, is_silent = picked(3, 1), testing._hear, testing._is_silent
    answered = threading.Event()

    def heard_late(stream: IO[bytes], said: list[str]) -> None:
        answered.wait(KERNEL_S)
        time.sleep(0.5)
        hear(stream, said)

    def asked(client: BlockingKernelClient) -> bool:
        if silent := is_silent(client):
            return silent
        answered.set()
        return False

    monkeypatch.setattr(testing, "_hear", heard_late)
    monkeypatch.setattr(testing, "_is_silent", asked)
    manager, client = start_kernel(cwd=str(tmp_path))
    client.stop_channels()
    manager.shutdown_kernel(now=True)
    assert answered.is_set() and len(ports) == 10


def test_a_kernel_that_loses_a_port_three_times_is_given_up(picked, tmp_path, monkeypatch):
    """Each of them hangs, so it is there until it is ended."""
    ports, starts = picked(1, 3), KernelManager.start_kernel
    kernels: list[Popen[bytes]] = []

    def start(self: KernelManager, **how: Any) -> None:
        starts(self, **how)
        kernels.append(self.provisioner.process)

    monkeypatch.setattr(KernelManager, "start_kernel", start)
    with pytest.raises(_PortTaken, match="Address"):
        start_kernel(cwd=str(tmp_path))
    assert len(ports) == 15 and len(kernels) == 3
    assert all(kernel.poll() is not None for kernel in kernels)


def test_a_kernel_that_ends_for_another_reason_is_not_started_again(tmp_path):
    (tmp_path / "ipykernel_launcher.py").write_text(
        "open('started.txt', 'a').write('once ')\nraise SystemExit('no kernel today')",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="no kernel today"):
        start_kernel(cwd=str(tmp_path))
    assert (tmp_path / "started.txt").read_text(encoding="utf-8") == "once "
