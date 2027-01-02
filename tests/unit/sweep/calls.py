"""One call of each operation that does what it is for, in the level that `level.py` fills. A read
takes the call that `test_reads_only` has of it; every other is here. A new operation fails each
test of the sweep until it has one, and is told so (`call_of`)."""

from __future__ import annotations

import re
from typing import Any

import pyarrow as pa

from toft.dispatch import OperationInfo
from toft.session import operations

from ..test_reads_only import CASES

PASSPHRASE = "Zq8planted-passphrase"  # of each backup and export: in no answer, run or log
# in the secret of each profile, and in nothing that an answer, a run or a log may hold
PLANTED = "Zq7planted-secret"

# operation -> its params; in braces what `Level.ids` has, `{before}` the run of BEFORE's call
CALLS: dict[str, dict[str, Any]] = {
    "artifacts.archive_many": {"ids": ["{artifact}", "{todo}"]},
    "artifacts.describe": {"id": "{artifact}", "text": "What it is."},
    "artifacts.doctor": {},
    "artifacts.link": {"source": "{artifact}", "type": "related_to", "target": "{document}"},
    "artifacts.set_stage": {"id": "{design}", "stage": "building"},
    "artifacts.set_status": {"id": "{artifact}", "status": "archived"},
    "artifacts.sort": {"id": "{waiting}"},
    "artifacts.tag": {"id": "{artifact}", "tags": ["blue"]},
    "artifacts.tag_many": {"ids": ["{artifact}", "{document}"], "tags": ["blue"]},
    "artifacts.undo": {"run_id": "{before}"},
    "artifacts.unlink": {"link_id": "{link}"},
    "artifacts.untag": {"id": "{artifact}", "tags": ["star"]},
    "artifacts.untag_many": {"ids": ["{artifact}", "{document}"], "tags": ["star"]},
    "artifacts.views": {},
    "backup.create": {"passphrase": PASSPHRASE},
    "backup.delete": {"name": "{backup}"},
    "backup.prune": {},
    "backup.restore": {"name": "{backup}", "passphrase": PASSPHRASE},
    "backup.take_secret": {"name": "{backup}", "profile": "crm", "passphrase": PASSPHRASE},
    "dataset.annotate": {"table": "sales.old", "note": "One row an order."},
    "dataset.check": {"table": "sales.orders"},
    "dataset.contract": {"table": "sales.old", "rules": [{"type": "not_null", "column": "id"}]},
    "dataset.doctor": {},
    "dataset.download": {"table": "sales.orders", "to_scope": "raw", "to_name": "o.parquet"},
    "dataset.drop": {"table": "sales.old"},
    "dataset.fetch_all": {"table": "sales.orders"},
    "dataset.fetch_many": {"table": "sales.orders", "size": 1},
    "dataset.fetch_one": {"table": "sales.orders"},
    "dataset.reconcile": {"left": "sales.orders", "right": "sales.old", "keys": ["id"]},
    "dataset.restore": {"trash_id": "{dropped}"},
    "dataset.stats": {"table": "sales.orders"},
    "dataset.write": {"table": "sales.new"},
    "dataset.write_query": {"table": "sales.more", "mode": "new", "sql": "SELECT 1 AS id"},
    "day.seen": {"runs": ["{failed}"]},
    "day.tick": {"line": "{plan_line}"},
    "day.undo": {"run_id": "{before}"},
    "day.week_finish": {},
    "db.doctor": {},
    "db.download": {"profile": "app", "sql": "SELECT * FROM orders", "to_scope": "raw",
                    "to_name": "o.parquet"},
    "db.fetch_all": {"profile": "app", "sql": "SELECT * FROM orders"},
    "db.fetch_many": {"profile": "app", "sql": "SELECT * FROM orders", "size": 1},
    "db.fetch_one": {"profile": "app", "sql": "SELECT * FROM orders"},
    "db.forget_names": {"profile": "app"},
    "db.list": {"profile": "app"},
    "db.load_columns": {"profile": "app", "table": "{table}"},
    "db.load_names": {"profile": "app"},
    "db.probe": {"profile": "app"},
    "db.show": {"profile": "app", "object": "orders"},
    "docs.add": {"file": "{file}"},
    "docs.add_sections": {"doc": "{decision}"},
    "docs.archive": {"doc": "{document}"},
    "docs.daily": {},
    "docs.daily_carry": {},
    "docs.daily_line": {"text": "Restarted the slot"},
    "docs.daily_tick": {"line": "{plan_line}"},
    "docs.delete": {"doc": "{document}"},
    "docs.design_add_line": {"doc": "{design}", "text": "Is it late?"},
    "docs.design_baseline": {"doc": "{design}"},
    "docs.design_remove_line": {"doc": "{design}", "line": "{own_line}"},
    "docs.design_tick": {"doc": "{design}", "line": 2},
    "docs.doctor": {},
    "docs.draft": {"id": "{ticked}", "text": "half", "base": "{ticked_edit}"},
    "docs.edit": {"doc": "{document}"},
    "docs.gc": {},
    "docs.library_add": {"file": "{folder}/new.txt"},
    "docs.library_delete": {"file": "{library_file}"},
    "docs.library_put_back": {"file": "{missing_file}", "path": "{folder}/missing.txt"},
    "docs.library_rename": {"file": "{library_file}", "to": "Another name"},
    "docs.library_restore": {"file": "{deleted_file}"},
    "docs.library_set_source": {"file": "{library_file}", "source": "https://a.test/paper"},
    "docs.make_task": {"doc": "{ticked}", "line": 1},
    "docs.name_version": {"doc": "{document}", "of_version": 1, "name": "the first"},
    "docs.new": {"title": "Another one"},
    "docs.rename": {"doc": "{document}", "to": "Another name"},
    "docs.restore": {"doc": "{deleted_document}"},
    "docs.save": {"doc": "{ticked}", "text": "new"},
    "docs.set_fields": {"doc": "{decision}", "fields": {"status": "accepted"}},
    "docs.set_kind": {"doc": "{document}", "kind": "runbook"},
    "docs.set_kind_many": {"docs": ["{document}", "{ticked}"], "kind": "runbook"},
    "docs.start_project": {"doc": "{design}"},
    "docs.still_right": {"thing": "{document}"},
    "docs.template_reset": {"template": "decision"},
    "docs.template_save": {"template": "runbook", "text": "## Steps"},
    "docs.tick_question": {"doc": "{asked}", "line": "{question}"},
    "docs.unarchive": {"doc": "{archived_document}"},
    "docs.undo": {"run_id": "{before}"},
    "files.fetch_all": {"scope": "raw", "name": "orders.csv"},
    "files.fetch_many": {"scope": "raw", "name": "orders.csv", "size": 1},
    "files.fetch_one": {"scope": "raw", "name": "orders.csv"},
    "files.pack": {"scope": "raw", "names": ["in"], "to_scope": "raw", "to_name": "in.zip"},
    "files.show": {"scope": "raw", "name": "orders.csv"},
    "files.unpack": {"scope": "raw", "name": "all.zip", "to_scope": "raw", "to_dir": "out"},
    "files.write": {"to_scope": "raw", "to_name": "new.parquet"},
    "httpapi.download": {"profile": "crm", "path": "v1/orders", "to_scope": "exports",
                         "to_name": "o.json"},
    "httpapi.fetch_all": {"profile": "crm", "path": "v1/orders"},
    "httpapi.fetch_many": {"profile": "crm", "path": "v1/orders", "size": 1},
    "httpapi.fetch_one": {"profile": "crm", "path": "v1/orders"},
    "httpapi.probe": {"profile": "crm"},
    "inbox.capture": {"text": "Call Anna"},
    "inbox.delete": {"captures": ["{waiting}"]},
    "inbox.sort": {"captures": ["{waiting}"], "as_": "task"},
    "inbox.undo": {"run_id": "{before}"},
    "lookups.copy": {"name": "personal:regions"},
    "lookups.doctor": {},
    "lookups.get": {"name": "sizes"},
    "lookups.list": {},
    "lookups.remove": {"name": "sizes"},
    "lookups.search": {"text": "size"},
    "lookups.set": {"name": "more", "data": "one"},
    "mail.download": {"profile": "ann", "to_scope": "exports"},
    "mail.fetch_all": {"profile": "ann", "attachment": "*.csv"},
    "mail.fetch_many": {"profile": "ann", "attachment": "*.csv", "size": 1},
    "mail.fetch_one": {"profile": "ann", "attachment": "*.csv"},
    "mail.list": {"profile": "ann"},
    "mail.probe": {"profile": "ann"},
    "notebook.doctor": {},
    "notebook.open": {},
    "notebook.start": {},
    "notebook.stop": {},
    "parcel.doctor": {},
    # for the owner: of one for someone a cell is warned, and Python shows the cell's own line then
    "parcel.export": {"things": ["{document}"], "for_whom": "me", "to": "{parcels}",
                      "password": PASSPHRASE},
    "parcel.take": {"file": "{sent}"},
    "parcel.undo": {"run_id": "{before}"},
    "pipeline.new": {"name": "fresh", "query": "shop", "profile": "app", "table": "sales.fresh"},
    "pipeline.prepare": {"name": "copied"},
    "pipeline.rename": {"name": "copied", "to": "renamed"},
    "pipeline.run": {"name": "copied"},
    "pipeline.save": {"document": {"schema_version": 1, "name": "another", "steps": [
        {"op": "lake", "args": {"table": "sales.orders"}}]}},
    "query.doctor": {},
    "query.draft": {"of": "{query}", "sql": "SELECT 'more", "base": 1},
    "query.fetch_all": {"name": "shop", "profile": "app"},
    "query.fetch_many": {"name": "shop", "profile": "app", "size": 1},
    "query.fetch_one": {"name": "shop", "profile": "app"},
    "query.forget": {"name": "shop"},
    "query.rename": {"name": "shop", "to": "renamed"},
    "query.save": {"name": "another", "sql": "SELECT 1", "engine": "sqlite"},
    "runs.preset_run": {"name": "raw"},
    "runs.preset_save": {"name": "more", "operation": "storage.show", "params": {"scope": "raw"}},
    "runs.rerun": {"run_id": "{listed}"},
    "runs.cancel": {"run_id": "{job}"},
    "runs.doctor": {},
    "runs.gc": {},
    "schedule.create": {"title": "Review", "day": "2027-01-11", "at": "9:00"},
    "schedule.doctor": {},
    "schedule.import": {"file": "{folder}/days.ics"},
    "schedule.notes": {"entry": "{meeting}"},
    "schedule.put_back": {"entry": "{entry}", "on": "2026-12-31"},
    "schedule.remove": {"entry": "{meeting}"},
    "schedule.undo": {"run_id": "{before}"},
    "schedule.update": {"entry": "{meeting}", "at": "10:00"},
    "sessions.doctor": {},
    "sessions.finish": {"token": "{gone_session}"},
    "storage.add": {"scope": "work/fx", "packages": ["polars"]},
    "storage.approve_secrets": {"scope": "work/fx", "confirm": True},
    "storage.build": {"scope": "work/fx"},
    "storage.command": {"scope": "work/fx", "args": ["python", "--version"]},
    "storage.context": {"scope": "work/fx"},
    "storage.copy_in": {"scope": "raw", "source": "{folder}/new.txt"},
    "storage.create": {"scope": "fresh"},
    "storage.debug": {"scope": "work/fx", "task": "test"},
    "storage.doctor": {},
    "storage.format": {"scope": "work/fx"},
    "storage.gc": {},
    "storage.git": {"scope": "work/fx", "args": ["status"]},
    "storage.lint": {"scope": "work/fx"},
    "storage.lock": {"scope": "work/fx"},
    "storage.mark": {"scope": "raw", "purpose": "What lands."},
    "storage.mkdir": {"scope": "raw", "path": "a/b"},
    "storage.move": {"scope": "exports", "under": "work"},
    "storage.open": {"scope": "work/fx"},
    "storage.outdated": {"scope": "work/fx"},
    "storage.path": {"scope": "raw"},
    "storage.project_reset": {"scope": "work/fx"},
    "storage.project_status": {"scope": "work/fx"},
    "storage.project_update": {"scope": "work/fx"},
    "storage.python_pin": {"scope": "work/fx", "python": "3.12"},
    "storage.remove": {"scope": "work/fx", "packages": ["polars"]},
    "storage.rename": {"scope": "exports", "new": "shipped"},
    "storage.restore": {"trash_id": "{trashed}"},
    "storage.run": {"scope": "work/fx", "task": "test"},
    "storage.search": {"name": "orders"},
    "storage.sync": {"scope": "work/fx"},
    "storage.test": {"scope": "work/fx"},
    "storage.trash": {"scope": "exports"},
    "storage.upgrade": {"scope": "work/fx"},
    "storage.uv": {"scope": "work/fx", "args": ["tree"]},
    "storage.write_file": {"scope": "raw", "path": "a.txt"},
    "tenant.archive": {"name": "beta"},
    "tenant.create": {"name": "gamma"},
    "tenant.overview": {},
    "tenant.promote": {"items": ["query:shop"], "confirm": True},
    "tenant.set_colour": {"name": "acme", "colour": "brown"},
    "tenant.set_promote_words": {"name": "acme", "words": ["Acme"]},
    "tenant.week": {},
    "tenant.unarchive": {"name": "put_away"},
    "tenant.undo_settings": {"name": "acme", "run_id": "{before}"},
    "runtimes.create": {"name": "fresh", "features": ["echo"]},
    "runtimes.doctor": {},
    "runtimes.download": {"features": ["echo"]},
    "runtimes.gc": {},
    "runtimes.install": {"name": "dev", "package": ["requests"]},
    "runtimes.list": {},
    "runtimes.plugins": {},
    "runtimes.remove": {"name": "dev"},
    "runtimes.reset": {"name": "dev"},
    "runtimes.show": {"name": "dev"},
    "runtimes.test": {"name": "dev", "plugin": "echo"},
    "runtimes.uninstall": {"name": "dev", "package": ["requests"]},
    "tenant.use_here": {"name": "personal:mine"},
    "toolkit.bundle": {"names": ["csvdoctor"], "to_scope": "raw"},
    "toolkit.cache": {},
    "toolkit.doctor": {},
    "toolkit.show": {"name": "csvdoctor"},
    "toolkit.verify": {"zip": "{bundle}"},
    "toolkit.zip": {"name": "sqlite", "size": "slim"},
    "toolkit.zip_delete": {"zip": "{zip}"},
    "transfer.download": {"profile": "bank", "dir": "out", "name": "orders.csv",
                          "to_scope": "exports"},
    "transfer.fetch_all": {"profile": "bank", "dir": "out", "name": "orders.csv"},
    "transfer.fetch_many": {"profile": "bank", "dir": "out", "name": "orders.csv", "size": 1},
    "transfer.fetch_one": {"profile": "bank", "dir": "out", "name": "orders.csv"},
    "transfer.list": {"profile": "bank", "dir": "out"},
    "transfer.probe": {"profile": "bank"},
    "vault.add": {"name": "more", "platform": "sqlite", "settings": {"path": "{folder}/app.db"}},
    "vault.archive": {"name": "bank"},
    "vault.copy": {"profile": "crm"},
    "vault.doctor": {},
    "vault.edit": {"name": "crm", "settings": {"login": "basic", "user": "ann"}},
    "vault.export": {"path": "{folder}/v2.tftvault", "passphrase": PASSPHRASE},
    "vault.import": {"path": "{folder}/v.tftvault", "passphrase": PASSPHRASE,
                     "on_conflict": "rename"},
    "vault.test": {"name": "app"},
    "work.add": {"line": "Call Anna fri"},
    "work.create": {"title": "Another"},
    "work.doctor": {},
    "work.initiative_create": {"name": "Another", "goal": "All of it."},
    "work.initiative_link": {"initiative": "{initiative}", "things": ["{document}"]},
    "work.initiative_set_status": {"initiative": "{initiative}", "status": "paused"},
    "work.initiative_unlink": {"initiative": "{initiative}", "things": ["{task}"]},
    "work.initiative_update": {"initiative": "{initiative}", "goal": "More."},
    "work.set_due": {"tasks": ["{task}"], "due": "2027-01-08"},
    "work.set_priority": {"tasks": ["{task}"], "priority": "high"},
    "work.set_status": {"tasks": ["{task}", "{todo}"], "status": "done"},
    "work.undo": {"run_id": "{before}"},
    "work.update": {"task": "{task}", "due": "2027-01-08"},
}  # fmt: skip
# what has to be done just before an operation's call: what an undo takes back, say. `{before}` is
# the run of the last of them
BEFORE: dict[str, list[tuple[str, dict[str, Any]]]] = {
    "artifacts.undo": [("artifacts.describe", {"id": "{artifact}", "text": "Other words."})],
    "backup.take_secret": [("vault.edit", {"name": "crm", "secret": f"{PLANTED}-since"})],
    "day.undo": [("day.seen", {"runs": ["{failed}"]})],
    "day.week_finish": [
        ("inbox.delete", {"captures": "{captures}"}),
        ("work.set_status", {"tasks": ["{todo}"], "status": "dropped"}),
    ],
    "docs.undo": [("docs.set_kind_many", {"docs": ["{document}", "{ticked}"], "kind": "runbook"})],
    "inbox.undo": [("inbox.delete", {"captures": ["{waiting}"]})],
    "parcel.undo": [("parcel.take", {"file": "{sent}"})],
    "runtimes.uninstall": [("runtimes.install", {"name": "dev", "package": ["requests"]})],
    "schedule.undo": [("schedule.remove", {"entry": "{meeting}"})],
    "tenant.undo_settings": [("tenant.set_promote_words", {"name": "acme", "words": ["Acme"]})],
    "work.undo": [("work.set_due", {"tasks": ["{task}"], "due": "2027-01-08"})],
}
# what an operation takes besides its params
VALUES: dict[str, Any] = {
    "dataset.write": pa.table({"id": [1, 2]}),
    "files.write": pa.table({"id": [1, 2]}),
    "storage.write_file": b"text",
}


