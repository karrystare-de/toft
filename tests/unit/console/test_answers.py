"""The answers the front end's tests are made of are the server's own (console/tests/answers.json):
the page's types are checked against them, and its tests show them. This makes real runs, of
every kind a level has, and asks the real console about them; the file must hold just that.

After a change to an answer, write the file again and commit it with the page's change:

    TOFT_WRITE_ANSWERS=1 uv run pytest tests/unit/console/test_answers.py

What differs each time (ids, moments, how long, pids), and from one machine to the next (the SQLite
of its Python), is replaced, each id by one that sorts as it did."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import UUID
from zoneinfo import ZoneInfo

import pyarrow as pa
import pytest
from deltalake import write_deltalake

from toft import modules
from toft.artifacts.catalog import ArtifactCatalog, LinkRow, now
from toft.console.transfers import SENT
from toft.console.yeses import Yeses
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Outcome
from toft.dispatch.jobs import LOG_FILE
from toft.runtimes.catalog import RuntimeCatalog
from toft.session import Session, TenantCommands
from toft.storage import projects as storage_projects
from toft.storage.catalog import StorageCatalog
from toft.storage.temp_problems import BAD_NAME
from toft.testing import (
    MemoryClipboard,
    MemorySecrets,
    add_profile,
    clock_at,
    inline_session,
    make_tenants,
    ok,
)
from toft.vault import portable
from toft.vault.configs import VaultConfig
from toft.vault.handlers import Test as ProfileTest
from toft_day.show import PARTS
from toft_db import names as db_names

from ..runtimes.conftest import STORE, FakeStorage
from ..runtimes.executor_helpers import Spawns, executor_storage
from ..storage.test_env_ops import FakeUv as RuntimesUv
from ..storage.test_env_ops import fake_checkout
from ..storage.test_project_uv import FakeUv, venv_python
from ..storage.test_temp import insert_temp_row
from .conftest import Browser, over_own_sessions
from .test_commands import begin, ended, until

FILE = Path(__file__).parents[3] / "console" / "tests" / "answers.json"
ID = re.compile(r"\b[0-7][0-9A-HJKMNP-TV-Z]{25}\b")
SAME = {
    "started_at": "2026-12-22T14:00:00.000+00:00",
    "finished_at": "2026-12-22T14:00:07.000+00:00",
    "started": "2026-12-22 14:00:00",
    "updated": "2026-12-22 14:00:00",
    "opened_at": "2026-12-22T10:00:00+00:00",
    "last_call_at": "2026-12-22T14:00:00+00:00",
    "last_active": "2026-12-22T14:00:00.000+00:00",
    "expires_at": "2026-12-23T02:00:00+00:00",
    "duration": "12ms",
    "sha256": "0" * 64,
    "pid": 1234,
    "version": "1.2.3",
    "built": "0" * 16,
    "at": "2026-12-22T14:00:00.000+00:00",
    "created_at": "2026-12-22T14:00:00.000+00:00",
    "built_at": "2026-12-07T10:00:00+00:00",
    "last_good_at": "2026-12-22T14:00:00.000+00:00",
    "updated_at": "2026-12-22T14:00:00.000+00:00",
    "said_at": "2026-12-22T14:00:00.000+00:00",
    "closed_at": "2026-12-22T14:00:00.000+00:00",
    "saved_at": "2026-12-22T14:00:00.000+00:00",
    "baseline_saved_at": "2026-12-22T14:00:00.000+00:00",
    "baseline_at": "2026-12-22T14:00:00.000+00:00",
    "ticked_at": "2026-12-22T14:00:00.000+00:00",
    "last_run_at": "2026-12-22T14:00:00.000+00:00",
    "ran_well_at": "2026-12-22T14:00:00.000+00:00",
    "moved_at": "2026-12-22T14:00:00.000+00:00",
    "made_at": "2026-12-22T14:00:00.000+00:00",
    "began_at": "2026-12-22T14:00:00.000+00:00",
    "ended_at": "2026-12-22T14:00:07.000+00:00",
    "archived_at": "2026-12-22T14:00:00.000+00:00",
    "changed_at": "2026-12-22T14:00:00.000+00:00",
    "loaded_at": "2026-12-22T09:58:00.000+00:00",
    "draft_at": "2026-12-22T14:00:00.000+00:00",
    "added_at": "2026-12-22T14:00:00.000+00:00",
    "captured": "2026-12-22T14:00:00.000+00:00",
    "typed_at": "2026-12-22T14:00:00.000+00:00",
    "mark": "1.2.3",
    "deleted_at": "2026-12-22T14:00:00+00:00",
    "restore_by": "2027-01-21T14:00:00.000+00:00",
    "until": "2026-12-29T14:00:00.000+00:00",
    "asked_at": "2026-12-22T14:00:00+00:00",
    "sized_at": "2026-12-22T14:00:00.000+00:00",
    "modified": "2026-12-22T14:00:00.000+00:00",
    "read_on": "2026-12-22",
    "oldest": "2026-12-22T14:00:00.000+00:00",
    "discard_failed": "2026-12-22T14:00:00.000+00:00",
    "console": "2026-12-22T14:00:00.000+00:00",
    "dir": "/home/me/.toft-backups",
    "seconds": 1.5,
    "written": "2026-12-22T14:00:00.000+00:00",
}  # fmt: skip
ON_WINDOWS = str.maketrans("<>=", "()-")  # which allows no such name
DOCTORED = "storage.doctor"
CATALOG = re.compile(r"\S+storage\.sqlite")  # its path, in the fix of a temp scope
CHECKOUT = Path(__file__).parents[3].as_posix()
# a path in the command of a kit, which Windows gets in quotes and other systems without
OF_A_KIT = re.compile(rf'(?:\\")?{re.escape(CHECKOUT)}(/[\w/.-]+)(?:\\")?')
BACKUP = re.compile(r"personal-\d{4}-\d\d-\d\dT\d{4}")  # its name has when it was made
VERSION_ID = re.compile(r'"version_id": "([0-9a-f]{16})"')  # of a lake table's version
DELTA_ID = re.compile(r'(?<="delta_id": ")[0-9a-f-]{36}')  # of a lake table
TYPED_AT = re.compile(r"(?<=typed meanwhile \(at )[^)]+")  # in the refusal of a draft
STATE = re.compile(r'(?<="state": ")[0-9a-f]{64}')  # of a graph; a word anywhere else
SQLITE = re.compile(r"(?<=\bSQLite )\d+(?:\.\d+)+")  # what a test of an sqlite profile says it met
TIMES = ("at", "until")  # of the schedule, whose days are fixed here: by the clock, as 14:30
PLANTED = "typed-in-the-vault-8Kq"  # the vault's secret, and a credential typed as a setting
FORMS = ("storage.create", "storage.trash", "vault.export", "runtimes.explain")
OF_BACKUPS = ("backup.create", "backup.restore", "backup.prune")


def settled(value: Any) -> Any:
    """`value` with what differs from one time to the next replaced."""

    def same(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            if value.keys() == {"id", "key"}:  # of a page
                return {"id": "0" * 32, "key": "0" * 64}
            stays = TIMES if {"day", "until"} <= value.keys() else ()
            return {k: v if k in stays else same(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [same(v) for v in value]
        # a document's `version` is a number, which stays
        return SAME[key] if isinstance(value, type(SAME.get(key, ...))) else value

    text = json.dumps(same(value), indent=2, ensure_ascii=False)
    text = OF_A_KIT.sub(r"/src/toft\1", CATALOG.sub("/home/me/toft/storage.sqlite", text))
    text = BACKUP.sub("personal-2026-12-22T1400", text)
    for at, found in enumerate(dict.fromkeys(VERSION_ID.findall(text)), 1):
        text = text.replace(found, f"{at:016x}")  # in what a check was of too
    tables = {found: str(UUID(int=at)) for at, found in enumerate(DELTA_ID.findall(text), 1)}
    text = DELTA_ID.sub(lambda m: tables[m[0]], text)
    text = STATE.sub("0" * 64, text)
    text = TYPED_AT.sub("2026-12-22T14:00:00.000+00:00", text)
    text = SQLITE.sub("3.53.1", text)
    ids = {found: f"01K{at:023d}" for at, found in enumerate(sorted(set(ID.findall(text))), 1)}
    return json.loads(ID.sub(lambda m: ids[m[0]], text))


def artifacts_of(browser: Browser, s: Session) -> dict[str, Any]:
    """What is said of artifacts and of operations, of a level that holds some of each kind."""
    at = "levels/acme"

    def get(path: str) -> Any:
        return browser.get(f"/api/{at}/{path}").json()

    with Session("personal", opened_by="script") as mine:
        mine.dispatch("storage.create", scope="snippets", kind="folder").raise_for_error()
    sales, old = (
        s.dispatch("storage.create", scope=scope, kind="folder", purpose=purpose).artifacts[0]
        for scope, purpose in (
            ("sales", "What the <b>sales</b> reports are made of."),
            ("old", "x"),
        )
    )
    raw = next(a["id"] for a in get("artifacts?text=raw")["artifacts"])
    with ArtifactCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as catalog:
        catalog.change(sales, stage="building")  # as an earlier toft let a folder have one
    for operation, params in (
        ("tag", {"id": sales, "tags": ["orders", "orders/eu"]}),
        ("describe", {"id": sales, "text": "What the <b>sales</b> reports are made of."}),
        ("link", {"source": sales, "type": "derived_from", "target": raw}),
        ("link", {"source": old, "type": "references", "target": sales}),
        ("set_status", {"id": old, "status": "superseded", "superseded_by": sales}),
        ("views", {"action": "save", "name": "mine", "filter": {"tags": ["orders"]}}),
        ("views", {"action": "pin", "name": "mine"}),
        ("views", {"action": "pin", "id": raw}),
        ("visit", {"page": f"artifacts/{sales}"}),
        ("visit", {"page": "runs?status=failed", "title": "Runs: Failed"}),
        (
            "views",
            {"action": "pin", "page": f"runs?artifact={sales}", "title": f"Runs: {sales}"},
        ),
    ):
        s.dispatch(f"artifacts.{operation}", **params).raise_for_error()
    with ArtifactCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as catalog:
        catalog.add_link(LinkRow(new_id(), sales, "supports", new_id(), now(), "owner"))

    return {
        "artifacts": get("artifacts?status=all&level=all"),
        "artifact_counts": get("artifacts/counts?status=all&level=all"),
        "words": get("artifacts/words"),
        "artifact": {"linked": get(f"artifacts/{sales}"), "superseded": get(f"artifacts/{old}")},
        "touched": get(f"artifacts/{sales}/runs"),
        "changed": browser.post(f"/api/{at}/artifacts/{sales}/tag", {"tags": ["eu"]}).json(),
        "search": get("search?text=sales&part=true"),
        "matches": get("search/matches?text=sales&part=true"),
        "graph": {"level": get("graph?limit=500"), "near": get(f"graph?id={sales}&limit=60")},
        "views": get("views?counted=true"),
        "pages": {
            **(seen := get("pages?by_day=true")),
            "recent": [{**one, "day": "2026-12-22"} for one in seen["recent"]],
        },
        "at_once": {
            what: browser.post(f"/api/{at}/many/{what}", {**body, "dry_run": True}).json()
            for what, body in many_changes(sales, old).items()
        },
        "operations": [one for one in get("commands")["operations"] if one["name"] in FORMS],
        "forms": {operation: get(f"commands/{operation}") for operation in (*FORMS, *OF_BACKUPS)},
        "begun": {
            "wrong": begin(browser, "storage.trash").json(),
            "asks": begin(browser, "storage.trash", scope="sales").json(),
        },
        "ended": {
            "table": ended(browser, begin(browser, "storage.list").json()["started"]),
            "refused": ended(
                browser, begin(browser, "storage.show", "k2", scope="sale").json()["started"]
            ),
        },
    }


def many_changes(sales: str, old: str) -> dict[str, dict[str, Any]]:
    """What is asked of several that a list ticks: one of them has the tag, and one is gone."""
    gone = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
    asked = {"ids": [old, sales, gone], "seen": {gone: "2026-12-28T08:00:00Z"}}
    return {
        "tag": {**asked, "tags": ["orders"]},
        "untag": {**asked, "tags": ["orders"]},
        "archive": asked,
    }


def made_again(browser: Browser) -> dict[str, Any]:
    """What is said of calls that are made again: a run all of which was kept, one with a param
    to give again, presets of the level's own and of personal's."""
    at = "/api/levels/acme"

    def get(path: str) -> Any:
        return browser.get(f"{at}/{path}").json()

    with Session("acme", opened_by="script") as s:  # in the console's own environment: none
        whole = s.dispatch("storage.list", kind="folder").run_id
        scope = s.dispatch("storage.create", scope="kept", kind="folder").artifacts[0]
        asks = s.dispatch("artifacts.describe", id=scope, text="Why it is there.")
    with Session("personal", opened_by="script") as mine:
        mine.dispatch(
            "runs.preset_save", name="folders", operation="storage.list", params={"kind": "folder"}
        ).raise_for_error()
    saved = browser.post(f"{at}/presets", {"name": "say-why", "run_id": asks.run_id}).json()
    again = browser.post(f"{at}/runs/{whole}/rerun", {"params": {}, "once": "a1"}).json()
    return {
        "again": {"whole": get(f"runs/{whole}/rerun"), "asks": get(f"runs/{asks.run_id}/rerun")},
        "reran": get(f"runs/{ended(browser, again['started'])['run_id']}"),
        "command": get(f"runs/{asks.run_id}/command"),
        "presets": get("presets"),
        "preset": get("presets/say-why"),
        "saved": saved,
    }


# of the list of tools, besides the first operation of each module: one of every tier, one that
# asks first, one that starts in each other place, and kits with a form and without
TOOLS = (
    "dataset.write", "docs.edit", "lookups.remove", "notebook.stop", "runs.rerun",
    "runtimes.remove", "storage.create", "storage.list", "storage.trash",
    "toolkit.list", "toolkit.csvdoctor", "toolkit.jsonflatten", "toolkit.xmltable",
    "toolkit.avrodecode", "toolkit.kafka", "toolkit.duckdb",
)  # fmt: skip


def tools_of(browser: Browser) -> dict[str, Any]:
    """What the list of tools has, and what becomes of a form's params: a preset that has run, one
    whose name is taken, a command, and what is wrong with them."""
    at = "/api/levels/acme"

    def post(path: str, **body: Any) -> Any:
        return browser.post(f"{at}/{path}", body).json()

    listed = browser.get(f"{at}/tools").json()
    firsts = {one["name"].split(".")[0]: one["name"] for one in reversed(listed["operations"])}
    shown = {*firsts.values(), *TOOLS}
    form = {"operation": "storage.list", "params": {"kind": "folder"}}
    saved = post("presets", name="folders", description="Where files land.", **form)
    kept = browser.get(f"{at}/presets/folders/run").json()
    again = {"params": {}, "once": "p1", "saved_at": kept["saved_at"]}
    ended(browser, post("presets/folders/run", **again)["started"])
    return {
        "list": listed | {"operations": [t for t in listed["operations"] if t["name"] in shown]},
        "saved": saved,
        "taken": post("presets", name="folders", **form),
        "presets": browser.get(f"{at}/presets").json(),
        "command": post("commands/storage.list/command", params=form["params"]),
        "wrong": post("commands/storage.trash/command", params={}),
    }


def zips_of(browser: Browser) -> dict[str, Any]:
    """A kit as a zip: how large each gets, one that is made and one that was there already, the
    list, what its page asks before it is saved, and its end."""
    at = "/api/levels/acme"

    def get(path: str) -> Any:
        return browser.get(f"{at}/{path}").json()

    def make(once: str) -> Any:
        given = {"kit": "csvdoctor", "size": "slim", "once": once}
        return ended(browser, browser.post(f"{at}/zips", given).json()["started"])

    whole = {"slim": 22_528, "box": 25_748_783, "package": 47_711_030}
    parts = {"uv": 25_726_255, "python": 21_962_247, "wheels": 0}
    loads = {"slim": 0, "box": parts["uv"], "package": parts["uv"] + parts["python"]}

    def steady(value: Any) -> Any:
        """Without what changes with a kit's text, with the uv and the Python of a zip, with the
        day and with the folder."""
        if isinstance(value, list):
            return [steady(v) for v in value]
        if not isinstance(value, dict):
            return value
        size = value.get("size", "slim")
        fixed = {
            "bytes": parts.get(value.get("part", ""), whole[size]), "weighs": "as `bytes` says",
            "download_bytes": loads[size], "downloads": "as `parts` says",
            "last_day": "2026-12-29", "path": "zips/csvdoctor-slim.zip",
        }  # fmt: skip
        return {
            k: fixed[k] if k in fixed and v is not None else steady(v) for k, v in value.items()
        }

    made = make("z1")
    one = made["report"]["id"]
    return steady(
        {
            "made": made,
            "again": make("z2"),
            "list": get("zips"),
            "sizes": get("kits/csvdoctor/sizes"),
            "one": get(f"zips/{one}"),
            "deleted": browser.post(f"{at}/zips/{one}/delete", {}).json(),
            "gone": get(f"zips/{one}"),
        }
    )


def backups_of(browser: Browser) -> dict[str, Any]:
    """What is said of a level's backups, and of what each operation on them would do and did.
    Of personal: acme has jobs that run, which would be in a restore's way."""
    at = "/api/levels/personal"

    def call(operation: str, **params: Any) -> dict[str, Any]:
        start = f"{at}/commands/{operation}/start"
        begun = browser.post(start, {"params": params, "once": new_id()}).json()
        return until(
            lambda: s if (s := browser.get(f"{at}/started/{begun['started']}").json())["ended"]
            else None
        )  # fmt: skip

    def sized(value: Any) -> Any:  # what a catalog takes differs by SQLite's version
        if isinstance(value, dict):
            same = {"bytes": 262144, "size": "256.0 KiB"}
            return {k: same[k] if k in same else sized(v) for k, v in value.items()}
        return [sized(v) for v in value] if isinstance(value, list) else value

    would = {"create": call("backup.create", dry_run=True)}
    made = call("backup.create", passphrase="a passphrase")
    name = made["report"]["name"]
    would["restore"] = call("backup.restore", name=name, dry_run=True)
    without = {"name": name, "without_secrets": True, "dry_run": True}
    would["restore_without"] = call("backup.restore", **without)
    would["prune"] = call("backup.prune", dry_run=True)
    listed = browser.get(f"{at}/storage/backups").json()
    return {"backups": sized(listed), "plans": sized({**would, "made": made})}


