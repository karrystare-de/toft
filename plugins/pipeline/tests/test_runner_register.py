"""A run whose write is committed, and whose new table can't be registered: what the whole of it
says, `dataset.write` included (test_runner_failures.py has the same with a stand-in)."""

from __future__ import annotations

from toft import modules

from .conftest import ok, refused
from .running import chain, ids, run


def test_a_table_that_could_not_be_registered_is_said_to_be_written(lakes, monkeypatch):
    (register,) = (h for m in modules.MODULES for h in m.handlers if h.name == "artifacts.register")

    def full(self, request):
        raise OSError(5, "the disk can't be read")

    steps = (("lake", {"table": "sales.orders"}), ("write", {"table": "sales.n1"}))
    more = ("write", {"table": "sales.n2"})
    ok(lakes.dispatch("pipeline.save", document=chain(*steps, more)))
    with monkeypatch.context() as patched:
        patched.setattr(register, "on_handle", full)
        res = lakes.dispatch("pipeline.run", name="p")
    error = refused(res, "UNEXPECTED_ERROR")
    assert error.hint.startswith("This step's rows are in sales.n1 version 0 all the same")
    assert res.report["writes"] == [{"step": "s2", "table": "sales.n1", "version": 0, "rows": 6}]
    assert res.report["failed"] == "s2" and ids(lakes, "sales.n1") == list(range(6))
    ok(run(lakes, *steps))  # which registers it
    assert "artifact_id" in ok(lakes.dispatch("dataset.show", table="sales.n1"))
