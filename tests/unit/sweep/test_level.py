"""The sweep's own level: what a call changed is put back, and what was replaced to make it is
itself again, as the tests of other folders run after it in the same process."""

from __future__ import annotations

import os
from datetime import datetime, timedelta

import toft_docs.editing
import toft_httpapi.engines
import toft_mail.engines
import toft_transfer.engines
from toft.core import ages, jupyter
from toft.dispatch import sealing
from toft.storage import projects
from toft.testing import clock_at

from .level import empty_level, stand_ins

REPLACED = [
    (jupyter, ("find_code", "launch")),
    (projects, ("find_uv", "spawn")),
    (sealing, ("LOG2_N",)),
    (toft_docs.editing, ("find_editor", "run_editor")),
    (toft_httpapi.engines, ("open_transport",)),
    (toft_mail.engines, ("open_transport",)),
    (toft_transfer.engines, ("open_ssh",)),
]


def there() -> list[object]:
    named = [getattr(module, name) for module, names in REPLACED for name in names]
    return [*named, os.environ.get("TOFT_HOME"), os.environ.get("TOFT_BACKUP_DIR")]


def test_a_level_that_is_made_leaves_nothing_replaced(level, nothing, tmp_path):
    named = there()
    assert not [one for one in named if getattr(one, "__module__", "").endswith("sweep.level")]
    empty_level(tmp_path / "another")
    assert there() == named


def test_what_a_call_changed_is_put_back(place):
    at = place("docs.new")
    before = at.level.changed()
    at.run().raise_for_error()
    (at.folder / "toft_home" / "a" / "b").mkdir(parents=True)
    kept = at.folder / "orders_note.txt"
    kept.write_text("new", "utf-8")
    assert kept in at.level.changed() and before == []
    at.closed()
    assert at.level.changed() == [] and not (at.folder / "toft_home" / "a").exists()


def test_a_level_made_just_before_midnight_keeps_its_day(monkeypatch, tmp_path):
    """Its daily log is of the day it was made, and the calls say "today" for minutes after it."""
    late = datetime(2031, 5, 6, 23, 59, 50)
    with clock_at(late) as clock:
        level = empty_level(tmp_path / "level")
        clock.move(minutes=10)
        before = ages.now()
        with stand_ins(monkeypatch, level.folder, level.behind):
            assert ages.now().astimezone().date() == late.date()
            clock.move(minutes=1)
            assert before - level.behind + timedelta(minutes=1) == ages.now()
        assert ages.now() == clock.at.astimezone()
    with clock_at(datetime(2031, 5, 6, 12)):
        assert not empty_level(tmp_path / "noon").behind