def tenants_of(browser: Browser) -> dict[str, Any]:
    """What is said of the tenants, one of them archived, of a tenant's own settings, and of the
    tasks of the archived one."""
    at = "/api/levels/acme/settings"

    def get(path: str) -> Any:
        return browser.get(path).json()

    def post(path: str, body: dict[str, Any] | None = None) -> Any:
        return browser.post(path, body).json()

    never = get(at)
    given = {"words": ["Acme Retail", "ORA7", "ora7", "x1"], "base": 0}
    saved = post(f"{at}/words", given)
    made = post("/api/tenants", {"name": "gamma", "display_name": "Gamma Sons"})
    refused = post("/api/tenants", {"name": "Gamma Sons"})
    tasks = "/api/levels/gamma/tasks"
    late = {"title": "Hand over the ledger", "due": "2026-12-01", "repeat": "weekly"}
    task = post(f"{tasks}/create", late)["id"]
    post(f"{tasks}/create", {"title": "Write the letter", "parent": task})
    archived = post("/api/tenants/gamma/archive")
    coloured = post("/api/tenants/gamma/colour", {"colour": "brown"})  # which another one has
    return {
        "tenants": get("/api/tenants"),
        "settings": {
            "never_set": never,
            "set": get(at),
            "personal": get("/api/levels/personal/settings"),
        },
        "words_saved": saved,
        "words_undone": post(f"/api/levels/acme/changes/{saved['undo']}/undo"),
        "words_refused": post(f"{at}/words", given),
        "word_refused": post(f"{at}/words", {"words": ["Acme", "or\x00a7"], "base": 2}),
        "tenant_made": made,
        "tenant_refused": refused,
        "tenant_archived": archived,
        "tenant_coloured": coloured,
        "archived_tasks": {"found": get(tasks), "page": get(f"{tasks}/{task}")},
        "tenant_command": get("/api/tenants/command?name=gamma"),
    }


