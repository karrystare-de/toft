"""ruff refuses a clock of a module's own: what reads the computer's stays on the real day in a test
that sets toft's (`toft.testing.clock_at`)."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
NEW = ("src/toft/storage/new.py", "plugins/work/src/toft_work/types/new.py")  # neither is there
WAYS = """\
import datetime
import datetime as dt
import time
import time as clock
from datetime import date
from datetime import date as day
from datetime import datetime as moment
from time import time as seconds
from time import time_ns

ways = [
    datetime.datetime.now(datetime.UTC),
    dt.datetime.now().astimezone(),
    moment.now,
    moment.utcnow(),
    moment.today(),
    datetime.date.today,
    date.today(),
    day.today(),
    time.time(),
    clock.time_ns(),
]
"""
ALLOWED = """\
import time
from datetime import UTC, datetime

from toft.core import ages
from toft.core.ages import stamp

written = datetime.fromtimestamp(0, UTC)
began, spent = time.monotonic(), time.perf_counter()
said = stamp(ages.now()), ages.now().astimezone().date()
"""
SETS = """\
from toft.core import ages
from toft.core.ages import use_clock as put

ages.use_clock(None)
"""


def refused(code: str, path: str) -> dict[int, str]:
    """The lines of `code`, as the module `path`, that the clock's rule refuses, each with why."""
    ran = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", "--select=TID251",
         "--output-format=json", f"--stdin-filename={ROOT / path}", "-"],
        input=code, capture_output=True, encoding="utf-8", cwd=ROOT,
    )  # fmt: skip
    assert ran.returncode in (0, 1), ran.stderr
    return {one["location"]["row"]: one["message"] for one in json.loads(ran.stdout)}


def lines_of(code: str, *parts: str) -> set[int]:
    return {n for n, line in enumerate(code.splitlines(), 1) if any(p in line for p in parts)}


@pytest.mark.parametrize("path", NEW)
def test_a_new_module_can_t_read_the_computer_s_clock(path):
    ways = range(WAYS.splitlines().index("ways = [") + 2, len(WAYS.splitlines()))
    found = refused(WAYS, path)
    assert set(found) == {*ways} | lines_of(WAYS, "from time import")
    assert all("toft.core.ages.now()" in why for why in found.values())


@pytest.mark.parametrize("path", NEW)
def test_a_new_module_can_t_set_the_clock(path):
    found = refused(SETS, path)
    assert set(found) == lines_of(SETS, "use_clock")
    assert all("toft.testing.clock_at" in why for why in found.values())


@pytest.mark.parametrize("path", NEW)
def test_what_measures_and_what_reads_a_time_is_not_refused(path):
    assert refused(ALLOWED, path) == {}


@pytest.mark.parametrize("path", ("tests/unit/work/test_new.py", "plugins/work/tests/test_new.py"))
def test_a_test_may_look_at_the_real_day(path):
    assert refused(WAYS + SETS, path) == {}


def test_two_places_of_toft_ask_the_computer_for_the_day():
    """Which ones may stands in `pyproject.toml`, by file. So here: where in them it is."""
    asks = {}
    for name in ("core/ages.py", "testing.py"):
        tree = ast.parse((ROOT / "src/toft" / name).read_text(encoding="utf-8"))
        asks[name] = [
            getattr(top, "name", "_CLOCK")
            for top in tree.body
            for one in ast.walk(top)
            if isinstance(one, ast.Attribute)
            and one.attr in ("now", "utcnow", "today", "time", "time_ns")
            and isinstance(one.value, ast.Name)
            and one.value.id in ("datetime", "date", "time")
        ]
    assert asks == {"core/ages.py": ["_CLOCK"], "testing.py": ["server_certificate"]}
