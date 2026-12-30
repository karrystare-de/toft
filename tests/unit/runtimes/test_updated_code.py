"""toft is updated while a job runs, or a session is open: its code on disk is not the code that
runs any more."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from toft.testing import ok

from .kernels import session
from .test_stopped_writes import LOAD, rows, shop  # noqa: F401  # a fixture

# toft's own worker, that notes each module of toft's or a plugin's asked for once a call has begun
WATCHED = """
import json, pathlib, runpy, sys
from toft.dispatch import Dispatcher
real, late = Dispatcher.dispatch, []
class Notes:
    def find_spec(self, name, path=None, target=None):
        if name.startswith("toft"):
            late.append(name)
sys.argv[1:] = []
def dispatch(self, *args, **kwargs):
    began = not any(isinstance(f, Notes) for f in sys.meta_path)
    if began:
        sys.meta_path.insert(0, Notes())
    try:
        return real(self, *args, **kwargs)
    finally:
        if began:
            pathlib.Path({late!r}).write_text(json.dumps(late))
Dispatcher.dispatch = dispatch
runpy.run_module("toft.worker", run_name="__main__")
"""
CALLS: dict[str, tuple[str, dict[str, Any]]] = {
    "a load": ("db.fetch_all", LOAD),
    "a merge": ("db.fetch_all", LOAD | {"mode": "merge", "keys": ["id"]}),
    "files": ("files.fetch_all", {"scope": "raw", "name": "*.csv", "to": "sales.files"}),
    "names": ("db.load_names", {"profile": "shop"}),
    "a look": ("dataset.stats", {"table": "sales.orders"}),
}


def test_a_job_imports_nothing_of_toft_s_once_its_call_has_begun(shop, tmp_path):  # noqa: F811
    late = tmp_path / "late.json"
    found = {}
    with session(worker=WATCHED.format(late=str(late))) as s:
        folder = Path(ok(s.dispatch("storage.create", scope="raw")).report["path"])
        (folder / "in.csv").write_text("id\n7\n", encoding="utf-8")
        for what, (operation, params) in CALLS.items():
            late.unlink(missing_ok=True)
            ok(s.dispatch(operation, **params))
            found[what] = json.loads(late.read_text())
    assert found == dict.fromkeys(found, [])
