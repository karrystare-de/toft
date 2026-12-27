"""A load of a profile's names that turns out to be a job: a worker process of its own reads them,
and the page cancels it. What the console says then is what the page's own tests answer."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.testing import add_profile

from ..runtimes.kernels import session
from .conftest import over_own_sessions, until

ACME = "/api/levels/acme"
SAID = Path(__file__).parents[3] / "console/tests/answers.json"
TABLES = 20_000  # as many as take a worker longer than a page that asks every 20 ms


@pytest.fixture
def erp(create, tmp_path) -> None:
    create("acme")
    path = tmp_path / "erp.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE first (id INTEGER)")
        (page,) = db.execute("SELECT rootpage FROM sqlite_schema").fetchone()
        db.execute("PRAGMA writable_schema = ON")  # so that there are many at once
        many = ((f"t{no}", page, f"CREATE TABLE t{no}(id)") for no in range(TABLES))
        db.executemany("INSERT INTO sqlite_schema VALUES ('table', ?1, ?1, ?2, ?3)", many)
    with session() as s:
        add_profile(s, "erp", "sqlite", settings={"path": str(path)})


@pytest.mark.usefixtures("erp")
def test_one_that_is_cancelled_failed_with_the_code_that_says_so():
    with over_own_sessions(session, open_in=session) as browser:

        def get(path: str) -> dict[str, Any]:
            return browser.get(f"{ACME}/{path}").json()

        begun = browser.post(f"{ACME}/names/erp/load", {"once": "a"}).json()
        assert begun["started"], begun

        def its_run() -> str | None:
            said = get(f"started/{begun['started']}")
            assert not said["ended"], said
            job = said["run_id"] and get(f"runs/{said['run_id']}")["job"]
            return said["run_id"] if job else None

        run = until(its_run)
        assert get("names/erp")["loading"] == begun["started"]
        assert browser.post(f"{ACME}/runs/{run}/cancel", {}).status == 200
        now = until(lambda: s if (s := get(f"started/{begun['started']}"))["ended"] else None)
        assert (now["status"], [e["code"] for e in now["errors"]]) == ("failed", ["JOB_CANCELLED"])
        names = get("names/erp")
        assert (names["state"], names["loading"]) == ("none", None)
        again = browser.post(f"{ACME}/runs/{run}/cancel", {})
        assert (again.status, again.json()["error"]["code"]) == (409, "NOT_A_RUNNING_JOB")
    said = json.loads(SAID.read_text(encoding="utf-8"))["names"]["cancelled"]
    assert (said.keys(), said["status"]) == (now.keys(), now["status"])
    assert [e["code"] for e in said["errors"]] == ["JOB_CANCELLED"]
