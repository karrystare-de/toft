"""A pipeline that turns out to be a job, from its form in Tools: in a worker process of its own.
The page says what its steps did so far, and its run is cancelled from its own page."""

from __future__ import annotations

from typing import Any

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.runs.handlers import Show

from ..runtimes.kernels import session
from ..runtimes.test_pipeline_jobs import GIVEN, MARKER, RUN, api, saved  # noqa: F401 - fixtures
from .conftest import over_own_sessions
from .test_commands import ACME, begin, ended, until

pytestmark = pytest.mark.usefixtures("saved")


def busy(*_: Any) -> Any:
    raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "locked")


def test_its_page_says_how_far_it_got_and_cancels_it(monkeypatch):
    with over_own_sessions(session, open_in=session) as browser:
        assert browser.get(f"{ACME}commands/{RUN}").json()["in"] == "either"
        begun = begin(browser, RUN, **{**GIVEN, "vars": [f"branch={MARKER}"]}).json()
        assert begun["problems"] == begun["asks"] == [], begun

        def now() -> dict[str, Any]:
            return browser.get(f"{ACME}started/{begun['started']}").json()

        def in_the_api() -> dict[str, Any] | None:
            said = now()
            assert not said["ended"], said
            return said if len(said.get("report", {}).get("steps", ())) == 2 else None

        said = until(in_the_api, now)
        assert [(s["id"], s["rows"]) for s in said["report"]["steps"]] == [
            ("rates", 2),
            ("kept", 2),
        ]
        assert [w["table"] for w in said["report"]["writes"]] == ["sales.rates"]
        assert MARKER not in str(said)
        with monkeypatch.context() as unread:  # it goes on all the same
            unread.setattr(Show, "on_handle", busy)
            busy_now = now()
        assert not busy_now["ended"] and "report" not in busy_now
        assert [warning["code"] for warning in busy_now["warnings"]] == ["CATALOG_BUSY"]
        run = browser.get(f"{ACME}runs/{said['run_id']}").json()
        assert run["job"] and len(run["progress"]["steps"]) == 2
        done = browser.post(f"{ACME}runs/{said['run_id']}/cancel", {})
        assert done.status == 200, done.json()
        (error,) = ended(browser, begun["started"])["errors"]
        assert error["code"] == "JOB_CANCELLED"
        assert browser.get(f"{ACME}runs/{said['run_id']}").json()["status"] == "cancelled"
