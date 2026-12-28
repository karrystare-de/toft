"""The sweep's own level: what a call changed is put back, and what was replaced to make it is
itself again, as the tests of other folders run after it in the same process."""

from __future__ import annotations

import os

import toft_docs.editing
import toft_httpapi.engines
import toft_mail.engines
import toft_transfer.engines
from toft.core import jupyter
from toft.storage import projects
from toft.vault import portable

from .level import empty_level

REPLACED = [
    (jupyter, ("find_code", "launch")),
    (projects, ("find_uv", "spawn")),
    (portable, ("LOG2_N",)),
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
