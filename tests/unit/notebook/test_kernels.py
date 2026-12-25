"""The kernel manager a tenant's JupyterLab ends its kernels with (`JobsGoOnKernelManager`),
driven through jupyter_client's own code with a stand-in for the kernel's process: a kernel whose
cell waits for a job is ended without the interrupt JupyterLab sends first, which would cancel
the job; every other kernel is ended as JupyterLab does. A real JupyterLab, a real kernel and a
real job: tests/e2e/test_notebook_jobs.py."""

from __future__ import annotations

import asyncio
import signal
import subprocess
import sys

import pytest

pytest.importorskip("jupyter_server", reason="the notebook extra is not installed")

import contextlib

from toft.dispatch.channel import worker_argv
from toft.notebook.types.jupyterlab import kernels
from toft.notebook.types.jupyterlab.kernels import JobsGoOnKernelManager


class Kernel:
    """A kernel's process as jupyter_client's provisioner shows it: what it was told, in order."""

    def __init__(self) -> None:
        self.told: list[str] = []
        self.has_process = True
        self.pid = 4242

    async def send_signal(self, signum: int) -> None:
        self.told.append(signal.Signals(signum).name)

    async def shutdown_requested(self, restart: bool = False) -> None:
        self.told.append("asked to end")
        self.has_process = False

    def get_shutdown_wait_time(self, recommended: float) -> float:
        return recommended

    async def kill(self, restart: bool = False) -> None:
        self.told.append("ended")
        self.has_process = False

    async def poll(self) -> int | None:
        return None if self.has_process else 0

    async def wait(self) -> int:
        self.has_process = False
        return 0

    async def cleanup(self, restart: bool = False) -> None:
        pass


async def ended(kernel: Kernel, how: str, **words: bool) -> list[str]:
    manager = JobsGoOnKernelManager()
    manager.provisioner = kernel
    await getattr(manager, how)(**words)
    return kernel.told


# a restart goes through the one, JupyterLab's own end and "Shut Down Kernel" through the other
@pytest.mark.parametrize("how", ["_async_shutdown_kernel", "shutdown_kernel"])
@pytest.mark.parametrize("words", [{"restart": True}, {"restart": False}, {"now": True}])
def test_a_kernel_whose_job_runs_is_ended_without_the_interrupt_that_would_cancel_it(
    monkeypatch, how, words
):
    monkeypatch.setattr(kernels, "job_runs", lambda pid: pid == 4242)
    told = asyncio.run(ended(Kernel(), how, **words))
    assert told[0] == "ended" and "SIGINT" not in told


@pytest.mark.parametrize("how", ["_async_shutdown_kernel", "shutdown_kernel"])
def test_any_other_kernel_is_ended_as_jupyterlab_does(monkeypatch, how):
    monkeypatch.setattr(kernels, "job_runs", lambda pid: False)
    assert asyncio.run(ended(Kernel(), how, restart=True)) == ["SIGINT", "asked to end"]


def test_the_interrupt_button_still_reaches_a_cell_that_waits_for_a_job(monkeypatch):
    monkeypatch.setattr(kernels, "job_runs", lambda pid: True)
    for how in ("interrupt_kernel", "_async_interrupt_kernel"):
        assert asyncio.run(ended(Kernel(), how)) == ["SIGINT"]


def child(*words: str) -> subprocess.Popen[bytes]:
    """A Python that starts one more, which sleeps with `words` on its command line."""
    sleeps = "import time; time.sleep(60)"
    inner = [sys.executable, "-c", sleeps, *words]
    code = f"import subprocess; p = subprocess.Popen({inner!r}); print('up', flush=True); p.wait()"
    return subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)


@pytest.mark.parametrize(
    ("words", "runs"),
    [
        (worker_argv(None), True),
        (worker_argv(None, ends_with_main=True), False),
        (["other"], False),
    ],
    ids=["a job", "a cursor", "no worker"],
)
def test_a_job_runs_when_the_kernel_started_a_worker_however_deep(words, runs):
    psutil = pytest.importorskip("psutil")
    kernel = child(*words)
    try:
        assert kernel.stdout is not None and kernel.stdout.readline().strip() == b"up"
        assert kernels.job_runs(kernel.pid) is runs
    finally:
        tree = psutil.Process(kernel.pid).children(recursive=True)
        kernel.kill()
        for process in tree:
            with contextlib.suppress(psutil.NoSuchProcess):
                process.kill()
        kernel.communicate()
    assert kernels.job_runs(kernel.pid) is False  # it is gone: nothing runs, nothing fails


def test_a_process_that_ends_while_it_is_looked_at_hides_no_job(monkeypatch):
    class Process:
        def __init__(self, *words: str) -> None:
            self.words = words

        def children(self, recursive: bool) -> list[Process]:
            return [Process(), Process(*worker_argv(None))]

        def cmdline(self) -> list[str]:
            if not self.words:
                raise kernels.psutil.NoSuchProcess(1)
            return [*self.words]

    monkeypatch.setattr(kernels.psutil, "Process", lambda pid: Process("kernel"))
    assert kernels.job_runs(4242) is True
