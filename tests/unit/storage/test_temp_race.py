"""A link swapped in while temp scopes are discarded and swept: the review's race.py, as a
test. A second process swaps a folder of a temp scope (`sub`, or the temp scope's own folder)
for a link to a folder outside TOFT_HOME and back, as fast as it can, while this one makes
temp scopes and discards or sweeps them. Nothing outside may change, and a sweep once the
swapping stops leaves nothing behind.

The test counts rounds, never seconds. Each round names its temp scope to the swapper (a line
on its stdin) and waits until the swapper says it has swapped it (a line on its stdout) before
discarding or sweeping it, so every discard and sweep races a swapper already at work on that
temp scope, however busy the machine. A swapper that ran for a fixed time, from whenever its
process got going, once started so late on a busy machine that it swapped nothing."""

from __future__ import annotations

import queue
import subprocess
import sys
import threading
from collections import Counter
from pathlib import Path

import pytest

from .test_temp import by, dispatcher, make, scopes_folder, sweep

ROUNDS = 10  # temp scopes made, swapped and removed per level: sweeps and discards in turn
FILES = 10
WAIT_S = 120  # only so a swapper that hangs fails the test instead of hanging the run
SWAPPER = """
import os, sys, threading
from pathlib import Path
outside, level = sys.argv[1], sys.argv[2]
if sys.platform == "win32":
    import _winapi
    def link(at):
        _winapi.CreateJunction(outside, str(at))
    unlink = os.rmdir  # removes the junction, never what it leads to
else:
    def link(at):
        os.symlink(outside, at, target_is_directory=True)
    unlink = os.unlink
current, fresh, stop = [None], threading.Event(), threading.Event()
def follow():  # each line names the temp scope to swap from now on; the end of input: stop
    for line in sys.stdin.buffer:
        current[0] = Path(line.decode("utf-8").rstrip("\\r\\n"))
        fresh.set()
    stop.set()
    fresh.set()
threading.Thread(target=follow, daemon=True).start()
fresh.wait()
swaps, told = 0, None
while not stop.is_set():
    fresh.clear()  # before reading it: a temp scope named after this sets it again
    scope = current[0]
    target = scope / "sub" if level == "sub" else scope
    parked = target.with_name(target.name + ".parked")
    try:
        os.rename(target, parked)
    except FileNotFoundError:
        fresh.wait()  # gone: nothing to swap until the next temp scope is named
        continue
    except OSError:
        continue  # held: again
    try:
        link(target)
        unlink(target)
    except OSError:
        pass  # deleted meanwhile, as a link
    try:
        os.rename(parked, target)
    except OSError:
        pass  # left parked: no row owns it, and the sweep removes it
    swaps += 1
    if scope != told:  # its first swap of this temp scope: the round goes on
        sys.stdout.write(scope.name + "\\n")
        sys.stdout.flush()
        told = scope
print(swaps)
"""


def fill(folder: Path) -> None:
    (folder / "deep").mkdir(parents=True, exist_ok=True)
    for i in range(FILES):
        (folder / f"f{i}.txt").write_text("x", encoding="utf-8")
        (folder / "deep" / f"f{i}.txt").write_text("x", encoding="utf-8")


def listed(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


class Swapper:
    """The second process. `swap` names the temp scope it swaps from then on and waits until
    it has swapped it; `stop` ends it and says how many swaps it made, and its errors."""

    def __init__(self, outside: Path, level: str) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-c", SWAPPER, str(outside), level],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.said: queue.Queue[str] = queue.Queue()
        self.ended = False  # its stdout closed
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self.said.put(line.decode("utf-8").strip())
        self.said.put("")

    def _next(self) -> str:
        """Its next line; "" once it has ended."""
        if self.ended:
            return ""
        try:
            line = self.said.get(timeout=WAIT_S)
        except queue.Empty:
            raise AssertionError(f"the swapper said nothing for {WAIT_S} s") from None
        self.ended = not line
        return line

    def swap(self, scope: Path) -> str:
        """Swap temp scope `scope` from now on; its name once it has been swapped."""
        assert self.proc.stdin is not None and self.proc.stderr is not None
        self.proc.stdin.write(f"{scope}\n".encode())
        self.proc.stdin.flush()
        said = self._next()
        if not said:  # it ended: say why
            self.proc.wait(timeout=WAIT_S)
            raise AssertionError(f"the swapper ended: {self.proc.stderr.read()!r}")
        return said

    def stop(self) -> tuple[int, str]:
        assert self.proc.stdin is not None and self.proc.stderr is not None
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=WAIT_S)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        said: list[str] = []
        while line := self._next():
            said.append(line)
        err = self.proc.stderr.read().decode("utf-8", "replace")
        swaps = int(said[-1]) if self.proc.returncode == 0 and said else -1
        return swaps, err


@pytest.mark.parametrize("level", ["sub", "scope"])
def test_a_link_swapped_in_while_temp_scopes_go_never_reaches_outside(home, tmp_path, level):
    outside = tmp_path / "outside"
    fill(outside)
    before = listed(outside)
    swapper = Swapper(outside, level)
    outcomes = Counter[str]()
    try:
        for turn in range(ROUNDS):
            with dispatcher(home) as d:
                made = make(d)
                fill(Path(made["path"]) / "sub")
                fill(Path(made["path"]))
                assert swapper.swap(Path(made["path"])) == made["scope"]  # it is at work
                if turn % 2:
                    gone = by(d, "runtimes", "storage.temp_discard", scope=made["scope"])
                    outcomes[f"discard {gone.report.get('problem', 'ok')}"] += 1
                else:
                    outcomes[f"sweep {sweep(d, closing=True).status.value}"] += 1
            assert listed(outside) == before, outcomes
    finally:
        swaps, err = swapper.stop()
    assert swaps >= ROUNDS, err  # each temp scope was swapped at least once
    with dispatcher(home) as d:  # nothing swaps now: what was kept goes
        sweep(d, closing=True)
    assert listed(outside) == before
    assert not scopes_folder(home).exists(), outcomes  # the last one out took it