def every_level(folder: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What is said of the levels side by side, in a home of their own: one with something of most
    things, one whose documents can't be read, and an archived one. They were made today, so each
    has one line of each trend: the real day, as the ids and the lake's own log say it. And the week
    of 24 December 2026 in all of them, asked for at 16:00 on the 22nd, by the clock of each
    computer, when no hour of an entry is over yet: `week` has when the tenants are busy, `mine`
    what personal has, `free` when personal has time."""

    def steady(value: Any, key: str = "", by: str = "") -> Any:  # what differs by day and computer
        if key in ("start", "end", "now") and "T" in value:  # each computer has a zone of its own
            return ("2026-12-22T16:00" if key == "now" else value[:16]) + "+01:00"
        if isinstance(value, dict):
            return {k: steady(v, k, value.get("by", "")) for k, v in value.items()}
        if isinstance(value, list):
            return [steady(one) for one in value]
        begins = {"week": "2026-12-21", "day": "2026-12-22", "month": "2026-12-01"}
        same = {"bytes": 3 * 2**20, "size": "3.0 MiB", "lake_bytes": 2**20, "lake_size": 2**20,
                "lake_growth": 2**19, "begins": begins.get(by)}  # fmt: skip
        return same[key] if key in same and value not in (0, "0 B") else value

    with monkeypatch.context() as patched:
        patched.setenv("TOFT_HOME", str(folder / "toft"))
        make_tenants("acme", "borealis", "corvid")
        with Session("acme", opened_by="script") as s:

            def do(operation: str, *value: Any, **params: Any) -> Any:
                return s.dispatch(operation, *value, **params).raise_for_error()

            for scope, kind in (("orders", "lake"), ("raw", "folder"), ("work/feed", "project")):
                do("storage.create", scope=scope, kind=kind)
            do("dataset.write", pa.table({"id": [1, 2]}), table="orders.returns")
            do("docs.save", doc=do("docs.new", title="Returns", text="a").artifacts[0], text="b")
            do("work.create", title="Ask for the export", due="2026-01-02")
            asked = do("work.create", title="Read the contract").artifacts[0]
            do("work.set_status", tasks=[asked], status="done")
            add_profile(s, "erp", "sqlite", settings={"path": str(folder / "erp.db")})
            assert not s.dispatch("storage.show", scope="nowhere").ok
            for given in (
                {"at": "10:00", "length": "1 h"},
                {"at": "10:30", "length": "2 h"},
                {"all_day": True},
            ):
                do("schedule.create", title="Audit", day="2026-12-23", **given)
        with Session("personal", opened_by="script") as mine:
            for title, given in {
                "Tax call": {"at": "10:15", "length": "45 min"},
                "Send the form": {"at": "12:00", "kind": "deadline"}, "Day off": {"all_day": True},
            }.items():  # fmt: skip
                mine.dispatch(
                    "schedule.create", title=title, day="2026-12-23", **given
                ).raise_for_error()
        with TenantCommands() as commands:
            commands.dispatch("tenant.archive", name="corvid").raise_for_error()
        with over_own_sessions() as browser:
            TenantContext.at(toft_home(), "borealis").catalog_path("docs").write_bytes(b"no" * 999)
            mine, days = "/api/levels/personal/week", "when=2026-12-21..2026-12-27"
            asked = {"every": "/api/global", "acme": "/api/global/levels/acme"}
            said = {name: steady(browser.get(path).json()) for name, path in asked.items()}
            asked = {
                "week": "/api/global/week?day=2026-12-24", "mine": f"{mine}?{days}",
                "free": f"{mine}/free?{days}",
            }  # fmt: skip
            with clock_at(datetime(2026, 12, 22, 16).astimezone(UTC)):
                return said | {
                    name: steady(browser.get(path).json()) for name, path in asked.items()
                }


def used_here(browser: Browser) -> dict[str, Any]:
    """What is said of Use here: a look at a preset that names what the tenant doesn't have, its
    copy, a second look, a look at one that keeps to an older revision and shares its name with a
    query, and what the copies say once two of the originals have changed."""
    at = "/api/levels/acme"

    def look(one: str) -> Any:
        return browser.post(f"{at}/use/look", {"of": f"personal:{one}"}).json()

    def copy(one: str, to: str) -> Any:
        return browser.post(f"{at}/use", {"of": f"personal:{one}", "to": to}).json()

    def of(made: dict[str, Any]) -> Any:
        return browser.get(f"{at}/made-from/{made['id']}").json()

    def save(s: Session, sql: str, name: str = "rates") -> str:
        saved = s.dispatch("query.save", name=name, sql=sql, engine="sqlite")
        return saved.raise_for_error().report["id"]

    call = {"name": "personal:rates", "profile": "bank", "binds": {"day": 1}}
    with Session("personal", opened_by="script") as s:
        query = save(s, "SELECT 1")
        kept = s.dispatch(
            "runs.preset_save", name="fetch-rates", operation="query.fetch_all", params=call
        )
        preset = kept.raise_for_error().report["id"]
        for sql in ("SELECT 1", "SELECT 2"):
            save(s, sql, "days")
        call = {"name": "days", "rev": 1, "profile": "bank"}
        kept = s.dispatch("runs.preset_save", name="days", operation="query.fetch_all", params=call)
        days = kept.raise_for_error().report["id"]
        made = s.dispatch("docs.new", title="House rules", text="# Rules\n")
        document = made.raise_for_error().report["id"]
    said = {"look": look(preset), "refused": browser.post(f"{at}/use", {"of": "rates"}).json()}
    said["copy"] = copy(preset, "fetch-rates")
    said["again"], said["pinned"] = look(preset), look(days)
    said["taken"] = copy(preset, "fetch-rates")
    said["query"], said["document"] = copy(query, "rates"), copy(document, "House rules")
    said["of_unchanged"] = of(said["query"])
    with Session("personal", opened_by="script") as s:
        save(s, "SELECT 2")
        s.dispatch("docs.save", doc=document, text="# Other rules\n", base=1).raise_for_error()
    said["of_query"], said["of_document"] = of(said["query"]), of(said["document"])
    said["of_preset"] = of(said["copy"])
    # a preset has no revisions: when it was saved stands for one
    text = json.dumps(said, ensure_ascii=False)
    for one in ("look", "pinned"):
        text = text.replace(said[one]["revision"], SAME["created_at"])
    return json.loads(text)


def promotes(browser: Browser) -> dict[str, Any]:
    """What is said of a promote: a dry run that finds something of every kind in a document, the
    one that finds nothing in the changed copy, its copy in personal, and one that is refused."""
    at = "/api/levels/acme/promote"

    def get(path: str) -> Any:
        return browser.get(f"{at}{path}").json()

    def ended(what: str, copy: dict[str, Any]) -> Any:
        body = {"items": [rules], "copies": {rules: copy}, "once": f"{what}-{len(copy)}"}
        started = browser.post(f"{at}/{what}", body).json()["started"]

        def call() -> Any:
            return said if (said := get(f"/calls/{started}"))["ended"] else None

        return until(call)

    text = (
        "# Refunds\n\nAsk ops@ora7.internal, on 10.20.30.9 or ora7.corp.internal.\n"
        "Contoso pays; Acme keeps.\npassword: made-up-Vq9-Lx27\n"
    )
    with TenantCommands() as commands:
        words = commands.dispatch("tenant.set_promote_words", name="acme", words=["Contoso"])
        words.raise_for_error()
    with Session("acme", opened_by="script") as s:
        made = s.dispatch("docs.new", title="Refunds at Contoso", kind="design", text=text)
        made.raise_for_error()
        s.dispatch("query.save", name="refunds", sql="SELECT 1", engine="sqlite").raise_for_error()
    rules = made.report["id"]
    found = ended("scan", {})
    (copy,) = found["copies"]
    changed = {
        "name": "Refunds",
        "parts": {"text": "# Refunds\n\nAsk them.\n"},
        "seen": copy["seen"],
    }
    return {
        "list": get("?text=refund"),
        "count": get("/count"),
        "found": found,
        "refused": ended("copy", {"seen": copy["seen"]}),
        "clean": ended("scan", changed),
        "copied": ended("copy", changed),
        "before": get("/before"),
    }


def documents(browser: Browser) -> dict[str, Any]:
    """What is said of documents: a decision of three versions with a draft, one of personal's, one
    in the trash, and one that links to the decision, which is given another title in the end."""
    at = "/api/levels/acme/documents"

    def get(path: str) -> Any:
        return browser.get(f"{at}{path}").json()

    def post(path: str, **body: Any) -> Any:
        return browser.post(f"{at}/{path}", body).json()

    with Session("personal", opened_by="script") as mine:
        whole = "## What it is\n\n## How it works\n"
        slowly = mine.dispatch("docs.new", title="Slowly changing", kind="concept", text=whole)
        less = {"doc": slowly.report["id"], "text": "## What it is\n"}
        mine.dispatch("docs.save", **less).raise_for_error()
    sections = f"/api/levels/personal/documents/{slowly.report['id']}/add_sections"
    made = post("new", title="Keep <b>orders</b>", kind="decision", tags=["orders"])
    doc = made["id"]
    saved = post(f"{doc}/save", text="# Keep\n\nFor five years.\n", name="first")
    writing = {"base": saved["edit"], "writer": "w", "number": 1}
    drafted = post(f"{doc}/draft", text="# Keep\r\n\nFor seven years.", **writing)
    aside = post(f"{doc}/aside", text="Another\n")
    old = post("new", title="Old plan")["id"]
    link = "[[Keep <b>orders</b>#Keep]]"
    naming = post("new", title="Why five years", text=f"See {link}.")
    said = {
        "made": made,
        "saved": saved,
        "drafted": drafted,
        "aside": aside,
        "fielded": post(f"{doc}/fields", fields={"status": "accepted"}),
        "kinded": post(f"{old}/kind", kind="idea"),
        "deleted": post(f"{old}/delete"),
        "words": get("/words"),
        "list": get(""),
        "texts": get("/texts?text=seven"),
        "trash": get("?status=trashed"),
        "kind_many": browser.post(
            "/api/levels/acme/many/kind",
            {"docs": [doc, naming["id"], old], "seen": {old: "x"}, "kind": "note", "dry_run": True},
        ).json(),
        "document": get(f"/{doc}"),
        "same": get(f"/{doc}?unless_edit={aside['edit']}"),
        "trashed": get(f"/{old}"),
        "versions": get(f"/{doc}/versions"),
        "diff": get(f"/{doc}/diff?a=2&b=3&context=0"),
        "stale": post(f"{doc}/draft", text="late", base=1, writer="v", number=1),
        "linked": browser.get(f"/api/levels/acme/artifacts/{doc}").json(),
        "followed": post(f"{naming['id']}/follow", target=link[2:-2]),
        "named_nothing": post(f"{naming['id']}/follow", target="Nobody"),
        "preview": post(f"{naming['id']}/preview", target=link[2:-2]),
        "preview_nothing": post(f"{naming['id']}/preview", target="Nobody"),
        "backlinks": post(f"{doc}/backlinks", sources=[naming["id"]]),
        "linkable": post(f"{naming['id']}/linkable", text="keep"),
        "named": post(f"{doc}/name_version", of_version=1, name="as sent"),
        "missing": browser.post(sections, {"dry_run": True}).json(),
        "sections_added": browser.post(sections, {}).json(),
        "none_missing": browser.post(sections, {"dry_run": True, "sections": None}).json(),
    }
    renamed = post(f"{doc}/rename", to="Keep orders")
    writing = {"base": naming["edit"], "writer": "w", "number": 1}
    drafted = post(f"{naming['id']}/draft", text=f"See {link}. More.", **writing)
    slot = post("new", title="Restart slot")["id"]
    text = "First the restart slot. Then <i>restart slot</i>, and more.\n"
    says = post("new", title="On <i>call</i>", text=text)["id"]
    unlinked = get(f"/{slot}/unlinked")
    place = unlinked["documents"][0]["places"][0]
    words = {"to": slot, "edit": 1, "start": place["start"], "end": place["end"]}
    lost = (
        "[[Keep <b>ordres</b>#Keep|so]], [[Keep <b>orders</b>#Kept]], [[Nobody]], [[Old <i>x</i>]]"
    )
    post(f"{post('new', title='Old <i>x</i>')['id']}/delete")
    wrong = post("new", title="On links", text=f"# On links\n\nSee {lost} and ![[plan.png]].\n")
    return {
        **said,
        "renamed": renamed,
        "reworded": drafted,
        "unlinked": unlinked,
        "broken": get(f"/{wrong['id']}/broken_links"),
        "mentioned": post(f"{says}/link_mention", **words),
        "mention_changed": post(f"{says}/link_mention", **words),
    }


def designs_of(browser: Browser) -> dict[str, Any]:
    """What is said of designs: one of two versions since its baseline, with ticks and a line of its
    own, that came from an idea and that a project implements; one without; and personal's."""
    at = "/api/levels/acme/designs"

    def post(path: str, **body: Any) -> Any:
        return browser.post(f"/api/levels/acme/{path}", body).json()

    with Session("personal", opened_by="script") as mine:
        theirs = mine.dispatch("docs.new", title="Watermarks", template="system").report["id"]
        mine.dispatch("docs.design_tick", doc=theirs, line=1).raise_for_error()
    idea = post("documents/new", title="Read less", kind="idea", text="Reload <b>less</b>.\n")
    asked = {"template": "data pipeline", "derived_from": idea["id"]}
    made = post("documents/new", title="Orders <b>extract</b>", **asked)
    doc = made["id"]
    on = f"designs/{doc}"
    text = browser.get(f"/api/levels/acme/documents/{doc}").json()["text"]
    post(f"documents/{doc}/save", text=f"{text}\nOne\n", name="agreed <with> the DBA")
    marked = post(f"{on}/baseline", to_version=2)
    post(f"documents/{doc}/save", text=f"{text}\nTwo\n")
    post(f"documents/{doc}/fields", fields={"stage": "designed"})
    ticked = post(f"{on}/tick", line=1)
    said = {
        "made": made,
        "marked": marked,
        "ticked": ticked,
        "again": post(f"{on}/tick", line=1),
        "added": post(f"{on}/lines/add", text="The <b>DBA</b> read it"),
        "secret": post(f"{on}/lines/add", text="password=Hunter2-Zx91!"),
        "no_line": post(f"{on}/tick", line=999),
        "taken": post("documents/new", title="Orders <b>extract</b>", template="system"),
        "personals": post(f"designs/personal%3A{theirs}/tick", line=2),
    }
    post("documents/new", title="Lake layout", template="data model")
    with Session("acme", opened_by="script") as s:
        s.dispatch("storage.create", scope="orders-lake", kind="project").raise_for_error()
        project = {"source": "orders-lake", "source_type": "project"}
        s.dispatch("artifacts.link", **project, type="implements", target=doc).raise_for_error()
    return {
        **said,
        "templates": browser.get(f"{at}/templates").json(),
        "list": browser.get(at).json(),
        "initiatives": browser.get("/api/levels/acme/initiatives/names").json(),
        "counts": browser.get(f"{at}/counts").json(),
        "design": browser.get(f"{at}/{doc}").json(),
        "document": browser.get(f"/api/levels/acme/documents/{doc}").json(),
        "of_personal": browser.get(f"{at}/personal%3A{theirs}").json(),
    }


def starts_of(browser: Browser) -> dict[str, Any]:
    """What is said as a project is started from a design with two open questions."""
    at, text = "/api/levels/acme/", "- [ ] Which <b>schema</b>?\n- [x] Who owns it\n- [ ] UTC?\n"
    given = {"title": "Refunds feed", "text": f"## Open questions\n\n{text}", "template": "api"}
    design = browser.post(f"{at}documents/new", given).json()["id"]
    with Session("personal", opened_by="script") as mine:
        note = mine.dispatch("docs.new", title="What Ana <i>said</i>", text="Of refunds.\n")
        task = mine.dispatch("work.create", title="Ask for a raise")
        its = [one.raise_for_error().report["id"] for one in (note, task)]
    for one in its:
        link = {"type": "references", "target": f"personal:{one}"}
        assert browser.post(f"{at}artifacts/{design}/link", link).status == 200
    before = browser.get(f"{at}designs/{design}").json()

    def start(**given: Any) -> Any:
        return browser.post(f"{at}designs/{design}/start", {"base": before["edit"], **given}).json()

    def stopped() -> Any:
        """The design's page when a kill came before the last step, the context package."""
        kept = toft_home() / "tenants/acme/catalogs/docs.sqlite"
        with closing(sqlite3.connect(kept)) as con:
            was = "UPDATE starts SET state = ?, process = ?"
            with con:
                con.execute(was, ("making", "of a process that is gone"))
            said = browser.get(f"{at}designs/{design}").json()
            with con:
                con.execute(was, ("made", "of a process that is gone"))
        return said

    fields = browser.get(f"{at}commands/docs.start_project").json()["fields"]
    return {
        "kinds": next(one["choices"] for one in fields if one["name"] == "kind"),
        "design": before,
        "document": browser.get(f"{at}documents/{design}").json(),
        "page": browser.get(f"{at}artifacts/{design}").json(),
        "name_taken": start(name="orders-lake"),
        "name_invalid": start(name="Refunds feed"),
        "text_changed": start(base=99),
        "started": start(leave_out=[before["questions"][0]["line"]], bring=[f"personal:{its[0]}"]),
        "started_page": browser.get(f"{at}artifacts/{design}").json(),
        "stopped": stopped(),
    }


def library_of(browser: Browser, folder: Path) -> dict[str, Any]:
    """What is said of library files: one of each kind, one of personal's, one in the trash, and
    one that lost its file; what documents show of them, and what adding more would do."""
    at = "/api/levels/acme"
    folder.mkdir()

    def get(path: str) -> Any:
        return browser.get(f"{at}/{path}").json()

    def post(where: str, **body: Any) -> Any:
        return browser.post(f"{at}/{where}", body).json()

    def sent(name: str, data: bytes, **said: Any) -> Any:
        head = json.dumps({"name": name, **said}).encode()
        reply = browser.ask("POST", f"{at}/library/send", head + b"\n" + data, content_type=SENT)
        return as_kept(reply.json())

    def as_kept(said: Any) -> Any:  # where a file is on disk differs with the computer
        if isinstance(said, dict) and said.get("path"):
            said["path"] = f"/home/me/toft/{Path(said['path']).relative_to(toft_home()).as_posix()}"
        return said

    def page(id_: str) -> Any:
        return as_kept(get(f"library/{quote(id_)}"))

    pdf, png = b"%PDF-1.4\n%%EOF\n", b"\x89PNG\r\n\x1a\n" + bytes(40)
    layout = "".join(f"{at} a column of <b>returns</b>\n" for at in range(1, 61)).encode()
    theirs = folder / "joins.sql"
    theirs.write_bytes(b"MERGE INTO sales.returns;\n")
    with Session("personal", opened_by="script") as mine:
        done = mine.dispatch(
            "docs.library_add", file=str(theirs), title="Merge by key", source="A talk"
        )
        personal = f"personal:{done.raise_for_error().report['id']}"
    web = "https://docs.example.com/number-types"
    made = sent("number-types.pdf", pdf, title="Number <b>types</b>", source=web, tags=["orders"])
    board = sent("whiteboard.png", png, tags=["orders", "lake/meetings"])
    text = sent("returns layout.txt", layout)["id"]
    slides = sent("kick-off.pptx", b"PK\x03\x04" + bytes(9), source="Shown by the DBA team")["id"]
    lost = sent("grants.pdf", pdf + b"\n", title="Grants request")["id"]
    old = sent("old.csv", b"a,b\n1,2\n")["id"]
    shows, names = "![[Number <b>types</b>]]", "[[Number <b>types</b>]]"
    text_of = f"What a column holds: {shows} And ![[grants request]], ![[old.csv]], ![[Nobody]]."
    doc = post("documents/new", title="Number types to the lake", kind="concept", text=text_of)
    post("documents/new", title="Why numbers", text=f"See {names}, then ask.")
    deleted = post(f"library/{old}/delete")
    (toft_home() / page(lost)["path"].removeprefix("/home/me/toft/")).unlink()
    here = folder / "dba answers.pdf"
    here.write_bytes(b"%PDF-1.4\nanswers\n")
    digest = hashlib.sha256(pdf).hexdigest()
    links = [shows, "![[grants request]]", "![[old.csv]]", "![[Nobody]]", "![[whiteboard.png]]"]
    links += ["![[personal:Merge by key]]", "![[kick-off.pptx]]"]
    asked = [
        {"name": "new.xlsx", "bytes": 330_000},
        {"name": "types again.pdf", "bytes": len(pdf), "sha256": digest},
        {"name": "same size.pdf", "bytes": len(pdf)},
        {"name": "old.csv", "bytes": 8, "sha256": hashlib.sha256(b"a,b\n1,2\n").hexdigest()},
        {"name": "board.png", "bytes": 7, "title": "Whiteboard.png"},
        {"name": "night.mp4", "bytes": 3 * 2**29},
        {"name": "archive.zip", "bytes": 2**40},
        {"name": "old.csv", "bytes": 9},  # another one: a document shows the one in the trash
    ]
    said = {
        "added": made,
        "there": sent("again.pdf", pdf),
        "there_trashed": sent("old again.csv", b"a,b\n1,2\n"),
        "taken": sent("b.png", png + b"\n", title="whiteboard.png"),
        "list": get("library"),
        "deleted": deleted,
        "page": {
            "pdf": page(made["id"]),
            "image": page(board["id"]),
            "text": page(text),
            "other": page(slides),
            "missing": page(lost),
            "trashed": page(old),
            "personal": page(personal),
            "none": page(new_id()),
        },
        "artifact": get(f"artifacts/{made['id']}"),
        "text": get(f"library/{text}/text"),
        "plan": post("library/plan", files=asked),
        "looked": post("library/look", path=str(here)),
        "not_there": post("library/look", path="answers.pdf"),
        "shown": post(f"documents/{doc['id']}/shown", links=links),
        "another": sent("other.pdf", b"%PDF-1.4\nother\n", file=lost),
        "given_back": sent("grants.pdf", pdf + b"\n", file=lost),
        "sourced": post(f"library/{slides}/source", source="By mail"),
        "renamed": post(f"library/{made['id']}/rename", to="Number types"),
    }
    said["looked"] |= dict.fromkeys(("path", "source"), "/home/me/dba answers.pdf")
    return said


def in_a_text(browser: Browser) -> dict[str, Any]:
    """What a text shows of the presets that it names, by its links, and the task that a line of
    its checklist became."""
    call = {"operation": "storage.list", "params": {"kind": "folder"}}
    with Session("personal", opened_by="script") as mine:
        mine.dispatch("runs.preset_save", name="nightly", **call).raise_for_error()
    with Session("acme", opened_by="script") as s:
        for name in ("nightly", "count-folders", "old-count"):
            s.dispatch("runs.preset_save", name=name, **call).raise_for_error()
        s.dispatch("runs.preset_run", name="nightly").raise_for_error()
        (old,) = s.read("artifacts.find", name="old-count", exact=True).report["artifacts"]
        s.dispatch("artifacts.set_status", id=old["id"], status="archived").raise_for_error()
    links = ["![[preset:nightly]]", "![[preset:count-folders]]", "![[personal:preset:nightly]]"]
    links += ["![[personal:folders]]", "![[preset:old-count]]", "![[preset:nobody]]"]
    at = "/api/levels/acme/documents"
    line = "- [ ] Count the folders 2031-01-10"  # a day of its own: `fri` is another each week
    text = "\n".join([line, *links])
    its = f"{at}/{browser.post(f'{at}/new', {'title': 'Every night', 'text': text}).json()['id']}"
    return {
        "shown": browser.post(f"{its}/shown", {"links": links}).json(),
        "task_made": browser.post(f"{its}/make_task", {"line": 1, "says": line}).json(),
    }


def storage_of(browser: Browser) -> dict[str, Any]:
    """What is said of the level's storage: a lake whose lake.toml is out of step, a scope whose
    folder is gone, a temp scope that could not be removed, and folders with a file each."""
    at = "/api/levels/acme/storage"
    files = toft_home() / "tenants" / "acme" / "files"

    def get(path: str) -> Any:
        return browser.get(f"{at}/{path}").json()

    def artifact_of(name: str) -> Any:
        found = browser.get(f"/api/levels/acme/artifacts?status=all&name={name}&exact=true").json()
        return browser.get(f"/api/levels/acme/artifacts/{found['artifacts'][0]['id']}").json()

    get("scopes")  # its session is open: one that opens later removes a temp scope of nobody's
    with Session("acme", record=False) as s:
        s.dispatch("storage.create", scope="erp", kind="lake").raise_for_error()
        s.dispatch("storage.trash", scope="old").raise_for_error()
    (files / "erp" / "lake.toml").write_text('alias = "other"\n', encoding="utf-8", newline="\n")
    (files / "kept").rmdir()
    (files / "sales" / "2026" / "q3").mkdir(parents=True)
    (files / "sales" / "orders.csv").write_bytes(b"id\n1\n")
    (files / "sales" / "<img src=x onerror=alert(1)>.csv".translate(ON_WINDOWS)).write_bytes(b"x")
    insert_temp_row(toft_home(), "../outside", None)
    insert_temp_row(toft_home(), "copy-01k", None)
    with StorageCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as catalog:
        catalog.discard_failed("../outside", BAD_NAME)
    browser.post(f"{at}/sizes")
    scopes = until(lambda: None if (said := get("scopes"))["left"] else said)
    browser.post(f"{at}/doctor", {"once": "d1"})
    look = until(lambda: None if (said := get("doctor"))["look"]["going"] else said)
    look["look"]["doctors"] = [  # the others say what this machine has
        d for d in look["look"]["doctors"] if d["operation"] in ("artifacts.doctor", DOCTORED)
    ]
    return {
        "scopes": scopes,
        "scope": {name: get(f"scopes/{quote(name, safe='')}")
                  for name in ("sales", "erp", "personal:snippets", "../outside")},
        "files": {"top": get("scopes/sales/files"), "empty": get("scopes/sales/files?dir=2026/q3"),
                  "gone": get("scopes/kept/files")},
        "used": get("used"),
        "trashed": artifact_of("old"),
        "doctor": look,
        "no_look": browser.get("/api/levels/personal/storage/doctor").json(),
        **backups_of(browser),
    }  # fmt: skip


def queries_of(folder: Path) -> dict[str, Any]:
    """What is said of saved queries and of the rows they give: over sessions whose runtime calls
    run in this process, in a tenant of its own."""
    at = "/api/levels/shop"
    path = folder / "orders.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE orders (id INTEGER, region TEXT, note TEXT, amount REAL)")
        rows = [(2**53 + i, "EU", None if i % 2 else "", i / 4) for i in range(60)]
        db.executemany("INSERT INTO orders VALUES (?, ?, ?, ?)", rows)
        db.execute("UPDATE orders SET note = ? WHERE id = ?", ("<b>x</b> " * 60, 2**53 + 1))

    def session(level: str, environment: str | None = None) -> Session:
        return inline_session(level, environment=environment)

    def save(name: str, sql: str, after: int, **more: Any) -> Any:
        body = {"sql": sql, "engine": "sqlite", "after": after, **more}
        return browser.post(f"{at}/query/{name}/save", body).json()

    first = "SELECT id, region, note\nFROM orders\nWHERE region = :region\nORDER BY id\n"
    second = first.replace("note\n", "note, amount\n")
    with session("personal") as mine:
        mine.dispatch("query.save", name="days", sql="SELECT 1 AS day", engine="sqlite")
    with session("shop") as s:
        add_profile(s, "app", "sqlite", settings={"path": str(path)})
        add_profile(s, "app-prod", "sqlite", settings={"path": str(path)}, environment="prod")
    with over_own_sessions(session, open_in=session) as browser:

        def get(path: str) -> Any:
            return browser.get(f"{at}/{path}").json()

        def rows(**given: Any) -> Any:
            bind = {"name": "region", "kind": "text", "value": "EU"}
            body = {"profile": "app", "size": 50, "binds": [bind], **given}
            return browser.post(f"{at}/query/orders/rows", body).json()

        def read(cursor: str, *states: str, have: int = 0) -> Any:
            def now() -> Any:
                return get(f"cursors/{cursor}?have={have}")

            said = until(lambda: found if (found := now())["state"] in states else None)
            if said["batch"] is not None:
                said["batch"]["rows"] = said["batch"]["rows"][:3]
            return said

        def all_saved() -> Any:
            """How a call that writes every row to a file ended."""
            with session("shop") as s:
                s.dispatch("storage.create", scope="out", kind="folder").raise_for_error()
            params = {"profile": "app", "sql": second, "binds": '{"region": "EU"}',
                      "to_scope": "out", "to_name": "orders.csv", "format": "csv"}  # fmt: skip
            body = {"params": params, "once": "s1"}
            begun = browser.post(f"{at}/commands/db.download/start", body).json()["started"]
            now = until(lambda: said if (said := get(f"started/{begun}"))["ended"] else None)
            del now["report"]["effects"]  # they say where the test's own folder is
            return now

        saved = save("orders", first, 0, description="Orders of one region.")
        with session("shop") as s:
            s.dispatch("artifacts.tag", id=saved["id"], tags=["orders", "sales"]).raise_for_error()
            s.dispatch("query.save", name="other", sql="SELECT 1 AS one", engine="postgres")
        again = save("orders", second, 1)
        # before anything is typed: `typed_in` leaves drafts behind it
        plain = {name: get(f"query/{name}") for name in ("orders", "other", "personal:days")}
        library = get("queries")
        begun = rows(once="1")
        opened = read(begun["started"], "open")
        browser.post(f"{at}/cursors/{begun['started']}/next", {"after": 1})
        return {
            "library": library,
            "searched": get("queries?text=amount"),
            "last": get("queries/last"),
            "query": plain,
            "earlier": get("query/orders?rev=1"),
            "diff": get("query/orders/diff?a=1&b=2"),
            "compared": browser.post(
                f"{at}/query/orders/compare", {"rev": 2, "sql": second + "LIMIT 5\n"}
            ).json(),
            "saved": again,
            "conflict": save("orders", "SELECT 3 AS three", 1),
            "begun": begun,
            "asks": rows(once="2", profile="app-prod"),
            "wrong": rows(once="3", binds=[{"name": "region", "kind": "number", "value": "x"}]),
            "rows": {
                "opened": opened,
                "done": read(begun["started"], "ended", have=1),
                "failed": read(rows(once="4", sql="DELETE FROM orders")["started"], "ended"),
            },
            "cells": browser.post(
                f"{at}/cursors/{begun['started']}/cells", {"cells": [[1, 1, 2]]}
            ).json(),
            "typed": typed_in(browser, at, saved["id"], second),
            "save_form": get("commands/db.download"),
            "all_saved": all_saved(),
            "over_lakes": over_lakes(session("shop"), browser, at),
        }


