"""The answers the front end's tests are made of are the server's own (console/tests/answers.json):
the page's types are checked against them, and its tests show them. This makes real runs, of
every kind a level has, and asks the real console about them; the file must hold just that.

After a change to an answer, write the file again and commit it with the page's change:

    TOFT_WRITE_ANSWERS=1 uv run pytest tests/unit/console/test_answers.py

What differs each time (ids, moments, how long, pids) is replaced, each id by one that sorts as
it did."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts.catalog import ArtifactCatalog
from toft.console.server import Console
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch.jobs import LOG_FILE
from toft.session import Session, TenantCommands

from .conftest import PAGES, Browser, running

FILE = Path(__file__).parents[3] / "console" / "tests" / "answers.json"
ID = re.compile(r"\b[0-7][0-9A-HJKMNP-TV-Z]{25}\b")
SAME = {
    "started_at": "2026-12-22T14:00:00.000+00:00",
    "finished_at": "2026-12-22T14:00:07.000+00:00",
    "started": "2026-12-22 14:00:00",
    "opened_at": "2026-12-22T10:00:00+00:00",
    "last_call_at": "2026-12-22T14:00:00+00:00",
    "expires_at": "2026-12-23T02:00:00+00:00",
    "duration": "12ms",
    "pid": 1234,
    "version": "1.2.3",
}  # fmt: skip


def settled(value: Any) -> Any:
    """`value` with what differs from one time to the next replaced."""

    def same(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {k: same(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [same(v) for v in value]
        return SAME[key] if key in SAME and value is not None else value

    text = json.dumps(same(value), indent=2, ensure_ascii=False)
    ids = {found: f"01K{at:023d}" for at, found in enumerate(sorted(set(ID.findall(text))), 1)}
    return json.loads(ID.sub(lambda m: ids[m[0]], text))


@pytest.fixture
def answers(tmp_path, start_job, gone_session) -> dict[str, Any]:
    """What the console answers of a level with a run of each kind."""
    with TenantCommands() as commands:
        for name in ("acme", "old"):
            commands.dispatch("tenant.create", name=name).raise_for_error()
        commands.dispatch("tenant.archive", name="old").raise_for_error()
    console = Console(
        open_session=lambda level: Session(level, opened_by="console"),
        open_commands=TenantCommands,
        pages=PAGES,
        selected="acme",
    )
    with running(console), Session("acme", "prod", opened_by="script") as s:
        browser = Browser(console)
        browser.enter()

        def get(path: str) -> Any:
            return browser.get(f"/api/{path}").json()

        def of(run_id: str, part: str = "") -> Any:
            return get(f"levels/acme/runs/{run_id}{part}")

        made = s.dispatch("storage.create", scope="raw", kind="folder")
        gone = s.dispatch("storage.create", scope="scratch", kind="folder")
        with ArtifactCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as catalog:
            catalog.delete(gone.artifacts[0])  # as its module does, in the end
        failed = s.dispatch("storage.show", scope="nowhere")
        no_runtime = s.dispatch("db.list", profile="erp")
        cancelled, job = start_job(s), start_job(s)
        for one in (cancelled, job):
            (Path(one.temp_folder) / LOG_FILE).write_bytes(b"reading orders\n")
        browser.post(f"/api/levels/acme/runs/{cancelled.run_id}/cancel")
        gone_session("acme")
        (child, *_) = of(made.run_id)["children"]
        return settled(
            {
                "start": get("start"),
                "runs": get("levels/acme/runs?all=true"),
                "counts": get("levels/acme/runs/counts?all=true"),
                "run": {
                    "succeeded": of(made.run_id),
                    "failed": of(failed.run_id),
                    "reached_no_runtime": of(no_runtime.run_id),
                    "cancelled": of(cancelled.run_id),
                    "running": of(job.run_id),
                    "artifact_gone": of(gone.run_id),
                    "child": of(child["run_id"]),
                },
                "log": {
                    "live": of(job.run_id, "/log"),
                    "none": of(made.run_id, "/log"),
                    "of_a_child": of(child["run_id"], "/log"),
                    "cancelled": of(cancelled.run_id, "/log"),
                },
                "sessions": get("levels/acme/sessions"),
                "refused": of(new_id()),
            }
        )


def test_the_front_ends_answers_are_the_servers_own(answers):
    text = json.dumps(answers, indent=2, ensure_ascii=False) + "\n"
    if os.environ.get("TOFT_WRITE_ANSWERS"):
        FILE.write_text(text, encoding="utf-8", newline="\n")
    assert text == FILE.read_text(encoding="utf-8"), (
        "the console answers something else than console/tests/answers.json holds: write it "
        "again with TOFT_WRITE_ANSWERS=1, and see that the page still shows it"
    )


def test_they_are_of_every_kind_of_run(answers):
    """The runs that broke the page once: one that reached no runtime, an artifact that is gone."""
    by_status = {name: run["status"] for name, run in answers["run"].items()}
    assert by_status["failed"] == by_status["reached_no_runtime"] == "failed"
    assert by_status["cancelled"] == "cancelled" and by_status["running"] == "running"
    assert answers["run"]["reached_no_runtime"]["runs_in"] is None
    assert answers["run"]["artifact_gone"]["artifacts"][0]["name"] is None
    assert {"notebook", "script"} <= {s["opened_by"] for s in answers["sessions"]["sessions"]}
