"""`storage.temp_held`: which other sessions have the tenant open, for a restore."""

from __future__ import annotations

import pytest

from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE

from .conftest import err, ok
from .test_temp import PROBE, by, held_by_another_process, lock_of, maker

BACKUP = maker("backup")
GONE = "01JGONE0000000000000000000"
ELSEWHERE = "01JTHERE000000000000000000"


@pytest.fixture
def sessions(home):
    """Two sessions of this process on acme."""
    opened = []
    for _ in range(2):
        d = Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore())
        for spec in (STORAGE, BACKUP, PROBE):
            d.register(spec)
        opened.append(d)
    yield opened
    for d in opened:
        d.close()


def test_the_open_sessions_are_told_and_a_dead_one_s_lock_is_not(home, sessions, tmp_path):
    me, other = sessions
    for d in sessions:
        ok(d.session_call("storage.temp_hold", session=d.session_id))
    lock_of(home, GONE).write_bytes(b"")  # its process died
    with held_by_another_process(lock_of(home, ELSEWHERE), tmp_path / "ready"):
        found = ok(by(me, "backup", "storage.temp_held"))["sessions"]
    assert sorted(found) == sorted([other.session_id, ELSEWHERE])  # never itself


def test_nobody_else_is_there(sessions):
    assert ok(by(sessions[0], "backup", "storage.temp_held")) == {"sessions": []}


def test_only_the_backup_module_asks(sessions):
    err(by(sessions[0], "probe", "storage.temp_held"), "NOT_FOR_CALLER")