def over_lakes(own: Session, browser: Browser, at: str) -> dict[str, Any]:
    """What is said of a saved query over the level's lakes: itself, its rows, and who reads the
    table that it reads."""
    with own as s:
        s.dispatch("storage.create", scope="sales", kind="lake").raise_for_error()
        orders = pa.table({"id": [1, 2], "region": ["EU", "US"]})
        s.dispatch("dataset.write", orders, table="sales.orders").raise_for_error()
        sql = "SELECT id FROM sales.orders WHERE region = $region\n"
        s.dispatch("query.save", name="of_a_region", sql=sql, engine="lakes").raise_for_error()
    binds = [{"name": "region", "kind": "text", "value": "US"}]
    body = {"profile": None, "size": 50, "binds": binds, "once": "l1"}
    begun = browser.post(f"{at}/query/of_a_region/rows", body).json()
    look = f"{at}/cursors/{begun['started']}?have=0"

    def ended() -> Any:
        return found if (found := browser.get(look).json())["state"] == "ended" else None

    return {
        "query": browser.get(f"{at}/query/of_a_region").json(),
        "rows": until(ended),
        "uses": browser.get(f"{at}/pipelines/uses?table=sales.orders").json(),
        "save_form": browser.get(f"{at}/commands/dataset.download").json(),
    }


def typed_in(browser: Browser, at: str, query: str, saved: str) -> dict[str, Any]:
    """What is said of what was typed and not saved: for `query`, whose saved text is `saved`, and
    for a new one."""

    def draft(of: str, **given: Any) -> Any:
        return browser.post(f"{at}/queries/{of}/draft", {"writer": "a", **given}).json()

    def typed(of: str) -> Any:
        return browser.get(f"{at}/queries/{of}/typed").json()

    none = typed(query)
    more = {"after": 2, "rev": 2}
    drafted = draft(query, sql=saved + "LIMIT 5\n", base=0, number=1, **more)
    login = f"postgres://scott:{PLANTED}@db7/sales"
    kinds = {"profile": "app-prod", "size": 50, "kinds": {"region": "text", "day": "date"}}
    said = {
        "none": none,
        "drafted": drafted,
        "late": draft(query, sql="SELECT 0", base=0, number=1, **more),
        "stale": draft(query, sql="SELECT 5 AS five", base=0, number=1, writer="b", **more),
        "remembered": browser.post(f"{at}/queries/{query}/remember", kinds).json(),
        "some": typed(query),
        "drafted_new": draft("new", sql="SELECT 1", name="days", engine="oracle", number=1),
        "new": typed("new"),
        "query": browser.get(f"{at}/query/orders").json(),
        "library": browser.get(f"{at}/queries").json(),
        "secret": draft(query, sql=f"SELECT 'password={PLANTED}'", number=2, **more),
        "partly": draft(query, sql=saved + f"LIMIT 5\n-- {login}\n", number=3, **more),
        "same": draft(query, sql=saved, number=4, **more),
    }
    return said


def scratch_of(folder: Path) -> dict[str, Any]:
    """What is said on the Scratch page: over sessions whose runtime calls run in this process, in
    a tenant of its own, where the time stands still."""
    at = "/api/levels/yard"
    folder.mkdir()
    path = folder / "orders.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE orders (id INTEGER, region TEXT)")
        db.executemany("INSERT INTO orders VALUES (?, 'EU')", [(n,) for n in range(60)])

    def session(level: str, environment: str | None = None) -> Session:
        return inline_session(level, environment=environment)

    with session("yard") as s:
        for name, where in (("erp", "dev"), ("erp-prod", "prod")):
            add_profile(s, name, "sqlite", settings={"path": str(path)}, environment=where)
        s.dispatch("storage.create", scope="yard", kind="lake").raise_for_error()
        rows_of = pa.table({"id": [1], "moved_at": [datetime(2026, 12, 1, tzinfo=UTC)]})
        lake = toft_home() / "tenants" / "yard" / "files" / "yard"
        write_deltalake(str(lake / "moves"), rows_of)
    with over_own_sessions(session, open_in=session) as browser:
        browser.console.yeses = Yeses(lambda: 0.0, lambda: 0.0)

        def get(path: str) -> Any:
            return browser.get(f"{at}/{path}").json()

        def rows(sql: str, profile: str | None, **more: Any) -> Any:
            body = {"profile": profile, "sql": sql, "size": 50, "binds": [], "once": new_id()}
            return browser.post(f"{at}/scratch/rows", {**body, **more}).json()

        def closed(begun: Any) -> Any:
            def now() -> Any:
                return get(f"cursors/{begun['started']}?have=0")

            return until(lambda: found if (found := now())["state"] == "ended" else None)

        def opened(begun: Any) -> Any:
            """`begun`, once its rows are open: its run then began before that of the next call."""
            look = f"cursors/{begun['started']}?have=0"
            until(lambda: begun if get(look)["state"] == "open" else None)
            return begun

        count = "select count(*) as n\nfrom orders"
        closed(rows("select 'x' as a -- password=" + PLANTED, "erp"))
        asks = rows(count, "erp-prod")
        yes = asks["yes"]["id"]
        open_ = rows(count, "erp-prod", yes=yes, said=True)
        closed(open_)
        said = {
            "page": get("scratch"),
            "held": browser.post(f"{at}/scratch", {"yes": yes, "profile": "erp-prod"}).json(),
            "binds": browser.post(
                f"{at}/scratch/binds", {"profile": "erp", "sql": "select :day as day"}
            ).json(),
            "asks": asks,
            "open": open_,
            "begun": opened(rows("select id from orders", "erp")),
            "change": rows("select 1;\ndelete from orders", "erp-prod"),
            "lakes_change": closed(rows("delete from sales.orders", None)),
            "ran": get("scratch/ran"),
            "names": get("scratch/names") | {"mark": "MARK"},
        }
        return json.loads(json.dumps(said).replace(yes, "YES"))


def _cancelled(_: Session) -> None:
    """What the executor says to a call whose job was cancelled; test_names_job.py cancels one."""
    message = "the job db.load_names was cancelled while it ran (toft runs cancel)"
    raise HandlerError(ErrorCategory.CONFLICT, "JOB_CANCELLED", message, "Run it again.")


def kept_names(folder: Path) -> dict[str, Any]:
    """What is said of the names that a tenant keeps of a profile's tables: over sessions whose
    runtime calls run in this process, in a tenant of its own."""
    at = "/api/levels/loft"
    folder.mkdir()
    path = folder / "orders.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE orders (id INTEGER, region TEXT)")
        db.execute("CREATE TABLE customers (id INTEGER)")
        db.execute("CREATE VIEW open_orders AS SELECT id FROM orders")

    def session(level: str, environment: str | None = None) -> Session:
        return inline_session(level, environment=environment)

    with session("loft") as s:
        for name, where in (("erp", "dev"), ("erp-prod", "prod")):
            add_profile(s, name, "sqlite", settings={"path": str(path)}, environment=where)
    with over_own_sessions(session, open_in=session) as browser:

        def get(path: str) -> Any:
            return browser.get(f"{at}/{path}").json()

        def post(path: str, **given: Any) -> Any:
            return browser.post(f"{at}/names/{path}", given).json()

        def ended(begun: Any) -> Any:
            look = f"started/{begun['started']}"
            return until(lambda: now if (now := get(look))["ended"] else None)

        def meanwhile(does: Callable[[Session], None]) -> Any:
            """How a load ends when `does` happens while it reads."""
            write = db_names.write_progress

            def told(request: Any, progress: Any) -> None:
                write(request, progress)
                with session("loft") as other:
                    does(other)

            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(db_names, "write_progress", told)
                return ended(post("erp/load", once=new_id()))

        none = get("names/erp")
        begun = post("erp/load", once="a")
        done = ended(begun)
        tables = get("names/erp")
        of = next(one["number"] for one in tables["tables"] if one["name"] == "orders")
        ended(post("erp/columns", table=of, once="b"))
        asks = post("erp-prod/load", once="c")
        said = {
            "none": none,
            "begun": begun,
            "done": done,
            "tables": tables,
            "columns": get("names/erp"),
            "read": post("erp/columns", table=of, once="d"),
            "asks": asks,
            "cancelled": meanwhile(_cancelled),
            "forgotten": post("erp/forget"),
        }
        ended(post("erp/load", once="e"))
        said["late"] = meanwhile(lambda other: ok(other.dispatch("db.forget_names", profile="erp")))
        said["changed"] = post("erp/columns", table=of, once="f")
        return json.loads(json.dumps(said).replace(asks["yes"]["id"], "YES"))


def lakes_of() -> dict[str, Any]:
    """What is said of lakes and their tables, one for each way that a table can be trusted: over
    sessions whose runtime calls run in this process, in a tenant of its own."""
    at = "/api/levels/harbor/lakes"
    unique = [{"type": "unique", "columns": ["id"], "name": "one row an order"}]

    def session(level: str, environment: str | None = None) -> Session:
        return inline_session(level, environment=environment)

    def rows(*ids: int) -> pa.Table:
        status = [None if i % 3 else "open" for i in ids]
        return pa.table({"id": list(ids), "status": pa.array(status, pa.string())})

    with session("personal") as mine:
        mine.dispatch("storage.create", scope="mine", kind="lake").raise_for_error()
        mine.dispatch("dataset.write", rows(1), table="mine.budget").raise_for_error()
    with session("harbor") as s:
        for scope, more in (
            ("sales", {"classification": "confidential", "purpose": "What the reports read."}),
            ("spare", {}),
        ):
            made = s.dispatch("storage.create", scope=scope, kind="lake", **more)
            made.raise_for_error()
        folder = Path(s.dispatch("storage.path", scope="sales").report["path"])
        for name in ("orders", "customers", "returns", "checked", "loose", "odd"):
            s.dispatch("dataset.write", rows(1, 2, 3), table=f"sales.{name}").raise_for_error()
        for name in ("orders", "customers", "returns"):
            s.dispatch("dataset.contract", table=f"sales.{name}", rules=unique).raise_for_error()
        note = "The web shop's <b>orders</b>. One row an order."
        s.dispatch("dataset.annotate", table="sales.orders", note=note).raise_for_error()
        s.dispatch("dataset.write", rows(4), table="sales.orders").raise_for_error()
        refused = s.dispatch("dataset.write", rows(1), table="sales.customers")
        assert [error.code for error in refused.errors] == ["CONTRACT_FAILED"]
        write_deltalake(str(folder / "odd"), rows(9), mode="append")
        orders = s.read("dataset.show", table="sales.orders").report["artifact_id"]
        design = s.dispatch("storage.create", scope="reports", kind="folder").artifacts[0]
        s.dispatch("artifacts.link", source=design, type="depends_on", target=orders)
    with over_own_sessions(session, open_in=session) as browser:

        def get(path: str = "") -> Any:
            return browser.get(f"{at}{path}").json()

        def post(path: str, **body: Any) -> Any:
            return browser.post(f"{at}{path}", body).json()

        def one(name: str, path: str = "") -> Any:
            said = get(f"/table/{name}{path}")
            return {**said, "bytes": 2048} if "bytes" in said else said

        def answered(begun: Any, where: str = "lakes/answer") -> Any:
            address = f"/api/levels/harbor/{where}/{begun['started']}"
            return until(lambda: now if (now := browser.get(address).json())["ended"] else None)

        def contract(name: str, once: str, **body: Any) -> Any:
            begun = post(f"/table/{name}/contract", replaces="", once=once, **body)
            return answered(begun, "started")

        def broken() -> Any:
            """The runs of a write and of a check that rows broke a rule of, and the check again."""
            runs = "/api/levels/harbor/runs"
            found = f"{runs}/{checked['run_id']}"
            again = browser.post(f"{found}/rerun", {"params": {}, "once": "a1"}).json()
            return {
                "refused": browser.get(f"{runs}/{refused.run_id}").json(),
                "check": browser.get(found).json(),
                "form": browser.get(f"{found}/rerun").json(),
                "again": answered(again, "started"),
            }

        def all_saved(once: str, **more: str) -> Any:
            """How a call that writes every row of a table to a file ended."""
            params = {"table": "sales.orders", "to_scope": "reports", "to_name": "orders.csv",
                      "format": "csv", **more}  # fmt: skip
            start = "/api/levels/harbor/commands/dataset.download/start"
            begun = browser.post(start, {"params": params, "once": once}).json()
            return answered(begun, "started")

        wants = [{"type": "accepted_values", "column": "status", "values": ["open"]}]
        contract("sales.checked", "1", rules=json.dumps([*unique, *wants, {"type": "row_count",
                 "max": 2, "level": "warn"}]))  # fmt: skip
        checked = answered(post("/table/sales.checked/job/check", once="2", of=""))
        listed = get()
        names = [table["table"] for lake in listed["lakes"] for table in lake["tables"]]
        facts = post("/facts", tables=names, marks=[""] * len(names))
        while left := facts["left"]:  # on a busy computer one answer has no time for all of them
            more = post("/facts", tables=left, marks=[""] * len(left))
            facts = {**more, "tables": facts["tables"] + more["tables"]}
        for fact in facts["tables"]:
            fact["bytes"] = 2048
        return {
            "list": listed,
            "facts": facts,
            "last": get("/last"),
            "count": get("/count"),
            "table": {name: one(name) for name in names},
            "history": one("sales.orders", "/history?limit=1"),
            "rule_query": one(
                "sales.checked", "/rule?place=2&version=0&checked_as=" + checked["checked_as"]
            ),
            "links": one("sales.orders", f"/links?artifact={orders}"),
            "gone": one("sales.gone"),
            "noted": post("/table/sales.loose/note", note="What nobody asked for.", was=""),
            "note_conflict": post("/table/sales.orders/note", note="Mine", was=""),
            "begun": post("/table/sales.orders/job/summary", once="3", of=""),
            "summary": answered(post("/table/sales.orders/job/summary", once="3", of="")),
            "checked": checked,
            "contract_form": browser.get("/api/levels/harbor/commands/dataset.contract").json(),
            "save_form": browser.get("/api/levels/harbor/commands/dataset.download").json(),
            "not_saved": all_saved("s1"),
            "all_saved": all_saved("s2", allow_classification="confidential"),
            "set": contract("sales.loose", "4", rules=json.dumps(unique)),
            "refused": contract("sales.odd", "5", rules='[{"type": "uniqe", "columns": ["id"]}]'),
            "broken": broken(),
        }


