"""The console and the CLI go by toft's one clock: a test that sets it a year on sees in both of
them the day, a run that still runs, the trash and what can be undone as they are then."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from toft.session import Session
from toft.testing import clock_at, make_tenants, run_cli

from .conftest import Browser, over_own_sessions
from .test_storage_screen import make

NINE = datetime(2031, 5, 6, 9, tzinfo=UTC)
ACME = "/api/levels/acme/"


@pytest.fixture
def toft(capsys, monkeypatch) -> Callable[..., tuple[int, Any]]:
    """`toft("runs", "list")`: the command in acme, its exit code and its report, or its error."""

    def run(*argv: str) -> tuple[int, Any]:
        code, out, _ = run_cli(["--tenant", "acme", *argv, "--json"], capsys, monkeypatch)
        said = json.loads(out)
        return code, said["report"] if said["status"] == "success" else said["errors"][0]["code"]

    return run


def in_the_console(browser: Browser) -> dict[str, Any]:
    def get(path: str) -> Any:
        return browser.get(ACME + path).json()

    (job,) = (run for run in get("runs")["runs"] if run["status"] == "running")
    trash = get("storage/trash")
    (entry,) = trash["trash"]
    return {
        "day": get("today/log")["day"],
        "runs for": job["duration"],
        "trash": (entry["days_left"], trash["past"]),
        "undo": {one["operation"]: one["undoable"] for one in get("changes")["changes"]},
    }


def in_the_cli(toft: Callable[..., tuple[int, Any]]) -> dict[str, Any]:
    (job,) = (run for run in toft("runs", "list")[1]["runs"] if run["status"] == "running")
    (entry,) = toft("storage", "trash")[1]["trash"]
    gone = toft("storage", "gc", "--dry-run")[1]["items"]
    return {
        "day": toft("today")[1]["day"],
        "runs for": job["duration"],
        "trash": (entry["age"], entry["days_left"], [one["scope"] for one in gone]),
    }


def test_the_console_and_the_cli_are_a_year_on_when_the_clock_is(toft, start_job):
    day = NINE.astimezone().date()
    can = dict.fromkeys(("storage.trash", "artifacts.tag", "work.create"), True)
    with clock_at(NINE) as clock:
        make_tenants("acme")
        make(raw="folder", old="folder")
        with Session("acme", opened_by="console") as s, over_own_sessions() as browser:
            s.dispatch("storage.trash", scope="old").raise_for_error()
            tagged = browser.post(f"{ACME}artifacts/raw/tag", {"tags": ["late"]}).json()["undo"]
            made = browser.post(f"{ACME}tasks/create", {"title": "Ask for it"}).json()["undo"]
            start_job(s)
            assert in_the_console(browser) == {
                "day": str(day), "runs for": "0ms", "trash": (7, 0), "undo": can,
            }  # fmt: skip
            assert in_the_cli(toft) == {
                "day": str(day), "runs for": "0ms", "trash": ("0s", 7, []),
            }  # fmt: skip

            clock.move(days=365)
            then = str(day + timedelta(days=365))
            assert in_the_console(browser) == {
                "day": then, "runs for": "8760h00m", "trash": (0, 1), "undo": {},
            }  # fmt: skip
            assert in_the_cli(toft) == {
                "day": then, "runs for": "8760h00m", "trash": ("365d", 0, ["old"]),
            }  # fmt: skip
            recent = toft("runs", "list", "--since", "1d")[1]["runs"]
            assert [run["operation"] for run in recent] == ["storage.gc"]  # this test's, just now
            assert toft("work", "undo", made) == (3, "CHANGE_NOT_FOUND")
            refused = browser.post(f"{ACME}changes/{tagged}/undo", {})
            assert (refused.status, refused.json()["error"]["code"]) == (404, "CHANGE_NOT_FOUND")
