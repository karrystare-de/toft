"""A link swapped in while a scoped path is used: the review's race.py, as a test.

A second process swaps a folder in the scope for a link to a folder outside it (a junction on
Windows, a symbolic link elsewhere) and back, as fast as it can, while this one writes and
reads through scoped paths in that folder. Before the fix, 15 seconds of it on Windows left
staged files outside the scope, orphaned staged files inside it, and once read the outside
file. Now a write is refused or lands inside, whole, and a read is refused or reads the
inside file.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import time
from collections import Counter

from toft.core.errors import HandlerError
from toft.core.scoped_paths import ScopedPath

SECONDS = 4.0
SWAPPER = """
import os, sys, time
sub, parked, outside, seconds = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
if sys.platform == "win32":
    import _winapi
    def link():
        _winapi.CreateJunction(outside, sub)
    unlink, is_link = os.rmdir, os.path.isjunction  # rmdir removes the junction, not its target
else:
    def link():
        os.symlink(outside, sub, target_is_directory=True)
    unlink, is_link = os.unlink, os.path.islink
def retry(call, *args):
    while True:  # the writer holds a folder for a moment
        try:
            return call(*args)
        except FileNotFoundError:
            return None
        except OSError:
            time.sleep(0.0005)
end, swaps, strays = time.monotonic() + seconds, 0, 0
while time.monotonic() < end:
    try:
        os.rename(sub, parked)
    except OSError:
        continue  # the writer holds the folder: try again
    try:
        link()
    except OSError:
        # a junction that failed half-made leaves a plain folder, maybe with what the writer
        # made in it: keep it in the scope, where a staged file left behind is seen
        if os.path.isdir(sub) and not is_link(sub):
            strays += 1
            retry(os.rename, sub, os.path.join(os.path.dirname(sub), f"stray{strays}"))
    else:
        retry(unlink, sub)
    retry(os.rename, parked, sub)
    swaps += 1
print(swaps)
"""


def test_a_link_swapped_in_during_writes_and_reads_redirects_none(tmp_path):
    scope, outside = tmp_path / "scope", tmp_path / "outside"
    (scope / "sub").mkdir(parents=True)
    outside.mkdir()
    (scope / "sub/r.txt").write_text("inside", encoding="utf-8")
    (outside / "r.txt").write_text("OUTSIDE", encoding="utf-8")
    root = ScopedPath(scope="s", folder=scope, writable=True)
    args = [str(scope / "sub"), str(scope / "parked"), str(outside), str(SECONDS)]
    swapper = subprocess.Popen(
        [sys.executable, "-I", "-c", SWAPPER, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    tries, reads = 0, Counter[str]()
    end = time.monotonic() + SECONDS
    while time.monotonic() < end:
        tries += 1
        with contextlib.suppress(HandlerError, OSError):
            (root / "sub" / f"w{tries}.txt").write_text("payload")
        with contextlib.suppress(HandlerError, OSError):
            reads[(root / "sub" / "r.txt").read_text()] += 1
    out, err = swapper.communicate(timeout=60)
    assert swapper.returncode == 0 and int(out) > 0, err  # the race ran
    assert os.listdir(outside) == ["r.txt"]  # nothing landed outside, staged or whole
    assert [p.name for p in scope.rglob("*.tmp")] == []  # no staged file left behind
    assert reads["OUTSIDE"] == 0 and reads["inside"] > 0
    written = [p for p in (scope / "sub").iterdir() if p.name.startswith("w")]
    assert all(p.read_text(encoding="utf-8") == "payload" for p in written)