def tasks_of(browser: Browser) -> dict[str, Any]:
    """What is said of tasks: one that is late and waits, one that repeats and is done, so its
    next one is there, one with subtasks that is linked, one of personal's, and a dry run. Each
    date is long over or far ahead, so what is said of it is the same tomorrow."""
    at = "/api/levels/acme/tasks"

    def get(path: str = "") -> Any:
        return browser.get(f"{at}{path}").json()

    def post(path: str, **body: Any) -> Any:
        return browser.post(f"{at}{path}", body).json()

    def made(title: str, **more: Any) -> str:
        return post("/create", title=title, **more)["id"]

    late = made("Reply about <b>retention</b>", due="2026-12-01", priority="high")
    waits = post("/status", status="waiting", tasks=[late], waiting_for="the DBA team")
    patch = made(
        "Patch the runtimes", due="2031-01-06", repeat="weekly", description="All of them."
    )
    parent = made("Compare the engines", due="2031-02-03", priority="low")
    first = made("Write the queries", parent=parent, due="2031-01-20")
    made("Run them", parent=parent)
    post("/status", status="done", tasks=[first])
    with Session("acme", opened_by="script") as s:
        sales = s.dispatch("artifacts.find", text="sales").report["artifacts"][0]["id"]
        s.dispatch("artifacts.link", source=parent, type="references", target=sales)
    dry = post("/status", status="done", tasks=[patch, first], dry_run=True)
    done = post("/status", status="done", tasks=[patch])
    with Session("personal", opened_by="script") as mine:
        gift = mine.dispatch("work.create", title="Buy a gift", due="2031-12-20").report["id"]
        mine.dispatch("work.create", title="Wrap it", parent=gift).raise_for_error()
        wrap = mine.dispatch("work.show", task="Wrap it").report["id"]
    return {
        "found": get(),
        "counts": get("/counts"),
        "page": {name: get(f"/{task}") for name, task in (
            ("waiting", late), ("repeats_and_is_done", patch), ("with_subtasks", parent),
            ("subtask", first), ("personal", f"personal:{gift}"),
            ("personal_subtask", f"personal:{wrap}"),
        )},
        "waits": waits,
        "dry": dry,
        "done": done,
        "renamed": post(f"/{parent}/update", title="Compare both engines"),
        "refused": post(f"/{parent}/update", due="fryday"),
    }  # fmt: skip


def drafts_of(browser: Browser) -> dict[str, Any]:
    """What is said of what is typed in a form and is not saved: kept, without a line that holds a
    password, late, one of elsewhere, and thrown away."""
    at = "/api/levels/acme/drafts/work.create"

    def post(number: int, writer: str = "a", at: str = f"{at}/draft", **body: Any) -> Any:
        return browser.post(at, {"writer": writer, "number": number, **body}).json()

    one = {"title": "Call the bank", "due": "fryday"}
    secret = {"title": "Call", "description": "Ask Ana\npassword=hunter2-x9Q"}
    said = {
        "none": browser.get(f"{at}/typed").json(),
        "kept": post(2, texts=one, base=0),
        "typed": browser.get(f"{at}/typed").json(),
        "late": post(1, texts={"title": "Call"}),
        "stale": post(1, "b", texts={"title": "Write"}, base=0),
        "partly": post(3, texts=secret),
        "left": post(4, at=f"{at}/left", texts=one),
        "dropped": post(5),
    }
    return {**said, "after": browser.get(f"{at}/typed").json()}


def new_task_of(browser: Browser) -> dict[str, Any]:
    """The form of a new task, and what it is told of a day that is none."""
    at, name = "/api/levels/acme", "work.create"
    asked = {"params": {"title": "Call the bank", "due": "fryday"}, "once": "a-day-that-is-none"}
    begun = browser.post(f"{at}/commands/{name}/start", asked).json()
    return {
        "form": browser.get(f"{at}/commands/{name}").json(),
        "refused": until(
            lambda: s if (s := browser.get(f"{at}/started/{begun['started']}").json())["ended"]
            else None
        ),
    }  # fmt: skip


def many_of(browser: Browser) -> dict[str, Any]:
    """What is said of a line that is typed, of the task it makes, and of a change to many tasks:
    one that would be made, one that is, with a task that repeats and one that is over, and one of
    tasks that changed meanwhile."""

    def post(path: str, **body: Any) -> Any:
        return browser.post(f"/api/levels/acme/tasks/{path}", body).json()

    line = "Time a full load 2031-01-24 !high #oracle"
    added = post("add", line=line)
    weekly = post("create", title="Look at the alerts", due="2031-01-06", repeat="weekly")["id"]
    over = post("create", title="Order the disks")["id"]
    post("status", status="done", tasks=[over])
    all_ = [added["id"], weekly, over]
    listed = browser.get("/api/levels/acme/tasks").json()["tasks"]
    seen = {one["id"]: one["edit"] for one in listed if one["id"] in all_}
    day = {"due": "2031-01-28", "tasks": all_, "seen": seen}
    return {
        "read": post("line", line=line),
        "kept": post("line", line=line, keep=["2031-01-24"]),
        "added": added,
        "dry": post("due", **day, dry_run=True),
        "day": post("due", **day),
        "changed": post("due", **day | {"due": "2031-01-30"}),
        "priority": post("priority", priority="low", tasks=all_),
    }


def inbox_of(browser: Browser) -> dict[str, Any]:
    """What is said of captures: one of each kind as it is made, what waits, with what is suggested
    for each and one that nothing is, and what filing, deleting and a refusal say."""
    at = "/api/levels/acme/inbox"

    def post(path: str, **body: Any) -> Any:
        return browser.post(f"{at}/{path}", body).json()

    empty = browser.get(at).json()
    made = {
        "note": post("capture", text="Sales load <b>failed</b> with ORA-01555\nTwice.\n"),
        "task": post("capture", text="Ask the DBA 2031-01-24 !high #oracle", kind="task"),
        "idea": post("capture", text="What if the load ran by SCN", kind="idea"),
        "link": post("capture", text="https://docs.example.com/slots"),
        "log": post("capture", text="Restarted the slot", kind="log"),
    }
    day = made["log"]["day"]
    made["log"] = json.loads(json.dumps(made["log"]).replace(day, "2026-12-22"))
    head = json.dumps({"name": "2026-12-22 14.00.png", "text": "The plan"}).encode()
    png = b"\x89PNG\r\n\x1a\n" + b"captured"
    made["file"] = browser.ask("POST", f"{at}/file", head + b"\n" + png, content_type=SENT).json()
    post("capture", text="The DBA team sits on floor 3")
    found = browser.get(at).json()
    ids = [one["id"] for one in found["captures"]]
    return {
        "empty": empty,
        "made": made,
        "found": found,
        "dry": post("sort", captures=ids, suggested=True, dry_run=True),
        "sorted": post("sort", captures=ids, suggested=True),
        "deleted": post("delete", captures=ids[:1]),
        "refused": post("capture", text="password=hunter2-hunter2"),
        "counts": browser.get(f"{at}/counts").json(),
    }


def templates_of(browser: Browser) -> dict[str, Any]:
    """What is said of templates: the built-in ones, one of the tenant's own with a field and two
    versions, two of personal's own (one that the tenant has another in place of, and one that is
    copied), and what a save, the way back and each refusal say."""

    def ask(path: str, body: dict[str, Any] | None = None, level: str = "acme") -> Any:
        at = f"/api/levels/{level}/templates{path}"
        return (browser.get(at) if body is None else browser.post(at, body)).json()

    builtin = {"list": ask(""), "page": ask("/decision")}
    why = "# {{title}}\n\n<b>{{date}}</b>, for {{initiative}}\n\n## Why\n\n## What then\n"
    for name in ("decision", "runbook"):
        ask(f"/{name}/save", {"text": f"# {{{{title}}}}\n\n## Of {name}\n"}, "personal")
    fields = {"fields": {"outcome": "kept|dropped"}, "field_help": {"outcome": "How it ended"}}
    first = ask("/decision/save", {"text": why, "after": 0, **fields})
    saved = ask("/decision/save", {"text": f"{why}\n## Later\n", "after": 1})
    theirs = ask("/personal%3Arunbook")
    copy = browser.post("/api/levels/acme/use", {"of": theirs["id"]}).json()
    said = {
        "builtin": builtin,
        "first": first,
        "saved": saved,
        "same": ask("/decision/save", {"after": 2}),
        "list": ask(""),
        "personal": ask("", level="personal"),
        "counts": ask("/counts"),
        "page": ask("/decision"),
        "earlier": ask("/decision?from_version=1"),
        "theirs": theirs,
        "copied": ask("/runbook"),
        "copied_from": ask("/personal%3Arunbook"),
        "copy": copy,
        "versions": ask("/decision/versions"),
        "unknown": ask("/decision/save", {"text": "# {{titel}}\n"}),
        "unnamed": ask("/decision/save", {"text": "## Why\n\n##\n"}),
        "changed": ask("/decision/save", {"text": "## Mine\n", "after": 1}),
        "warned": ask("/daily-log/save", {"text": "## Plan\n"}),
    }
    return said | {"reset": ask("/decision/reset", {"after": 2})}


def review_of() -> dict[str, Any]:
    """What is said of a Review queue that has something in each of its lists, and of one that has
    nothing; and what each of its changes and a refusal say."""
    make_tenants("queue")
    at = "/api/levels/queue"
    with over_own_sessions(selected="queue") as browser:

        def post(path: str, **body: Any) -> Any:
            return browser.post(f"{at}/{path}", body).json()

        empty = browser.get(f"{at}/review-queue").json()
        post("inbox/capture", text="Sales load <b>failed</b> with ORA-01555")
        who = "- [ ] Who <b>owns</b> it?\n  Ask Bo.\n"
        text = f"# Lake\n\n## Open questions\n\n{who}- [ ] Until when?\n- [x] Where?\n"
        asks = post("documents/new", title="Lake", kind="decision", text=text)
        ages = {"How rates are loaded": 99, "Lanes": 200}
        old = [post("documents/new", title=title, kind="runbook")["id"] for title in ages]
        path = toft_home() / "tenants/queue/catalogs/artifacts.sqlite"
        post(f"artifacts/{asks['id']}/link", type="relates_to", target=old[0])
        with closing(sqlite3.connect(path)) as con, con:
            for id_, days in zip(old, ages.values(), strict=True):
                then = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="milliseconds")
                con.execute("UPDATE artifacts SET updated_at = ? WHERE id = ?", (then, id_))
        found = browser.get(f"{at}/review-queue").json()
        (one,) = found["questions"]
        key = one["questions"][0]["key"]
        right = post("review-queue/still-right", thing=old[0])
        return {
            "empty": empty,
            "found": found,
            "counts": browser.get(f"{at}/review-queue/counts").json(),
            "right": right | {"again": "2027-03-22"},
            "ticked": post("review-queue/tick", doc=asks["id"], key=key),
            "refused": post("review-queue/tick", doc=asks["id"], key=key),
        }


def initiatives_of(browser: Browser) -> dict[str, Any]:
    """What is said of initiatives: one with a task, a document, a project, a query and a run, one
    that is paused, one that is archived and one of personal's, and each change of one."""
    at = "/api/levels/acme"

    def get(path: str) -> Any:
        return browser.get(f"{at}/{path}").json()

    def post(path: str, **body: Any) -> Any:
        return browser.post(f"{at}/{path}", body).json()

    with Session("personal", opened_by="script") as mine:
        ours = mine.dispatch(
            "work.initiative_create",
            name="Learn Rust",
            goal="Read one book of it.",
            start="2026-12-01",
        ).report["id"]
    with Session("acme", opened_by="script") as s:

        def made(name: str, goal: str, **more: Any) -> str:
            more = {"start": "2026-12-01", "name": name, "goal": goal, **more}
            return s.dispatch("work.initiative_create", **more).report["id"]

        moving = made("Move <b>billing</b>", "Every invoice comes from ORA7.")
        audit = made("Audit", "The auditors find what they ask for.", end="2031-03-31")
        put_off = made("New warehouse", "Its racks are counted by scanners.")
        paused = s.dispatch("work.initiative_set_status", initiative=audit, status="paused")
        gone = s.dispatch("artifacts.set_status", id=put_off, status="archived")
        for each in (paused, gone):
            each.raise_for_error()
        design = s.dispatch("docs.new", title="Billing on ORA7", kind="design").report["id"]
        query = s.dispatch("query.save", name="invoices", sql="SELECT 1", engine="sqlite")
        things = [design, query.report["id"], f"run:{query.run_id}"]
        s.dispatch("work.initiative_link", initiative=moving, things=things).raise_for_error()
    task = post("tasks/create", title="Copy the invoices", due="2031-01-06", initiative=moving)
    waits = post("tasks/create", title="Ask for the keys", initiative=moving)["id"]
    post("tasks/status", status="waiting", tasks=[waits], waiting_for="Ana")
    done = post("tasks/create", title="Count them", initiative=moving)["id"]
    post("tasks/status", status="done", tasks=[done])
    return {
        "found": get("initiatives"),
        "with_archived": get("initiatives?archived=true"),
        "counts": get("initiatives/counts"),
        "page": {name: get(f"initiatives/{one}") for name, one in (
            ("moving", moving), ("paused", audit), ("archived", put_off),
            ("personal", f"personal:{ours}"),
        )},
        "form": {what: get(f"commands/work.initiative_{what}") for what in ("create", "update")},
        "of_a_task": get(f"initiatives/of/{task['id']}"),
        "ended": post(f"initiatives/{moving}/status", status="done"),
        "linked": post(f"initiatives/{audit}/link", things=[task["id"]], instead=True),
        "unlinked": post(f"initiatives/{audit}/unlink", things=[task["id"]]),
        "refused": post(f"initiatives/{moving}/link", things=[audit]),
    }  # fmt: skip


