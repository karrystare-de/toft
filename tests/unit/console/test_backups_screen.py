"""Screen 33's backups, as its page asks for them (ticket 79): the list is no run; making,
restoring and pruning are the operations' own forms; and a restore, which must have the level to
itself, is made in the level's own session, so the console never stands in its own way."""

from __future__ import annotations

import functools
import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.console.server import Limits
from toft.core.ids import new_id
from toft.core.sizes import Progress
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import MemorySecrets
from toft.vault import portable
from toft.vault.configs import VaultConfig

from .conftest import START_S, Browser, over_own_sessions, result
from .test_commands import until
from .test_storage_screen import counted, got, make, write

ACME = "/api/levels/acme/"
PASSPHRASE = "pass-PHRASE-marker-31af"
SECRET = "S3CRET-CONSOLE-MARKER-90d2"


@pytest.fixture(autouse=True)
def _fast_exports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(portable, "LOG2_N", min(portable.LOG2_N_ACCEPTED))


@pytest.fixture
def secrets() -> MemorySecrets:
    return MemorySecrets()


@pytest.fixture
def real(acme_and_beta: None, secrets: MemorySecrets) -> Iterator[Browser]:
    """A console over toft's own sessions, whose secrets are in memory."""
    open_session = functools.partial(
        Session, configs={"vault": VaultConfig(secret_store=secrets)}, opened_by="console"
    )
    with over_own_sessions(open_session) as browser:
        yield browser


def begin(
    browser: Browser,
    operation: str,
    params: dict[str, Any],
    level: str = "acme",
    confirmed: Any = None,
) -> dict[str, Any]:
    body = {"params": params, "once": new_id(), "confirmed": confirmed}
    return browser.post(f"/api/levels/{level}/commands/{operation}/start", body).json()


def ended(browser: Browser, started: str, level: str = "acme") -> dict[str, Any]:
    """The answer of a started call, once it has ended."""
    return until(lambda: s if (s := got(browser, f"started/{started}", level))["ended"] else None)


def call(browser: Browser, operation: str, level: str = "acme", **params: Any) -> dict[str, Any]:
    """How a call made in its form ended, confirmed where it asks."""
    first = begin(browser, operation, params, level=level)
    if first["asks"]:
        first = begin(browser, operation, params, level=level, confirmed=first["asks"])
    assert first["started"], first
    return ended(browser, first["started"], level=level)


def back_up(browser: Browser, level: str = "acme") -> str:
    made = call(browser, "backup.create", level, passphrase=PASSPHRASE)
    assert made["status"] == "success", made
    return made["report"]["name"]


def raw(name: str = "raw", level: str = "acme") -> Path:
    return toft_home() / "tenants" / level / "files" / name


# -- the list --------------------------------------------------------------------------------------


def test_the_backups_are_listed_newest_first_and_looking_is_no_run(real):
    assert got(real, "storage/backups")["backups"] == []
    names = [back_up(real), back_up(real)]
    before = got(real, "runs")["runs"]
    said = got(real, "storage/backups")
    assert [b["name"] for b in said["backups"]] == names[::-1] and said["keep_last"] == 10
    assert said["dir"] and got(real, "storage/backups", "beta")["backups"] == []
    assert got(real, "runs")["runs"] == before


# -- a restore from the console --------------------------------------------------------------------


def test_a_level_is_made_backed_up_and_restored_though_its_pages_are_open(real, secrets):
    make(raw="folder")
    write("raw", "a.csv", b"before")
    counted(real)
    name = back_up(real)
    write("raw", "a.csv", b"after")
    dry = call(real, "backup.restore", name=name, dry_run=True)
    assert dry["status"] == "success" and dry["warnings"] == []  # it is in nobody's way
    assert (raw() / "a.csv").read_bytes() == b"after"
    done = call(real, "backup.restore", name=name, passphrase=PASSPHRASE)
    assert done["status"] == "success", done
    assert (raw() / "a.csv").read_bytes() == b"before"
    row = got(real, f"runs/{done['run_id']}")
    assert (row["operation"], row["status"]) == ("backup.restore", "success")
    assert counted(real)["raw"]["bytes"] == len(b"before")  # what was known was the other's
    assert [b["replaced"] for b in got(real, "storage/backups")["backups"]] == [True, False]


