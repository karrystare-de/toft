"""A link swapped in while temp scopes are discarded and swept: the review's race.py, as a
test. A second process swaps a folder of the current temp scope (`sub`, or the temp scope's
own folder) for a link to a folder outside TOFT_HOME and back, as fast as it can, while this
one makes temp scopes and discards or sweeps them. Nothing outside may change, and a sweep
once the swapping stops leaves nothing behind."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pytest

from .test_temp import by, dispatcher, make, scopes_folder, sweep

SECONDS = 2.5
FILES = 10
SWAPPER = """
import os, sys, time
from pathlib import Path
current, outside, level, seconds = Path(sys.argv[1]), sys.argv[2], sys.argv[3], float(sys.argv[4])
if sys.platform == "win32":
    import _winapi
    def link(at):
        _winapi.CreateJunction(outside, str(at))
    unlink = os.rmdir  # removes the junction, never what it leads to
else:
    def link(at):
        os.symlink(outside, at, target_is_directory=True)
    unlink = os.unlink
end, swaps = time.monotonic() + seconds, 0
while time.monotonic() < end:
    try:
        scope = Path(current.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        continue
    if not scope.name:
        continue
    target = scope / "sub" if level == "sub" else scope
    parked = target.with_name(target.name + ".parked")
    try:
        os.rename(target, parked)
    except OSError:
        continue  # gone already, or held: the next one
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
print(swaps)
"""


def fill(folder: Path) -> None:
    (folder / "deep").mkdir(parents=True, exist_ok=True)
    for i in range(FILES):
        (folder / f"f{i}.txt").write_text("x", encoding="utf-8")
        (folder / "deep" / f"f{i}.txt").write_text("x", encoding="utf-8")


def listed(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


@pytest.mark.parametrize("level", ["sub", "scope"])
def test_a_link_swapped_in_while_temp_scopes_go_never_reaches_outside(home, tmp_path, level):
    outside, current = tmp_path / "outside", tmp_path / "current"
    fill(outside)
    before = listed(outside)
    current.write_text("", encoding="utf-8")
    args = [str(current), str(outside), level, str(SECONDS)]
    swapper = subprocess.Popen(
        [sys.executable, "-I", "-c", SWAPPER, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    outcomes = Counter[str]()
    try:
        while swapper.poll() is None:
            with dispatcher(home) as d:
                made = make(d)
                fill(Path(made["path"]) / "sub")
                fill(Path(made["path"]))
                current.write_text(made["path"], encoding="utf-8")
                time.sleep(0.002)  # a moment for the swapper to find it
                if sum(outcomes.values()) % 2:
                    gone = by(d, "runtimes", "storage.temp_discard", scope=made["scope"])
                    outcomes[f"discard {gone.report.get('problem', 'ok')}"] += 1
                else:
                    outcomes[f"sweep {sweep(d, closing=True).status.value}"] += 1
            assert listed(outside) == before, outcomes
    finally:
        out, err = swapper.communicate(timeout=60)
    assert swapper.returncode == 0, err
    assert int(out) > 0, "the swapper never swapped"
    with dispatcher(home) as d:  # nothing swaps now: what was kept goes
        sweep(d, closing=True)
    assert listed(outside) == before
    assert os.listdir(scopes_folder(home)) == [], outcomes