def pipelines_of() -> dict[str, Any]:
    """What is said of pipelines: one whose last run a check stopped after a write, one that went
    well with a warning before a table it reads was written again, one that never ran, one that
    can't be read, and personal's; in a tenant of its own, whose runs are made in this process."""
    at = "/api/levels/quarry/pipelines"

    def session(level: str, environment: str | None = None) -> Session:
        return inline_session(level, environment=environment)

    def step(id_: str, op: str, inputs: list[str], **args: Any) -> dict[str, Any]:
        return {"id": id_, "op": op, "inputs": inputs, "args": args}

    def save(s: Session, name: str, *steps: dict[str, Any], **more: Any) -> None:
        document = {"schema_version": 1, "name": name, "vars": {}, "steps": [*steps], **more}
        s.dispatch("pipeline.save", document=document).raise_for_error()

    rows = pa.table({"id": [1, 2, 3], "status": ["open", None, "open"], "region": ["n", "s", "s"]})
    orders = step("orders", "lake", [], table="sales.orders")
    late = {"type": "not_null", "column": "status", "level": "warn"}
    with session("personal") as mine:
        mine.dispatch("storage.create", scope="diary", kind="lake").raise_for_error()
        mine.dispatch("dataset.write", rows, table="diary.days").raise_for_error()
        save(mine, "year", step("days", "lake", [], table="diary.days"),
             step("kept", "write", ["days"], table="diary.year"))  # fmt: skip
        mine.dispatch("pipeline.run", name="year").raise_for_error()
    with session("quarry") as s:
        s.dispatch("storage.create", scope="sales", kind="lake").raise_for_error()
        s.dispatch("dataset.write", rows, table="sales.orders").raise_for_error()
        kept = step("big", "filter", ["orders"], expr="id >= :low")
        told = {"description": "The web shop's <b>orders</b>, by region.", "vars": {"low": 1}}
        save(
            s, "by_region", orders, kept, step("store", "write", ["big"], table="sales.big"), **told
        )
        s.dispatch("pipeline.run", name="by_region").raise_for_error()
        count = "select region, count(*) as orders\nfrom big group by region order by region"
        save(
            s, "by_region", orders, kept, step("sane", "check", ["big"], rules=[late]),
            step("regions", "sql", ["sane"], query=count.replace("big", "sane")),
            step("store", "write", ["regions"], table="sales.by_region", mode="overwrite"),
            **told | {"vars": {"low": 1, "since": None}},
        )  # fmt: skip
        s.dispatch("pipeline.run", name="by_region", vars={"since": "2026-12-01"})
        save(s, "nightly", orders, step("copy", "write", ["orders"], table="sales.copy"),
             step("sane", "check", ["orders"], rules=[{**late, "level": "error"}, late]),
             step("done", "write", ["sane"], table="sales.done"))  # fmt: skip
        assert not s.dispatch("pipeline.run", name="nightly").ok
        save(s, "new_one", orders, step("store", "write", ["orders"], table="sales.new"))
        save(s, "spoilt", orders, step("store", "write", ["orders"], table="sales.new2"))
        s.dispatch(
            "dataset.write", rows, table="sales.orders", mode="overwrite"
        ).raise_for_error()  # so an input is newer than the last run that read it
        s.dispatch(
            "query.save", name="orders", sql="SELECT 1", engine="sqlite",
            description="The orders of each <b>day</b>.",
        ).raise_for_error()  # fmt: skip
        add_profile(s, "erp", "sqlite", settings={"path": "erp.db"}, environment="prod",
                    classification="internal")  # fmt: skip
        s.dispatch("storage.create", scope="raw").raise_for_error()
        (rates := toft_home() / "tenants/quarry/files/raw/2026/rates.csv").parent.mkdir()
        rates.write_bytes(b"id\n1\n")
    catalog = TenantContext.at(toft_home(), "quarry").catalog_path("pipeline")
    with closing(sqlite3.connect(catalog)) as con, con:  # as a newer toft would have saved it
        [text] = con.execute("SELECT document FROM revisions WHERE document LIKE '%sales.new2%'")
        newer = text[0].replace('"write"', '"teleport"')
        sha256 = hashlib.sha256(newer.encode()).hexdigest()
        con.execute(
            "UPDATE revisions SET document = ?, sha256 = ?, ops = ? WHERE document = ?",
            (newer, sha256, "lake teleport", text[0]),
        )
    with over_own_sessions(session, open_in=session) as browser:

        def get(path: str = "") -> Any:
            return browser.get(f"{at}{path}").json()

        def ran(name: str, **params: Any) -> Any:
            """How a run that the page started went."""
            body = {"params": {"name": name, **params}, "once": new_id()}
            start = "/api/levels/quarry/commands/pipeline.run/start"
            begun = browser.post(start, body).json()["started"]
            return until(lambda: now if (now := get(f"/answer/{begun}"))["ended"] else None)

        def made(once: str) -> Any:
            """How making the notebook of a new one went."""
            typed = {"name": "orders_month", "query": "orders", "profile": "erp"}
            sent = {**typed, "table": "sales.orders_month", "once": once}
            begun = browser.post(f"{at}/new", sent).json()["started"]
            path = f"/api/levels/quarry/started/{begun}"
            went = until(lambda: now if (now := browser.get(path).json())["ended"] else None)
            went["report"].pop("path", None)  # where this test stands
            return went

        dry = {
            "well": ran("by_region", dry_run=True, rows="2", vars=["since=2026-12-01"]),
            "failed": ran("nightly", dry_run=True),
        }
        names = ("by_region", "nightly", "new_one", "spoilt", "personal:year")
        steps = {one["id"]: one for one in get("/pipeline/by_region")["steps"]}
        sha256 = steps["regions"]["sql_sha256"]
        return {
            "list": get(),
            "count": get("/count"),
            "uses": get("/uses?table=sales.orders"),
            "one": {name: get(f"/pipeline/{name}") for name in names},
            "earlier": get("/pipeline/by_region?rev=1"),
            "gone": get("/pipeline/by_regio"),
            "no_rev": get("/pipeline/by_region?rev=9"),
            "revisions": get("/pipeline/by_region/revisions"),
            "runs": {name: get(f"/pipeline/{name}/runs") for name in names},
            "diff": get("/pipeline/by_region/diff?a=1&b=2"),
            "sql": get(f"/pipeline/by_region/sql?rev=2&step=regions&sha256={sha256}"),
            "dry": dry,
            "ran": ran("by_region", vars=["since=2026-12-01"]),
            "refused": ran("by_region"),
            "forgotten": get(f"/answer/{new_id()}"),
            "new": {  # what is known of the answers for a new one
                "nothing": get("/new"),
                "query": get("/new?name=orders_month&query=orders&profile=erp"),
                "file": get(
                    "/new?reads=file&name=rates&scope=raw&file=2026/rates.csv&table=sales.by_region"
                ),
                "wrong": get(
                    "/new?reads=file&name=nightly&scope=raw&file=rates.csv&table=nowhere.rates"
                ),
                "missing": get("/new?whole=yes"),
            },
            "made": made("a"),
            "taken": made("b"),
        }


LOCKED = """version = 1

[[package]]
name = "scn-extract"
version = "0.1.0"
source = { editable = "." }

[[package]]
name = "httpx"
version = "0.27.0"

[[package]]
name = "six"
version = "1.16.0"
"""
FORGE = "/api/levels/forge/"


