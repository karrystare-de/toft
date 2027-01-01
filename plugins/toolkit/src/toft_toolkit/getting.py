"""How what a zip is built from comes into the cache: one call at a time, in programs that end with
it, and with what there is so far told as it comes.

Each download is a program of its own, uv's release too (`toft_kit.fetch`): so Ctrl-C and Cancel end
it at once, with all that it started, also while the network hangs (`outside_programs`). What
is on its way lies in `part/` of the cache: how much lies there is how far it is, and what a killed
process left there is deleted by the next call that holds the cache."""

from __future__ import annotations

import contextlib
import errno
import functools
import json
import os
import re
import shutil
import sys
import threading
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any, Literal, cast

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import start_thread
from toft.core.locks import LockFolder, unlock, wait_for
from toft.core.sizes import Progress, human_size
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext, outside_programs
from toft_toolkit.kits import MODULE
from toft_toolkit.weights import NAMES

if TYPE_CHECKING:
    from toft_kit.downloads import CachedDownloads, Part

    from toft.core.scoped_paths import ScopedPath

PART = "part"  # in the cache: what is on its way
MAKING = "making.json"  # in the cache: what the call that holds it says of its zip
MAKING_VERSION = 1
SYSTEMS = {"windows": "Windows", "linux": "Linux"}
WAIT_S = 3600.0  # for another call's downloads
LOOK_S = 0.2
TICK_S = 0.5
UNPACKED = {"python": 3}  # what comes is unpacked at once, and is that much larger on the disk
# a full disk, as uv and pip say it: Rust's number of it on each system, and Python's
_FULL = re.compile(r"os error (?:28|112)\b|Errno 28\b")


def say(message: str) -> None:
    """One line on stderr of what is being done, which can take minutes: `toolkit: getting
    wheels for linux`."""
    print(f"toolkit: {message}", file=sys.stderr, flush=True)


def locks(context: HandlerContext) -> LockFolder:
    """The locks of the cache (its gate) and of the kept zips, in the level of the call."""
    return LockFolder.of(cast(TenantContext, context.tenant), MODULE, "zips")


@contextmanager
def cache_held(
    context: HandlerContext, cache: ScopedPath, look: Callable[[], None] = lambda: None
) -> Iterator[None]:
    """`cache` is this call's alone in the block: another one, of any process, waits. `look` is
    called while this one does, and may raise. What is half done in it goes before and after."""

    def take() -> Any:
        look()
        return locks(context).take_gate()

    waiting = functools.partial(say, "another call builds a zip: this one waits for it")
    gate = wait_for(take, wait_s=WAIT_S, every_s=LOOK_S, waiting=waiting)
    if gate is None:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "CACHE_BUSY",
            "another call still builds a zip from the cache",
            "Try again when it is done, or cancel it: toft runs list --status running has it.",
        )
    try:
        tidy(cache)
        try:
            yield
        finally:
            tidy(cache)
    finally:
        unlock(gate)


@dataclass
class Coming:
    """A part of the zip that is being made. `got`: the bytes of `bytes` (None: nobody knows
    before) that are here."""

    part: str
    system: str
    bytes: int | None
    state: Literal["there", "waits", "coming", "whole"] = "waits"
    got: int = 0


class Getting:
    """What one zip is built from, as it comes; for a call that holds the cache."""

    def __init__(
        self,
        context: HandlerContext,
        cache: ScopedPath,
        about: Mapping[str, Any],
        needs: Sequence[Part],
    ) -> None:
        self._context, self._about, self._step = context, about, "downloading"
        self._cache = cache
        self._parts = {
            (p.name, str(p.target)): Coming(
                p.name, p.target, p.bytes, "there" if p.there else "waits"
            )
            for p in needs
        }
        (cache / PART).mkdir(parents=True, exist_ok=True)
        self._part = (cache / PART).os_path_to_write()
        self._tell()

    @functools.cached_property
    def downloads(self) -> CachedDownloads:
        from toft_kit import downloads

        return downloads.CachedDownloads(
            self._cache.os_path_to_write(),
            fetch=functools.partial(downloads.fetch_apart, run=self._ran),
            run=functools.partial(downloads.run_checked, run=self._ran),
            notice=say,
            part=self._part,
            getting=self._coming,
        )

    def packing(self) -> None:
        if self._step != "packing":
            self._step = "packing"
            self._tell()

    def _ran(self, cmd: list[str]) -> tuple[int, str]:
        """Run `cmd` to its end: its exit code, and the last it said."""
        last: deque[str] = deque(maxlen=20)
        code = outside_programs.current().run(
            cmd,
            cwd=self._part,
            # pip makes a folder of its own for what it downloads
            env={**os.environ, **dict.fromkeys(("TMP", "TEMP", "TMPDIR"), str(self._part))},
            read=lambda out: last.extend(line.decode("utf-8", "replace") for line in out),
            waits_for=functools.partial(self._context.waits_for, keeps=None),
        )
        said = "".join(last)
        if code and _FULL.search(said):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(self._part))
        return code, said

    @contextmanager
    def _coming(self, name: str, system: str) -> Iterator[None]:
        """In the block this part is downloaded."""
        part = self._parts.setdefault((name, system), Coming(name, system, None))
        what = f"{NAMES.get(name, name)} for {SYSTEMS[system]}"
        say(f"downloading {what}" + (f" ({human_size(part.bytes)})" if part.bytes else ""))
        shown = Progress(part.bytes or 0, verbs=(f"downloading {what}:", f"downloaded {what}:"))
        part.state, over, here = "coming", threading.Event(), self.downloads.on_its_way

        def look() -> None:
            while True:
                got = here() // UNPACKED.get(name, 1)
                part.got = max(part.got, min(got, part.bytes or got))
                if part.bytes:
                    shown.add(part.got - shown.done)
                self._tell()
                if over.wait(TICK_S):
                    return

        looks = threading.Thread(target=look, name="toft-kit-progress", daemon=True)
        start_thread(looks)
        try:
            yield
        finally:
            over.set()
            looks.join()
        part.state, part.got = "whole", part.bytes or part.got
        if part.bytes:
            shown.add(part.bytes - shown.done)
            shown.finish()
        self._tell()

    def _tell(self) -> None:
        said = {"schema_version": MAKING_VERSION, **self._about, "step": self._step}
        said["parts"] = [asdict(part) for part in list(self._parts.values())]
        # somebody reads it just now, or the disk is full: the next one is told
        with contextlib.suppress(OSError, HandlerError):
            (self._cache / MAKING).write_bytes(json.dumps(said).encode("utf-8"))


def tidy(cache: ScopedPath) -> None:
    """Delete what is on its way, and the word of it, which a killed process leaves; for who holds
    the cache. What can't go just now is in nobody's way: it counts only while the cache is held."""
    shutil.rmtree((cache / PART).os_path_to_write(), ignore_errors=True)
    with contextlib.suppress(OSError, HandlerError):
        (cache / MAKING).unlink(missing_ok=True)


def being_made(context: HandlerContext, cache: ScopedPath) -> dict[str, Any] | None:
    """What the call that now makes a zip from the cache says of it; None when there is none."""
    if not locks(context).gate_held():  # a killed one may have left its word
        return None
    try:
        said = json.loads((cache / MAKING).read_bytes())
    except (OSError, ValueError, HandlerError):  # not said yet, or being replaced just now
        return None
    if not isinstance(said, dict) or said.pop("schema_version", None) != MAKING_VERSION:
        return None
    return said
