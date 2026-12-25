"""The kernel manager a tenant's JupyterLab starts and ends its kernels with: JupyterLab's own,
but for a kernel whose cell waits for a job.

A job outlives the kernel that started it (the design, "Sessions"): the notebook's next
`toft.init()` takes it over, with its result. JupyterLab ends a kernel in three steps, on a
restart, a shutdown and its own end alike: it interrupts it, asks it to end, and ends it. The
interrupt is Ctrl-C to the cell, which cancels the job it waits for; and on Windows a kernel
that is asked to end first ends every process it started, the job's worker too. So such a
kernel is ended at once, as a killed one is. "Interrupt Kernel" is as it was: it cancels."""

from __future__ import annotations

import psutil
from jupyter_server.services.kernels.kernelmanager import ServerKernelManager

from toft.dispatch.channel import ENDS_WITH_MAIN, WORKER_MODULE


def job_runs(pid: int) -> bool:
    """Whether the kernel with this pid has a job running: a worker, its own or one of what it
    started (on Windows a virtual environment's Python starts the real one). A worker that ends
    with its main, as an open cursor's does, has nothing that could go on: that kernel is ended
    as any other, so what its cell opened is closed."""
    try:
        started = psutil.Process(pid).children(recursive=True)
    except psutil.Error:
        return False  # the kernel is gone, and nobody waits for a job in it
    for process in started:
        try:
            words = process.cmdline()
            if WORKER_MODULE in words and ENDS_WITH_MAIN not in words:
                return True
        except psutil.Error:
            continue  # it ended meanwhile, or is not ours to read
    return False


class JobsGoOnKernelManager(ServerKernelManager):
    """JupyterLab's kernel manager, under which a running job goes on when its kernel ends."""

    async def _async_interrupt_kernel(self) -> None:
        """The first step of every end of a kernel, and nothing else asks for it here:
        "Interrupt Kernel" calls `interrupt_kernel`."""
        pid = getattr(self.provisioner, "pid", None)
        if self.shutting_down and self.has_kernel and pid and job_runs(pid):
            await self._async_kill_kernel()
        else:
            await super()._async_interrupt_kernel()