def projects_of(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What is said of projects, in a tenant of its own: one whose lint went well and whose tests
    failed, with files git knows of and does not, a secret that is approved and one that is not;
    one that nothing was run in; and one whose pyproject.toml can't be read."""
    uv = FakeUv()
    monkeypatch.setattr(storage_projects, "spawn", uv)
    monkeypatch.setattr(storage_projects, "find_uv", lambda: sys.executable)  # never run
    uv.writes["pip list"] = json.dumps(
        [{"name": "httpx", "version": "0.27.0", "latest_version": "0.28.1"}]
    ).encode()
    kept = MemorySecrets()

    def session(level: str, environment: str | None = None) -> Session:
        vault = VaultConfig(secret_store=kept)
        return inline_session(level, environment=environment, vault=vault)

    make_tenants("forge")
    asks = {"tasks": {"extract": "python -m scn_extract"}, "secrets": {"DWH": "erp"}}
    with session("forge") as s:

        def do(operation: str, **params: Any) -> Any:
            return s.dispatch(operation, **params).raise_for_error()

        what = {"purpose": "Tables by SCN, <b>only new</b> rows", "classification": "internal"}
        do("storage.create", scope="scn-extract", kind="project", project=asks | what)
        do("storage.create", scope="work/rates", kind="project", project={"kind": "experiment"})
        do("storage.create", scope="torn", kind="project")
        add_profile(s, "erp", "oracle", secret="not in any answer", settings={"host": "db"})
        do("storage.approve_secrets", scope="scn-extract", confirm=True)
        root = toft_home() / "tenants/forge/files/scn-extract"
        for path, text in {
            "uv.lock": LOCKED,
            "src/scn_extract/mốc_nước.py": "x = 1\n",
            "README.md": "# scn-extract\n\nReads <script>alert(1)</script> *tables*.\n",
        }.items():
            (root / path).write_text(text, encoding="utf-8", newline="\n")
        venv_python(root)
        (root / ".venv/pyvenv.cfg").write_text("version_info = 3.12.4\n", encoding="utf-8")
        (toft_home() / "tenants/forge/files/torn/pyproject.toml").write_text("[", encoding="utf-8")
        do("storage.lint", scope="scn-extract")
        do("storage.outdated", scope="scn-extract")
        uv.exits["run"] = 1
        uv.says["run"] = ["FAILED tests/test_merge.py::test_merge"]
        assert not s.dispatch("storage.test", scope="scn-extract").ok
    with over_own_sessions(session, open_in=session) as browser:

        def get(path: str) -> Any:
            return browser.get(f"{FORGE}{path}").json()

        def ran(operation: str, **params: Any) -> Any:
            body = {"params": params, "once": new_id()}
            begun = browser.post(f"{FORGE}commands/{operation}/start", body).json()["started"]
            found = until(lambda: now if (now := get(f"started/{begun}"))["ended"] else None)
            return found

        failed = ran("storage.test", scope="scn-extract")
        for name in ("scn-extract", "torn", "work/rates"):  # whatever git calls a first one
            subprocess.run(["git", "-C", root.parent / name, "branch", "-M", "main"], check=True)
        (root / "CLAUDE.md").unlink()
        tasks = root / ".vscode/tasks.json"  # no list, so an update leaves it to a person
        tasks.write_text('{"version": "2.0.0", "tasks": {}}', encoding="utf-8")
        said = (root / "pyproject.toml").read_text(encoding="utf-8")
        more = said.replace('DWH = "erp"', 'DWH = "erp"\nSFTP = "partner"')
        assert more != said
        (root / "pyproject.toml").write_text(more, encoding="utf-8", newline="\n")
        page = "projects/project/scn-extract"
        one = get(page)
        mine = root.with_name("mine")  # a folder that nobody told toft of
        mine.mkdir()
        (mine / "notes.txt").write_text("x", encoding="utf-8")
        # neither is the same the next time
        one["git"]["last"]["id"], one["port"] = "a41c9e2", 24817
        return {
            "list": get("projects"),
            "git": get("projects/git"),
            "count": get("projects/count"),
            "form": get("projects/form"),
            "place": {name: get(f"projects/place?scope={name}") for name in ("fx", "mine", "torn")},
            "one": one,
            "bare": get("projects/project/work%2Frates") | {"port": 24818, "git": None},
            "torn": get("projects/project/torn") | {"port": None, "git": None},
            "gone": get("projects/project/scn"),
            "files": get(f"{page}/files"),
            "inner": get(f"{page}/files?dir=src/scn_extract&limit=1"),
            "runs": get("runs/about?module=storage&name=scn-extract"),
            "reset": ran("storage.project_reset", scope="scn-extract", dry_run=True),
            "update": ran("storage.project_update", scope="scn-extract", dry_run=True),
            "failed": failed,
            "refused": ran("storage.test", scope="scn-extract"),  # a secret it asks for since
        }


YARD = "/api/levels/yard/"
QUAY = "/api/levels/quay/"


def runtimes_of() -> dict[str, Any]:
    """What is said of runtimes, in a tenant of its own, over a fake storage (no uv, no wheel): the
    default one, one that is stale with a package nothing pins, a pipeline's own, and one that
    expired."""
    state = FakeStorage()
    others = [m for m in modules.MODULES if m.name != "storage"]
    specs = (executor_storage(state, Spawns()), *others)
    make_tenants("yard")
    with Session("yard", specs=specs) as s:

        def do(operation: str, **params: Any) -> Any:
            return s.dispatch(operation, **params).raise_for_error()

        for name in ("default", "dev", "old", "pipeline-sales"):
            do("runtimes.create", name=name, features=["db"])
        do("runtimes.install", name="dev", package=["polars==1.9.0"])
        state.stale["runtimes/dev"] = {"plugins/db": {"runtime": "a", "main": "b"}}
        level = TenantContext.at(toft_home(), "yard")
        with RuntimeCatalog.for_tenant(level) as rows:
            rows.update("old", status="expired", expires_at="2026-12-20T10:00:00+00:00")
            rows.update("pipeline-sales", made_by="pipeline", made_for="draft:sales")
    state.sizes = {
        STORE: 3 * 1024**3,
        "runtimes/dev": 200 * 1024**2,
        "runtimes/default": 1024**2,
    }
    with over_own_sessions(specs=specs) as browser:

        def get(path: str) -> Any:
            return browser.get(f"{YARD}{path}").json()

        return {
            "list": get("runtimes"),
            "count": get("runtimes/count"),
            "one": {name: get(f"runtimes/runtime/{name}") for name in ("default", "dev")},
            "gone": get("runtimes/runtime/devv"),
            "sizes": until(lambda: now if (now := get("runtimes/sizes"))["left"] == 0 else None),
        }


def resetting(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What is said of a runtime's reset while its uv runs, and of who would cancel it: over the
    real storage, with a checkout and a uv that are made up."""
    make_tenants("quay")
    at, going, over = toft_home().parent, threading.Event(), threading.Event()

    def runs(call: Any) -> None:
        going.set()
        assert over.wait(30)

    with monkeypatch.context() as patched:
        fake_checkout(at, patched)
        uv = RuntimesUv(sys.executable)
        patched.setattr(storage_projects, "find_uv", lambda: sys.executable)  # never run
        patched.setattr(storage_projects, "spawn", waited_for(uv))
        with Session("quay") as s:
            s.dispatch("runtimes.create", name="dev", features=["echo"]).raise_for_error()
        with over_own_sessions() as browser:
            uv.hooks["sync"] = uv.hooks["add"] = runs
            body = {"params": {"name": "dev"}, "once": new_id()}
            start = f"{QUAY}commands/runtimes.reset/start"
            begun = browser.post(start, body).json()
            begun = browser.post(start, body | {"confirmed": begun["asks"]}).json()["started"]
            assert going.wait(30), browser.get(f"{QUAY}started/{begun}").json()
            now = browser.get(f"{QUAY}started/{begun}").json()
            run = browser.get(f"{QUAY}runs/{now['run_id']}").json()
            refused = browser.post(f"{QUAY}runs/{now['run_id']}/cancel")
            assert (refused.status, run["can_cancel"]) == (409, False)
            over.set()
            ended = until(
                lambda: (
                    end if (end := browser.get(f"{QUAY}started/{begun}").json())["ended"] else None
                )
            )
            assert ended["status"] == "success", ended  # and it went on to its end
            shown = browser.get(f"{QUAY}runtimes/runtime/dev").json()
            assert (shown["status"], shown["findings"]) == ("ready", [])
    return {"now": now, "cancel": refused.json()}


def waited_for(uv: Any) -> Any:
    """`uv` run as `projects.spawn` runs a program: a cancel is told of it."""

    def spawn(argv: Any, *, waits_for: Any, **how: Any) -> int:
        with waits_for(lambda: None):
            return uv(argv, waits_for=waits_for, **how)

    return spawn


def vault_of(folder: Path) -> dict[str, Any]:
    """What is said of a vault: a profile that answered its last test, one whose secret is gone from
    the keyring, one that could not be opened, one that was changed since it was tested, one that
    was never tested, and an archived one; in a tenant of its own, whose secrets and clipboard are
    the test's. The secret that is typed for each of them is in no answer."""
    at = "/api/levels/lantern/vault"
    secrets = MemorySecrets()
    vault = VaultConfig(secret_store=secrets, clipboard=MemoryClipboard())

    def session(level: str, environment: str | None = None) -> Session:
        return inline_session(level, environment=environment, vault=vault)

    folder.mkdir()
    for name in ("shop", "tills"):
        with closing(sqlite3.connect(folder / f"{name}.db")) as con, con:
            con.execute("CREATE TABLE orders (id INTEGER)")
    make_tenants("lantern")
    with over_own_sessions(session, open_in=session, open_reader=session) as browser:

        def get(path: str = "") -> Any:
            return browser.get(f"{at}{path}").json()

        def post(path: str, **body: Any) -> Any:
            return browser.post(f"{at}{path}", body).json()

        def tested(name: str) -> dict[str, Any]:
            body: dict[str, Any] = {"params": {"name": name}, "once": new_id()}
            start = "/api/levels/lantern/commands/vault.test/start"
            begun = browser.post(start, body).json()
            if begun["asks"]:
                begun = browser.post(start, {**body, "confirmed": begun["asks"]}).json()
            started = f"/api/levels/lantern/started/{begun['started']}"
            return until(lambda: now if (now := browser.get(started).json())["ended"] else None)

        def path(name: str) -> dict[str, str]:
            return {"path": f"{folder.as_posix()}/{name}.db"}

        dwh = {"dsn": "dwh-scan.lantern.example:1521/DWH", "user": "toft_reader"}
        files = {"host": "files.partner.example", "user": "orders", "port": "2222"}
        added = post(
            "", name="old-dwh", platform="oracle", settings=dwh, tag="prod", secret=PLANTED
        )
        archived = post("/profile/old-dwh/archive", id=added["id"])
        post("", name="dwh", platform="oracle", settings=dwh, tag="prod", secret=PLANTED)
        secrets.entries.clear()
        post("", name="shop", platform="sqlite", settings=path("shop"), tag="prod")
        post("", name="tills", platform="sqlite", settings=path("tills"), tag="dev")
        post("", name="lost-file", platform="sqlite", settings=path("lost"), tag="dev")
        post("", name="partner", platform="sftp", settings=files, secret=PLANTED)
        post("", name="api", platform="http", settings={"base_url": "https://api.example/v2"})
        with session("lantern") as s:
            for name in ("one", "two"):
                s.dispatch(
                    "runs.preset_save", name=name, operation="db.list", params={"profile": "shop"}
                ).raise_for_error()
            tuned = {"call_timeout_ms": 600000}
            s.dispatch("vault.edit", name="dwh", connector=tuned).raise_for_error()
        tests = {name: tested(name) for name in ("shop", "tills", "dwh", "lost-file")}
        edited = post("/profile/tills/edit", classification="confidential")
        listed = get()
        copied = post("/profile/partner/copy")
        found = {
            "list": listed,
            "one": {name: get(f"/profile/{name}") for name in ("shop", "tills", "dwh", "lost-file",
                                                               "partner", "api")},
            "archived": get(f"/profile/{added['id']}"),
            "gone": get("/profile/dhw"),
            "forms": get("/forms"),
            "count": get("/count"),
            "added": added,
            "edited": edited,
            "was_archived": archived,
            "copied": copied,
            "on": get("/copied"),
            "tested": tests,
            "taken": post("", name="SHOP", platform="sqlite", settings=path("shop")),
            "in_settings": post("", name="b", platform="http", settings={"token": PLANTED}),
            "command": post("/command", name="b", platform="http", has_secret=True),
        }  # fmt: skip
    text = json.dumps(found)
    assert PLANTED not in text
    return json.loads(text.replace(folder.as_posix(), "/data"))


def ran_at(level: str, runs: Mapping[str, datetime]) -> None:
    """Make the history of `level` say that each of these runs was at its moment."""
    history = TenantContext.at(toft_home(), level).catalog_path("runs")
    with closing(sqlite3.connect(history)) as con, con:
        for run_id, moment in runs.items():
            con.execute(
                "UPDATE runs SET started_at = ?, finished_at = ? WHERE id = ?",
                (stamp(moment), stamp(moment), run_id),
            )


def daily_of(browser: Browser) -> dict[str, Any]:
    """What is said of the daily logs: on Friday 11 December 2026 the first one is made, on Monday
    the next, and lines of the first are carried over into it. Their runs then are of the last hour,
    which the page's list of changes is asked for."""
    at = "/api/levels/acme"

    def get(path: str) -> Any:
        return browser.get(f"{at}/{path}").json()

    def post(path: str, **body: Any) -> Any:
        return browser.post(f"{at}/{path}", body).json()

    with clock_at(datetime(2026, 12, 11, 12).astimezone(UTC)) as clock:
        none = get("daily/today")
        friday = post("daily/start")
        plan = "- [ ] Draft the <b>grants</b>\n  - [ ] for ORDERS\n- [x] Measure\n- [ ] Ask Ana\n"
        post(f"documents/{friday['id']}/save", text=f"## Plan\n\n{plan}")
        clock.move(days=3)
        before = get("daily/today")
        started = post("daily/start")
        offered = get("daily/today")
        offer = offered["offer"]
        lines = [line["line"] for line in offer["lines"][:2]]
        carried = post("daily/carry", lines=lines, of=offer["of"])
        answered = get("daily/today")
        writing = {"base": started["edit"], "writer": "w", "number": 1}
        merged = post(f"documents/{started['id']}/draft", text="## Plan\n\nMine\n", **writing)
        said = {
            "none": none,
            "before": before,
            "started": started,
            "offered": offered,
            "carried": carried,
            "answered": answered,
            "merged": merged,
            "earlier": get("daily/2026-12-11"),
            "month": get("daily/days?day=2026-12-17&count=35"),
            "misread": get("daily/days?day=fry&count=1"),
            "left": post("daily/carry", leave=True),
            "undone": post(f"changes/{carried['undo']}/undo"),
            "refused": post("daily/carry", lines=lines, of="x"),
            "log": get(f"documents/{started['id']}"),
        }
    history = TenantContext.at(toft_home(), "acme").catalog_path("runs")
    with closing(sqlite3.connect(history)) as con:
        then = con.execute("SELECT id FROM runs WHERE started_at <= ?", (stamp(clock.at),))
        ran = [run_id for (run_id,) in then]
    ran_at("acme", dict.fromkeys(ran, datetime.now(UTC)))
    return said


ICS = b"""BEGIN:VCALENDAR\r
VERSION:2.0\r
BEGIN:VEVENT\r
UID:new\r
DTSTART:20270111T080000Z\r
DTEND:20270111T083000Z\r
SUMMARY:Kick-off with <b>Contoso</b>\r
LOCATION:https://meet.example/kick-off\r
RRULE:FREQ=WEEKLY;COUNT=3\r
BEGIN:VALARM\r
ACTION:DISPLAY\r
TRIGGER:-PT15M\r
END:VALARM\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:day\r
DTSTART;VALUE=DATE:20270112\r
TRANSP:TRANSPARENT\r
SUMMARY:Office closed\r
END:VEVENT\r
%sBEGIN:VEVENT\r
UID:odd\r
DTSTART:20270113T120000Z\r
DURATION:PT1H\r
RRULE:FREQ=WEEKLY;INTERVAL=2\r
SUMMARY:Every other week\r
END:VEVENT\r
END:VCALENDAR\r
"""
HERE = b"""BEGIN:VEVENT\r
UID:here\r
DTSTART:20270114T%s0000Z\r
DURATION:PT1H\r
SUMMARY:Audit\r
END:VEVENT\r
"""


def schedule_of(browser: Browser, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What is said of a schedule, in a tenant of its own, on Thursday 24 December 2026 at 09:12 in
    Oslo: its week, its month and its day, a week in which the clocks go forward, one with nothing
    in it, an entry of each kind and one of personal's, what is typed, and a calendar file."""
    make_tenants("plans")
    at = "/api/levels/plans"

    def get(path: str) -> Any:
        return browser.get(f"{at}/{path}").json()

    def post(path: str, **body: Any) -> Any:
        return browser.post(f"{at}/{path}", body).json()

    def new(title: str, day: str, **body: Any) -> str:
        return str(post("schedule/create", title=title, day=day, **body)["id"])

    def send(data: bytes, **said: Any) -> Any:
        body = json.dumps({"name": "invitation.ics"} | said).encode() + b"\n" + data
        return browser.ask("POST", f"{at}/schedule/sent", body, content_type=SENT).json()

    moment = datetime(2026, 12, 24, 8, 12, tzinfo=UTC)
    with monkeypatch.context() as patch, clock_at(moment):
        patch.setattr("toft_schedule.clock.zone", lambda: ZoneInfo("Europe/Oslo"))
        invoices = post("tasks/create", title="Copy the <b>invoices</b>", due="2026-12-25")["id"]
        totals = post("tasks/create", title="Hold the totals against last month", due="2026-12-22")
        call = "Who pays for the lake. https://meet.example/j/845?pwd=a1"
        review = new("Grants review", "2026-12-17", at="14:30", length="45 min",
                     repeat="FREQ=WEEKLY;BYDAY=TH", description=call)  # fmt: skip
        own = {"on": "2026-12-31", "at": "10:00", "title": "Grants review, early"}
        post(f"schedule/{review}/update", **own)
        post(f"schedule/{review}/remove", on="2027-01-07")
        new("Close the quarter", "2026-12-23", at="17:00", kind="deadline")
        new("Year-end freeze", "2026-12-25", all_day=True, length="3 days", kind="time_block")
        new("Night watch", "2026-12-22", at="22:00", length="9 h", kind="time_block")
        new(
            "Copy them", "2026-12-23", at="10:00", length="2 h", kind="time_block", about=[invoices]
        )
        new("Stand-up", "2026-12-23", at="10:15", length="15 min")
        new("Call the <b>bank</b>", "2027-03-28", at="09:00", length="30 min")
        with Session("personal", opened_by="script") as mine:
            dentist = {"title": "Dentist", "day": "2026-12-22", "at": "12:00", "length": "1 h"}
            mine.dispatch("schedule.create", **dentist).raise_for_error()
        week = get("schedule?when=2026-12-21..2026-12-27")
        ids = {one["title"]: one["id"] for one in week["entries"]}
        near = {"entry": review, "on": "2026-12-24"}
        send(b"BEGIN:VCALENDAR\r\n%sEND:VCALENDAR\r\n" % (HERE % b"08"))
        said = {
            "week": week,
            "month": get("schedule?when=2026-11-30..2027-01-03"),
            "today": get("schedule?when=today"),
            "summer": get("schedule?when=2027-03-22..2027-03-28"),
            "autumn": get("schedule?when=2027-10-25..2027-10-31"),
            "empty": get("schedule?when=2026-12-07..2026-12-13"),
            "plan": get("schedule/plan?when=2026-12-21..2026-12-27"),
            "free": get("schedule/free?when=2026-12-24..2027-01-06&length=1%20h"),
            "counts": get("schedule/counts"),
            "entry": {
                "series": get(f"schedule/{review}"),
                "day": get(f"schedule/{review}?on=2026-12-24"),
                "changed": get(f"schedule/{review}?on=2026-12-31"),
                "about": get(f"schedule/{ids['Copy them']}"),
                "whole": get(f"schedule/{ids['Year-end freeze']}"),
                "personals": get(f"schedule/{ids['personal:Dentist']}"),
            },
            "read": {
                "new": post("schedule/read", kind="meeting", day="fri", at="14:30", length="1 h"),
                "every": post("schedule/read", every=True, day="wed", **near),
                "wrong": post("schedule/read", kind="meeting", day="fri", at="25:00"),
                "day": post("schedule/read", kind="deadline", day="28 mar"),
            },
            "brought": send(ICS % (HERE % b"09"), dry_run=True),
        }
        made = post("schedule/create", title="Lunch", day="2027-01-05", at="12:00")
        edit = get(f"schedule/{made['id']}")["edit"]
        with Session("personal", opened_by="script") as mine:  # it is in no other tenant's day
            mine.dispatch("schedule.remove", entry="Dentist").raise_for_error()
        lunch = f"schedule/{made['id']}"
        moved = post(f"{lunch}/update", at="12:30", seen=edit)
        return said | {
            "created": made,
            "moved": moved,
            "refused": post(f"{lunch}/update", at="13:00", seen=edit),
            "missing": post("schedule/create", title="Lunch", day="2027-01-05", length="0 min"),
            "notes": post(f"schedule/{review}/notes", on="2026-12-24"),
            "noted": post(f"schedule/{review}/notes", on="2026-12-24"),
            "removed": post(f"{lunch}/remove", seen=moved["undo"]),
            "gone": get(lunch),
            "put_back": post(f"schedule/{review}/put-back", on="2026-12-31"),
            "of_the_totals": totals["id"],
        }


def today_of(browser: Browser, start_job) -> dict[str, Any]:
    """What is said of a day, 22 December 2026 at noon, in a tenant of its own: before there is
    anything, and with entries of the schedule, tasks of each kind, a log whose plan links to
    some, a job, failures from before a week away, captures, and what a tick and "Seen" answer.
    The pipelines that are behind are `pipelines_of`'s."""
    at, noon = "/api/levels/depot", datetime(2026, 12, 22, 12).astimezone(UTC)
    parts = tuple(PARTS)  # each has its card: `today.test.ts` holds the page's to these

    def day() -> dict[str, Any]:
        return {part: browser.get(f"{at}/today/{part}").json() for part in parts}

    def post(path: str, **body: Any) -> Any:
        return browser.post(f"{at}/{path}", body).json()

    def moment(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {name: moment(one, name) for name, one in value.items()}
        if isinstance(value, list):
            return [moment(one) for one in value]
        if key in {"start", "end", "now"} and "T" in str(value):  # noon is `at` everywhere
            return f"{value[:16]}-02:00"
        when = {"ended_at", "last_at", "since", "back_to"}
        return SAME["started_at"] if key in when and value else value

    with TenantCommands() as commands:
        commands.dispatch("tenant.create", name="depot").raise_for_error()
    with clock_at(noon), Session("depot", "prod", opened_by="script") as s:
        empty = day()

        def do(operation: str, /, **params: Any) -> Any:
            return s.dispatch(operation, **params).raise_for_error().report

        def task(title: str, due: str, **more: Any) -> str:
            return do("work.create", title=title, due=due, **more)["id"]

        def entry(title: str, at: str | None, **more: Any) -> None:
            do("schedule.create", title=title, day=more.pop("day", "today"), at=at, **more)

        entry("Stand-up", "09:15", day="2026-12-15", length="15 min", repeat="weekly")
        call = "Bring <i>the</i> figures. https://meet.example/j/845?pwd=a1"
        entry("DBA <b>review</b>", "11:45", length="45 min", description=call)
        entry("Call the bank", "14:00", length="1 h", description="https://meet.example/j/9")
        entry("Focus", "15:30", length="2 h", kind="time_block")
        entry("Close the quarter", "17:00", kind="deadline")
        entry("Fair", None, all_day=True, free=True)
        entry("Load window", "22:00", length="9 h", kind="time_block")
        do("runs.preset_save", name="scopes", operation="storage.list", params={})
        do("runs.preset_run", name="scopes")
        load = [{"id": "s1", "op": "lake", "inputs": [], "args": {"table": "sales.orders"}}]
        document = {"schema_version": 1, "name": "load", "vars": {}, "steps": load}
        pipeline = do("pipeline.save", document=document)["id"]
        late = task("Load the <b>ledger</b>", "2026-12-20", priority="high")
        do("artifacts.link", source=late, type="references", target=pipeline)
        task("Send the figures", "today", repeat="weekly")
        waits = task("Grants on the slot", "today")
        do("work.set_status", status="waiting", waiting_for="the <i>DBA</i> team", tasks=[waits])
        scopes = task("See the scopes", "today")
        preset = do("runs.presets")["presets"][0]["id"]
        do("artifacts.link", source=scopes, type="references", target=preset)
        task("Later", "2026-12-28")
        log = post("daily/start")["id"]
        plan = (
            "- [ ] [[Load the <b>ledger</b>]] before ten\n"
            "- [ ] [[Send the figures]], then [[Later]]\n- [x] Coffee\n"
            "- [ ] Read <i>the</i> mail\n  - [ ] and answer Ana\n"
        )
        entries = "- 09:15 Restarted the slot\n- 10:02 Saw [[See the scopes]]\n"
        do("docs.save", doc=log, text=f"## Plan\n\n{plan}\n## Log\n\n{entries}")
        missed, again, new = (
            s.dispatch("storage.show", scope=scope).run_id for scope in ("old", "raw", "nowhere")
        )
        do("storage.create", scope="raw", kind="folder")
        do("storage.show", scope="raw")
        week, hour = noon - timedelta(days=6), noon - timedelta(hours=1)
        ran_at("depot", {missed: week, again: hour, new: hour})
        post("today/visit", at=(noon - timedelta(days=8)).isoformat(timespec="milliseconds"))
        do("inbox.capture", text="Call <b>Anna</b>", kind="task")
        do("inbox.capture", text="What if the load ran by SCN", kind="idea")
        job = start_job(s)
        (Path(job.temp_folder) / LOG_FILE).write_bytes(b"reading orders\n")
        do(  # so that its review waits, though it is no Friday
            "artifacts.draft", save="day.week_finish", of="2026-W52", base=0,
            texts={"notes": "Ask Bo"},
        )  # fmt: skip
        whole = day()
        line = whole["log"]["log"]["plan"][0]
        asked = {
            "day": whole["log"]["day"],
            **{key: line[key] for key in ("line", "key", "closes")},
        }
        said = {
            "empty": empty,
            "whole": whole,
            "update": browser.get(f"{at}/today/update").json(),
            "counts": browser.get(f"{at}/today/counts").json(),
            "ticked": post("today/tick", **asked),
            "changed": post("today/tick", **asked | {"key": "another"}),
            "line": post("today/line", text="Called the <b>DBA</b>"),
            "seen": post("today/seen", runs=[missed]),
            "after": browser.get(f"{at}/today/failures").json(),
        }
        nested = next(one for one in whole["log"]["log"]["plan"] if one["deep"])
        post("today/tick", **asked | {"line": nested["line"], "key": nested["key"], "closes": ""})
        said["nested"] = browser.get(f"{at}/today/log").json()
    return moment(said)


def start_of(browser: Browser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What is said of the first things of a tenant ("Start here"): of a new one, of one that has
    all but its backup, and once that is there; once its profile was tested (`ready`), and with the
    folder of its lake gone; how much of it once it is dismissed; and what it can pick from
    personal, also when that can't be read."""
    at = "/api/levels/mill"

    def start() -> Any:
        return browser.get(f"{at}/today/start").json()

    noon = datetime(2026, 12, 22, 12).astimezone(UTC)
    with monkeypatch.context() as patch, clock_at(noon):
        patch.delenv("TOFT_BACKUP_DIR")  # a folder that nobody chose is made with the first backup
        patch.setattr("toft_backup.configs.DEFAULT_DIR", str(tmp_path))
        patch.setattr(portable, "LOG2_N", min(portable.LOG2_N_ACCEPTED))  # a quick key
        with TenantCommands() as commands:
            commands.dispatch("tenant.create", name="mill").raise_for_error()
        said = {"empty": start()}
        with inline_session("personal") as mine:
            for name in ("calendar_year", "holidays", "public_days"):
                ok(mine.dispatch("query.save", name=name, sql="SELECT 1", engine="sqlite"))
        with inline_session("mill", vault=VaultConfig(secret_store=MemorySecrets())) as s:
            settings = {"host": "db", "service": "erp", "user": "reader"}
            add_profile(s, "erp", "oracle", environment="dev", settings=settings)
            lake = ok(s.dispatch("storage.create", scope="sales", kind="lake"))
            for name in ("holidays", "public_days", "calendar_year"):
                ok(s.dispatch("tenant.use_here", name=f"personal:{name}"))
            said["some"] = start()
            said["dismissed"] = browser.post(f"{at}/today/start", {"put_away": True}).json()
            said["counts"] = browser.get(f"{at}/today/start/counts").json()
            browser.post(f"{at}/today/start", {"put_away": False})
            ok(s.dispatch("backup.create", passphrase="a passphrase"))
            said["all"] = start()
            patch.setattr(ProfileTest, "on_handle", lambda self, request: Outcome())
            ok(s.dispatch("vault.edit", name="erp", secret="not a real one"))
            ok(s.dispatch("vault.test", name="erp"))
            said["ready"] = start()
            folder = Path(ok(s.dispatch("storage.path", scope="sales")).report["path"])
            folder.rename(tmp_path / "moved")
            said["lake_gone"] = start()
        for name in ("all", "ready", "lake_gone"):
            for line in said[name]["start"]["lines"]:  # what a catalog takes differs by SQLite
                line["size"] = line["size"] and "214.0 MiB"
        said["theirs"] = browser.get(f"{at}/use/theirs").json()
        with closing(
            sqlite3.connect(toft_home() / "tenants/personal/catalogs/artifacts.sqlite")
        ) as con:
            (version,) = con.execute("PRAGMA user_version").fetchone()
            con.execute("PRAGMA user_version = 1")
            said["theirs_unread"] = browser.get(f"{at}/use/theirs").json()
            con.execute(f"PRAGMA user_version = {version}")
        said["lake"] = {key: lake.report[key] for key in ("name", "kind")}
    return said


def week_of(browser: Browser) -> dict[str, Any]:
    """What is said of a week, that of Tuesday 22 December 2026, in a tenant of its own: before
    there is anything, and with something of each kind; of the week before it; what planning and
    dropping a task or a capture answer; and what its finish does, wherever its document is then."""
    at, noon = "/api/levels/harbour", datetime(2026, 12, 22, 12).astimezone(UTC)
    began = noon - timedelta(days=9)

    def week(name: str = "this") -> dict[str, Any]:
        parts = ("done", "open", "written", "failed")
        return {part: browser.get(f"{at}/review/{name}/{part}").json() for part in parts}

    def post(path: str, **body: Any) -> Any:
        return browser.post(f"{at}/{path}", body).json()

    with TenantCommands() as commands:
        commands.dispatch("tenant.create", name="harbour").raise_for_error()
    with clock_at(began) as clock, Session("harbour", "prod", opened_by="script") as s:

        def do(operation: str, /, **params: Any) -> Any:
            return s.dispatch(operation, **params).raise_for_error().report

        def task(title: str, status: str | None = None, **more: Any) -> str:
            id_ = do("work.create", title=title, **more)["id"]
            if status:
                do("work.set_status", status=status, tasks=[id_])
            return str(id_)

        old = do("docs.new", title="Runbook <b>slots</b>", kind="runbook", text="One\n")["id"]
        artifacts = TenantContext.at(toft_home(), "harbour").catalog_path("artifacts")
        with closing(sqlite3.connect(artifacts)) as con, con:  # so there is a week before this one
            con.execute("UPDATE artifacts SET created_at = ?", (began.isoformat(),))
        clock.at = noon - timedelta(days=5)
        task("Agree the columns", "done")
        clock.at = noon
        empty = week()
        whole = task("Load the <b>ledger</b>", priority="high")
        task("Move the rows", "done", parent=whole)
        task("See the totals", parent=whole)
        task("Send the figures", "done", due="today", repeat="weekly")
        task("Another reader", "dropped")
        task("Ask for the grant", due="18 Dec 2026")
        waits = task("The slot’s owner")
        do("work.set_status", status="waiting", waiting_for="the <i>DBA</i> team", tasks=[waits])
        for title, due in (("Cut over", "28 Dec 2026"), ("Review", "2027-03-01")):
            task(title, due=due)
        load = task("Write it up", due="17 Dec 2026")  # late, and with time set aside for it
        do("schedule.create", title="Write", kind="time_block", day="23 Dec 2026", at="10:00",
           length="1 h", about=[load])  # fmt: skip
        do("docs.save", doc=old, text="One\nTwo\n", name="after the <i>drill</i>")
        do("docs.new", title="Extract by SCN", kind="decision", text="We do.\n")
        do("docs.daily")
        thought = do("inbox.capture", text="Why is <b>raw</b> so large", kind="idea")["id"]
        do("inbox.capture", text="https://example.com/scn")
        missed, again = (s.dispatch("storage.show", scope=scope).run_id for scope in ("old", "raw"))
        do("storage.create", scope="raw", kind="folder")
        do("storage.show", scope="raw")
        ran_at("harbour", {missed: noon - timedelta(hours=1), again: noon - timedelta(hours=20)})
        full = week()
        late, grown = full["open"]["open"]["tasks"][0], full["open"]["open"]["tasks"][1]
        assert (late["title"], len(grown["steps"])) == ("Ask for the grant", 1)

        def seen(*tasks: Any) -> dict[str, Any]:
            edits = {one["id"]: one["edit"] for one in tasks}
            return {"tasks": list(edits), "seen": edits}

        def finished() -> Any:
            return browser.get(f"{at}/review/this/done").json()["finished"]

        said = {
            "empty": empty,
            "whole": full,
            "last": week("last"),
            "update": browser.get(f"{at}/review/2026-W51/update").json(),
            "counts": browser.get(f"{at}/review/counts").json(),
            "planned": post("tasks/due", due="next week", **seen(late)),
            "dropped": post("tasks/status", status="dropped", **seen(grown, *grown["steps"])),
            "filed": post("inbox/sort", captures=[thought], as_="task", due="fri"),
            "coming": browser.get(f"{at}/review/2027-W20/done").json(),
            "refused": post("review/2026-W52/finish", notes="Ask Bo"),
        }
        left = week()["open"]["open"]
        do("work.set_due", due="fri", tasks=[one["id"] for one in left["tasks"]])
        do("inbox.delete", captures=[one["id"] for one in left["captures"]])
        said["finish"] = post("review/2026-W52/finish", notes="Ask <b>Bo</b>")
        said["finished"] = week()
        do("docs.delete", doc=said["finish"]["id"])
        said["trashed"] = finished()
        clock.move(days=31)  # and its week was that of 22 December
        do("docs.gc")
        clock.at = noon
        return said | {"gone": finished()}


def trash_of(browser: Browser) -> dict[str, Any]:
    """What is said of a level's trash, in a tenant of its own: a scope that is past its days, a
    file that is not and whose name is taken again, and a lake table."""
    at = "/api/levels/attic/storage/trash"
    with TenantCommands() as commands:
        commands.dispatch("tenant.create", name="attic").raise_for_error()
    context = TenantContext.at(toft_home(), "attic")
    folder = toft_home() / "tenants/attic/files/raw"
    file = folder / "later <b>.csv".translate(ON_WINDOWS)

    def put(**what: str) -> str:
        return s.dispatch("storage.trash", **what).raise_for_error().report["trash_id"]

    with inline_session("attic") as s:
        for scope in ("old", "raw"):
            s.dispatch("storage.create", scope=scope, kind="folder").raise_for_error()
        s.dispatch("storage.create", scope="sales", kind="lake", alias="sales").raise_for_error()
        s.dispatch("dataset.write", pa.table({"id": [1]}), table="sales.orders").raise_for_error()
        put(scope="old")
        file.write_bytes(b"id\n")
        later = put(scope="raw", path=file.name)
        file.write_bytes(b"id\n1\n")
        s.dispatch("dataset.drop", table="sales.orders").raise_for_error()
    long_ago = (datetime.now(UTC) - timedelta(days=9)).isoformat(timespec="seconds")
    with StorageCatalog.for_tenant(context) as catalog:
        catalog.execute("UPDATE trash SET deleted_at = ? WHERE scope = 'old'", (long_ago,))
        catalog.execute("UPDATE trash SET bytes = 1234 WHERE lake_table = 1")  # another each time
    return {
        "list": browser.get(at).json(),
        "emptying": browser.get(f"{at}/emptying").json(),
        "place": browser.get(f"{at}/{later}/place").json(),
    }


def notebooks_of(browser: Browser, start_job, machine, monkeypatch) -> dict[str, Any]:
    """What is said of a level's JupyterLab: none runs, one does, one gives no answer now, one was
    stopped, and none can; and beside a notebook that is open there: no session, and one with a
    job that runs and one cancelled, and another one in VS Code."""
    at = "/api/levels/acme/"

    def get(path: str) -> Any:
        return browser.get(at + path).json()

    folder = toft_home() / "tenants/acme/files/notebooks"
    said = {"none": get("notebooks"), "alone": get("notebooks/beside?notebook=a.ipynb")}
    with Session("acme", "dev") as s:
        s.dispatch("notebook.start").raise_for_error()
        began = datetime(2026, 12, 22, 8, 12, tzinfo=UTC).timestamp()
        os.utime(toft_home() / "tenants/acme/temp/notebook/jpserver-77.json", (began, began))
        said["running"] = get("notebooks")
        machine.jupyter.silent.add(77)
        said["silent"] = get("notebooks")
        machine.jupyter.silent.clear()
        s.dispatch("notebook.stop").raise_for_error()
        said["stopped"] = get("notebooks")
    machine.missing.add("jupyterlab")
    said["not_installed"] = get("notebooks")
    opened = []
    for notebook in ("q3/orders.ipynb", "load <b>2.ipynb"):
        monkeypatch.setenv("JPY_SESSION_NAME", str(folder / notebook))
        opened.append(Session("acme", "dev"))
    monkeypatch.delenv("JPY_SESSION_NAME")
    with opened[0] as mine, opened[1] as other:
        cancelled, _ = start_job(mine), start_job(mine)
        mine.dispatch("runs.cancel", run_id=cancelled.run_id).raise_for_error()
        start_job(other)
        said["beside"] = get("notebooks/beside?notebook=q3/orders.ipynb")
    text = json.dumps(said).replace(json.dumps(str(folder))[1:-1], "/home/me/toft/notebooks")
    return json.loads(text.replace("notebooks\\\\", "notebooks/").replace("q3\\\\", "q3/"))


def elsewhere(browser: Browser) -> dict[str, Any]:
    """What a search finds beside `search`, and the closest names, by where it looks."""
    asked = {"sql": "select&part=true", "tasks": "a&part=true", "columns": "id&part=true"}
    some = {of: f"{text}&limit=3" for of, text in asked.items()} | {"closest": "salse"}
    at = "/api/levels/acme/search"
    return {of: browser.get(f"{at}/{of}?text={text}").json() for of, text in some.items()}


def numbered(told: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """With ids of its own for each, so that the other ids stay as they were."""
    ids = {"id", "run_id"}
    return [
        {key: f"{key}-{nth}" if key in ids and value else value for key, value in one.items()}
        for nth, one in enumerate(told)
    ]


@pytest.fixture
def answers(tmp_path, start_job, gone_session, monkeypatch, notebook_machine) -> dict[str, Any]:
    """What the console answers of a level with a run of each kind."""
    make_tenants("acme", "old")
    with TenantCommands() as commands:
        commands.dispatch("tenant.archive", name="old").raise_for_error()
    with (
        over_own_sessions(selected="acme") as browser,
        Session("acme", "prod", opened_by="script") as s,
    ):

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
                **artifacts_of(browser, s),
                **made_again(browser),
                "documents": documents(browser),
                "tools": tools_of(browser),
                "storage": storage_of(browser),
                "queries": queries_of(tmp_path),
                "lakes": lakes_of(),
                "tasks": tasks_of(browser),
                "drafts": drafts_of(browser),
                "initiatives": initiatives_of(browser),
                "daily": daily_of(browser),
                "due": get("levels/acme/daily/due"),
                **tenants_of(browser),
                "global": every_level(tmp_path / "every", monkeypatch),
                "promote": promotes(browser),
                "designs": designs_of(browser),
                "library": library_of(browser, tmp_path / "files"),
                "pipelines": pipelines_of(),
                "vault": vault_of(tmp_path / "vault"),
                # the last ones, so the other ids stay as they were
                "notebooks": notebooks_of(browser, start_job, notebook_machine, monkeypatch),
                "starts": starts_of(browser),
                "many": many_of(browser),
                "use": used_here(browser),
                "projects": projects_of(monkeypatch),
                "runtimes": runtimes_of() | {"resetting": resetting(monkeypatch)},
                "new_task": new_task_of(browser),
                "trash": trash_of(browser),
                "scratch": scratch_of(tmp_path / "scratch"),
                "elsewhere": {
                    of: said | {"artifacts": numbered(said["artifacts"])}
                    for of, said in elsewhere(browser).items()
                },
                # the last two, so the other ids stay as they were
                "changes": numbered(get("levels/acme/changes")["changes"]),
                "calls": numbered(get("calls")["calls"]),
                "inbox": inbox_of(browser),
                "schedule": schedule_of(browser, monkeypatch),
                "templates": templates_of(browser),
                "review": review_of(),
                "today": today_of(browser, start_job),
                "weekly": week_of(browser),
                "in_text": in_a_text(browser),
                "start_here": start_of(browser, tmp_path / "mill", monkeypatch),
                "names": kept_names(tmp_path / "names"),
                "zips": zips_of(browser),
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


def test_they_are_of_every_kind_of_run():
    """The runs that broke the page once: one that reached no runtime, an artifact that is gone.
    They are read from the file, which the test above holds to the server's own: asking the server
    for all of them again takes ten seconds and more."""
    answers = json.loads(FILE.read_text(encoding="utf-8"))
    by_status = {name: run["status"] for name, run in answers["run"].items()}
    assert by_status["failed"] == by_status["reached_no_runtime"] == "failed"
    assert by_status["cancelled"] == "cancelled" and by_status["running"] == "running"
    assert answers["run"]["reached_no_runtime"]["runs_in"] is None
    assert answers["run"]["artifact_gone"]["artifacts"][0]["name"] is None
    assert {"notebook", "script"} <= {s["opened_by"] for s in answers["sessions"]["sessions"]}