def test_a_wrong_passphrase_restores_nothing_and_none_is_kept_anywhere(real, secrets):
    made = call(real, "vault.add", name="erp", platform="postgres", secret=SECRET)
    assert made["status"] == "success", made
    make(raw="folder")
    write("raw", "a.csv", b"before")
    name = back_up(real)
    write("raw", "a.csv", b"after")
    wrong = call(real, "backup.restore", name=name, passphrase="not-the-one-7c1e")
    assert wrong["errors"][0]["code"] == "EXPORT_NOT_DECRYPTED"
    assert (raw() / "a.csv").read_bytes() == b"after"
    assert call(real, "backup.restore", name=name, passphrase=PASSPHRASE)["report"]["secrets"] == 1
    runs = got(real, "runs")["runs"]
    said = json.dumps([wrong, runs, *(got(real, f"runs/{r['run_id']}") for r in runs)])
    kept = [p.read_bytes() for p in toft_home().rglob("*") if p.is_file() and p.suffix != ".lock"]
    for marker in (PASSPHRASE, SECRET, "not-the-one-7c1e"):
        assert marker not in said and not any(marker.encode() in one for one in kept)


def test_personal_is_restored_though_a_tenants_page_has_read_it(real):
    make("personal", notes="folder")
    write("notes", "a.md", b"before", "personal")
    name = back_up(real, "personal")
    assert [s["name"] for s in got(real, "storage/scopes")["personal"]] == ["notes"]
    write("notes", "a.md", b"after", "personal")
    done = call(real, "backup.restore", "personal", name=name, passphrase=PASSPHRASE)
    assert done["status"] == "success", done
    assert (raw("notes", "personal") / "a.md").read_bytes() == b"before"
    assert [s["name"] for s in got(real, "storage/scopes")["personal"]] == ["notes"]


# -- a call that has its level to itself -----------------------------------------------------------


def test_while_a_level_is_restored_its_pages_hear_so_soon_and_other_levels_answer(start):
    began, go = threading.Event(), threading.Event()

    def restoring(session: Any, **params: Any) -> Any:
        Progress(300).add(100)
        began.set()
        assert go.wait(START_S)
        return result("backup.restore", {"name": params["name"]})

    up = start({"backup.restore": restoring}, limits=Limits(alone_s=0.1))
    params = {"name": "acme-1", "passphrase": PASSPHRASE}
    try:
        asks = begin(up.browser, "backup.restore", params)["asks"]
        started = begin(up.browser, "backup.restore", params, confirmed=asks)["started"]
        assert began.wait(START_S)
        since = time.monotonic()
        busy = up.browser.get(f"{ACME}runs")
        assert (busy.status, busy.error["code"]) == (503, "LEVEL_BUSY")
        assert "backup.restore" in busy.error["message"]
        going = got(up.browser, f"started/{started}")
        assert (going["ended"], going["run_id"]) == (False, None)
        assert going["progress"] == {"done": 100, "total": 300}
        assert got(up.browser, "runs", "beta")["runs"] == []
        assert time.monotonic() - since < 10  # none of them waited for its turn
    finally:
        go.set()
    done = ended(up.browser, started)
    assert done["report"] == {"name": "acme-1"} and done["run_id"] and not done["progress"]
    assert [s.level for s in up.opened].count("acme") == 1  # in the level's own session


def test_a_size_that_is_being_counted_gives_way_to_a_restore(start):
    counting, go = threading.Event(), threading.Event()

    def show(session: Any, **params: Any) -> Any:
        counting.set()
        assert go.wait(START_S)
        return {"bytes": 1}

    scopes = {"scopes": [{"id": "S1", "name": "big"}]}
    readers: list[Any] = []
    up = start({"storage.list": scopes, "storage.show": show, "backup.restore": {}})
    try:
        got(up.browser, "storage/scopes")
        assert counting.wait(START_S)
        readers = [s for s in up.opened if s.level == "acme"][1:]
        params = {"name": "acme-1", "passphrase": PASSPHRASE}
        asks = begin(up.browser, "backup.restore", params)["asks"]
        started = begin(up.browser, "backup.restore", params, confirmed=asks)["started"]
        ended(up.browser, started)
        assert len(readers) == 1 and readers[0].closed
    finally:
        go.set()


def test_a_restore_that_is_run_again_has_the_level_to_itself_too(real):
    name = back_up(real)
    first = call(real, "backup.restore", name=name, passphrase=PASSPHRASE)
    body: dict[str, Any] = {"params": {"passphrase": PASSPHRASE}, "once": "again-1"}
    at = f"{ACME}runs/{first['run_id']}/rerun"
    asks = real.post(at, body).json()["asks"]
    begun = real.post(at, {**body, "confirmed": asks}).json()
    assert begun["started"], begun
    assert ended(real, begun["started"])["status"] == "success"