def shown() -> list[OperationInfo]:
    """Each operation that a person runs and that main knows the params of. A kit's own tests run
    it (`plugins/toolkit/tests/test_every_kit.py`), as its params are in its script."""
    return [o for o in operations() if not (o.hidden or o.child_only or o.late)]


def call_of(operation: str) -> dict[str, Any]:
    if operation in CALLS:
        return CALLS[operation]
    assert operation in CASES, (
        f"{operation} has no call yet, and the sweep makes one of each operation. Add its params: "
        "to CASES in tests/unit/test_reads_only.py when it only reads (`reads_only`), else to "
        "CALLS in tests/unit/sweep/calls.py. In braces is the id of a thing that the level has "
        "(`filled_level` in tests/unit/sweep/level.py), such as {document}."
    )
    case = CASES[operation]
    assert isinstance(case, dict), f"{operation}: {case}"
    return case


def needs_more(operation: str) -> bool:
    """Whether its call needs others before it, or a job that runs: a level of its own."""
    return operation in BEFORE or "{job}" in str(call_of(operation))


def fill(value: Any, ids: dict[str, Any]) -> Any:
    """`value` with what `ids` has for each `{id}` in it; one that is all of a text is as it is."""
    match value:
        case str() if (whole := re.fullmatch(r"{(\w+)}", value)) and whole[1] in ids:
            return ids[whole[1]]
        case str():
            return re.sub(r"{(\w+)}", lambda m: str(ids.get(m[1], m[0])), value)
        case dict():
            return {fill(k, ids): fill(v, ids) for k, v in value.items()}
        case list() | tuple():
            return [fill(v, ids) for v in value]
        case _:
            return value
