"""Which look the console's pages have (`Look`): light, dark, or as the computer has it. It is one
for every level, so Personal keeps it, beside whether the menu is folded (the screen `everywhere`),
and a page changes it as it changes that (`toft.console.screens.asleft`).

The console writes it into the page as it is served (`Pages.page_in`): a browser paints a page's
ground before it has its styles, and a script that asked for the look then would come too late, and
the page show white first. So it is read again for each page that is opened, which takes some 5 ms,
and with what a page asks now and again (`/api/start`), so that one of another console follows too.

A page never waits long for it, nor turns because it can't be read, as while another program has the
catalog: it gets the look that was read last, and one that is open keeps its own (None).

Personal is read as it stands: only who opens it brings its catalog up to date after an update of
toft, which goes one way. A console that was started since has the computer's look until then."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence

from toft.console.levels import Calls, Levels
from toft.console.pages import LOOKS
from toft.console.screens.asleft import EVERYWHERE, WAIT_MS
from toft.core.catalog import brief_waits
from toft.core.personal import PERSONAL
from toft.dispatch import ModuleSpec
from toft.session import as_it_stands

FIRST_S = 1.5  # what a page waits for the first one: a console that has just started is slow
LATER_S = 0.3


class Look:
    """The look that is kept, as `read` says it."""

    def __init__(self, read: Callable[[], Awaitable[str]]) -> None:
        self._read = read
        self._last: str | None = None  # as it was read last; None before the first time
        self._asked: set[asyncio.Task[str | None]] = set()  # one that is late still says it

    @property
    def last(self) -> str:
        return self._last or ""

    async def now(self) -> str | None:
        """The look that is kept; None when that can't be told in time."""
        asked = asyncio.create_task(self._ask())
        self._asked.add(asked)
        asked.add_done_callback(self._asked.discard)
        await asyncio.wait({asked}, timeout=FIRST_S if self._last is None else LATER_S)
        return asked.result() if asked.done() else None

    async def _ask(self) -> str | None:
        try:
            said = await self._read()
        except Exception:  # a boundary: whatever it is, the page opens, and shows its own errors
            return None
        self._last = said if said in LOOKS else ""  # a later toft may know another
        return self._last


def kept_in(levels: Levels, specs: Sequence[ModuleSpec]) -> Callable[[], Awaitable[str]]:
    """Reads it beside what the level's session does, by the console's modules, `specs`."""

    def kept(there: Calls) -> str:
        with brief_waits(WAIT_MS):
            said = there.read("artifacts.screen", screen=EVERYWHERE).raise_for_error()
        return str(said.report["kept"].get("look", ""))

    async def read() -> str:
        nobody_leaves: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        return await levels.across(
            kept, nobody_leaves, PERSONAL, lambda: as_it_stands(PERSONAL, specs)
        )

    return read
