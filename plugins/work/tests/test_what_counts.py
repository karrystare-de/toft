"""What moves an initiative, over every operation that may change something: each one that can
say so is called once with a change and once with none; and none is left without an answer."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from datetime import timedelta
from fnmatch import fnmatchcase
from pathlib import Path

import pyarrow as pa
import pytest

from toft.artifacts.linked import Relink
from toft.contracts import ExecutionResult
from toft.modules import MODULES
from toft.session import Session
from toft.testing import act_before
from toft_docs import clock as docs_clock
from toft_docs.line_tasks import MakeTask
from toft_work.moved import ASKED_FOR, UPKEEP

from .conftest import artifact, initiative, initiatives, link, new, ok, start

type Call = Callable[[Session], ExecutionResult]


RULES = [{"type": "unique", "columns": ["id"]}]


def pipeline(step: str) -> dict:
    steps = [
        {"id": "s1", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []},
        {"id": "s2", "op": "filter", "args": {"expr": step}, "inputs": ["s1"]},
        {"id": "s3", "op": "write", "args": {"table": "sales.clean"}, "inputs": ["s2"]},
    ]
    return {"schema_version": 1, "name": "nightly", "vars": {}, "steps": steps}


def orders(s: Session, *ids: int, **given) -> ExecutionResult:
    rows = pa.table({"id": pa.array(ids, pa.int64())})
    return s.dispatch("dataset.write", rows, table="sales.orders", **given)


def table(s: Session) -> str:
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
    return orders(s, 1, 2).artifacts[0]


def add(source: str) -> Callable[[Session], ExecutionResult]:
    """A query's rows, added to the table."""
    sql = f"SELECT range AS id FROM {source}"
    return call("dataset.write_query", table="sales.orders", mode="append", sql=sql)


def a_pipeline(s: Session) -> str:
    table(s)
    return ok(s.dispatch("pipeline.save", document=pipeline("id > 1")))["id"]


def days_logs(s: Session) -> str:
    """Yesterday's log, with two lines to carry over, and today's: its id."""
    today = docs_clock.now()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(docs_clock, "now", lambda: today - timedelta(days=1))
        before = ok(s.dispatch("docs.daily"))["id"]
        ok(s.dispatch("docs.save", doc=before, text="- [ ] One\n- [ ] Two\n"))
    return ok(s.dispatch("docs.daily"))["id"]


def a_plan(s: Session) -> str:
    """Today's log, with a line to tick: its id."""
    log = ok(s.dispatch("docs.daily"))["id"]
    ok(s.dispatch("docs.save", doc=log, text="- [ ] One\n"))
    return log


def says_orders(s: Session) -> str:
    """A text that says another document's title in plain words: its id."""
    ok(s.dispatch("docs.new", title="Orders"))
    return ok(s.dispatch("docs.new", title="Plan", text="Of orders."))["id"]


def link_orders(s: Session) -> ExecutionResult:
    its = {"to": "Orders", "edit": 1, "start": 3, "end": 9}
    return s.dispatch("docs.link_mention", doc="Plan", **its)


def carry(**given) -> Call:
    return lambda s: s.dispatch("docs.daily_carry", **given)


def document(kind: str) -> Callable[[Session], str]:
    return lambda s: ok(s.dispatch("docs.new", title="Plan", kind=kind))["id"]


ASK = "- [ ] Ask Ana"
ASKS = "## Open questions\n- [ ] Who owns it?\n"


def own_line(s: Session) -> int:
    """The one in the plan's checklist that no template has."""
    lines = ok(s.dispatch("docs.design_show", doc="Plan"))["checklist"]
    return next(one["line"] for one in lines if one["own"])


def library_file(s: Session, data: bytes = b"%PDF-1.4") -> ExecutionResult:
    return s.dispatch("docs.library_put", value=data, name="paper.pdf")


def template(s: Session) -> str:
    return ok(save_template("## One\n")(s))["id"]


def save_template(text: str) -> Call:
    return lambda s: s.dispatch("docs.template_save", template="decision", text=text)


def query(s: Session) -> str:
    return save_query("SELECT 1")(s).artifacts[0]


def save_query(sql: str) -> Call:
    return lambda s: s.dispatch("query.save", name="by_day", sql=sql, engine="sqlite")


def call(operation: str, **params) -> Call:
    return lambda s: s.dispatch(operation, **params)


def in_the_editor(typed: str) -> Call:
    def edit(s: Session) -> ExecutionResult:
        Path(os.environ["TOFT_HOME"], "typed.txt").write_text(typed, encoding="utf-8")
        return s.dispatch("docs.edit", doc="Plan")

    return edit


@pytest.fixture(autouse=True)
def an_editor(monkeypatch, tmp_path) -> None:
    """The person's editor: it adds what is in `typed.txt`, and it is closed."""
    program = tmp_path / "editor.py"
    program.write_text(
        "import sys\nopen(sys.argv[-1], 'a').write(open(sys.argv[1]).read())\n", encoding="utf-8"
    )
    monkeypatch.setattr("toft_docs.editing.at_terminal", lambda: True)
    monkeypatch.setattr("toft_docs.editing.answer", lambda question: "\n")  # it is closed
    monkeypatch.delenv("VISUAL", raising=False)
    typed = Path(os.environ["TOFT_HOME"], "typed.txt")
    monkeypatch.setenv("EDITOR", f'"{sys.executable}" "{program}" "{typed}"')


# The thing that belongs, what changes it, and the same call again: it finds nothing to change.
# None: the operation can't be called without a change.
CASES: dict[str, tuple[Callable[[Session], str], Call, Call | None]] = {
    "work.update": (
        lambda s: new(s, "Load"),
        call("work.update", task="Load", due="2027-01-04"),
        call("work.update", task="Load", due="2027-01-04"),
    ),
    "work.set_status": (
        lambda s: new(s, "Load"),
        call("work.set_status", status="done", tasks=["Load"]),
        call("work.set_status", status="done", tasks=["Load"]),
    ),
    "work.set_due": (
        lambda s: new(s, "Load"),
        call("work.set_due", due="2027-01-04", tasks=["Load"]),
        call("work.set_due", due="2027-01-04", tasks=["Load"]),
    ),
    "work.set_priority": (
        lambda s: new(s, "Load"),
        call("work.set_priority", priority="high", tasks=["Load"]),
        call("work.set_priority", priority="high", tasks=["Load"]),
    ),
    "work.initiative_update": (
        lambda s: new(s, "Load"),
        call("work.initiative_update", initiative="Billing", goal="Off the old one"),
        call("work.initiative_update", initiative="Billing", goal="Off the old one"),
    ),
    "work.initiative_set_status": (
        lambda s: new(s, "Load"),
        call("work.initiative_set_status", initiative="Billing", status="paused"),
        call("work.initiative_set_status", initiative="Billing", status="paused"),
    ),
    "docs.save": (
        document("note"),
        call("docs.save", doc="Plan", text="One"),
        call("docs.save", doc="Plan", text="One"),
    ),
    "docs.edit": (
        document("note"),
        in_the_editor("One"),
        in_the_editor(""),
    ),
    "docs.set_fields": (
        document("decision"),
        call("docs.set_fields", doc="Plan", fields={"status": "accepted"}),
        call("docs.set_fields", doc="Plan", fields={"status": "accepted"}),
    ),
    "docs.set_kind": (
        document("idea"),
        call("docs.set_kind", doc="Plan", kind="design"),
        call("docs.set_kind", doc="Plan", kind="design"),
    ),
    "docs.set_kind_many": (
        document("idea"),
        call("docs.set_kind_many", kind="note", docs=["Plan"]),
        call("docs.set_kind_many", kind="note", docs=["Plan"]),
    ),
    "docs.design_tick": (
        document("design"),
        call("docs.design_tick", doc="Plan", line=1),
        call("docs.design_tick", doc="Plan", line=1),
    ),
    "docs.design_baseline": (
        document("design"),
        call("docs.design_baseline", doc="Plan"),
        call("docs.design_baseline", doc="Plan"),
    ),
    "docs.design_add_line": (
        document("design"),
        call("docs.design_add_line", doc="Plan", text="Ask Ana"),
        None,
    ),
    "docs.design_remove_line": (
        lambda s: ok(s.dispatch("docs.new", title="Plan", kind="design", checklist=ASK))["id"],
        lambda s: s.dispatch("docs.design_remove_line", doc="Plan", line=own_line(s)),
        None,
    ),
    "docs.tick_question": (
        lambda s: ok(s.dispatch("docs.new", title="Plan", kind="note", text=ASKS))["id"],
        call("docs.tick_question", doc="Plan", line=2),
        None,  # one that is ticked is refused
    ),
    "docs.add_sections": (
        lambda s: ok(s.dispatch("docs.new", title="Plan", kind="decision", text="## Context\n"))[
            "id"
        ],
        call("docs.add_sections", doc="Plan"),
        call("docs.add_sections", doc="Plan"),
    ),
    "docs.library_set_source": (
        lambda s: library_file(s).artifacts[0],
        call("docs.library_set_source", file="paper.pdf", source="Ann's mail"),
        call("docs.library_set_source", file="paper.pdf", source="Ann's mail"),
    ),
    "docs.daily": (
        lambda s: ok(s.dispatch("docs.daily"))["id"],
        lambda s: s.dispatch("docs.save", doc=ok(s.dispatch("docs.daily"))["id"], text="One"),
        call("docs.daily"),
    ),
    "docs.daily_carry": (days_logs, carry(lines=[1]), carry(leave=True)),
    "docs.daily_line": (
        lambda s: ok(s.dispatch("docs.daily"))["id"],
        call("docs.daily_line", text="Restarted the slot"),
        None,
    ),
    "docs.template_save": (template, save_template("## Two\n"), save_template("## Two\n")),
    "docs.template_reset": (
        template,
        call("docs.template_reset", template="decision"),
        call("docs.template_reset", template="decision"),
    ),
    "docs.daily_tick": (
        a_plan, call("docs.daily_tick", line=1), call("docs.daily_tick", line=1),
    ),
    "docs.link_mention": (says_orders, link_orders, None),
    "artifacts.set_stage": (
        document("idea"),
        lambda s: s.dispatch("artifacts.set_stage", id=plan(s), stage="researching"),
        lambda s: s.dispatch("artifacts.set_stage", id=plan(s), stage="researching"),
    ),
    "query.save": (query, save_query("SELECT 2"), save_query("SELECT 2")),
    "pipeline.save": (
        a_pipeline,
        call("pipeline.save", document=pipeline("id > 2")),
        call("pipeline.save", document=pipeline("id > 2")),
    ),
    "pipeline.run": (
        a_pipeline,
        call("pipeline.run", name="nightly"),
        call("pipeline.run", name="nightly", dry_run=True),
    ),
    "dataset.write": (
        table,
        lambda s: orders(s, 3, mode="append"),
        lambda s: orders(s, mode="append"),
    ),
    "dataset.write_query": (table, add("range(3)"), add("range(0)")),
    "dataset.contract": (
        table,
        call("dataset.contract", table="sales.orders", rules=RULES),
        call("dataset.contract", table="sales.orders", rules=RULES),
    ),
}  # fmt: skip
# What makes a new thing, which was in no initiative before.
MAKES = {
    "docs.add", "docs.library_add", "docs.library_put", "docs.make_task", "docs.new",
    "docs.start_project", "pipeline.new", "storage.create", "work.add", "work.create",
    "work.create_for", "work.initiative_create",
}  # fmt: skip
# What only another module calls, once it has changed something: a pipeline's run, for a table its
# job wrote (`tests/unit/runtimes/test_pipeline_jobs.py`).
CALLED_FOR_A_CHANGE = {"dataset.register"}
# What says of no artifact that it changed it.
NAMES_NOTHING = (
    "dataset.download",
    "db.*", "docs.draft", "docs.place", "files.*", "httpapi.*", "lookups.*", "mail.*",
    "pipeline.prepare", "query.draft", "query.forget", "query.remember",
    "storage.add",
    "storage.approve_secrets", "storage.build", "storage.clear_begun", "storage.command",
    "storage.context", "storage.copy_in",
    "storage.debug", "storage.format", "storage.git", "storage.lock", "storage.mkdir",
    "storage.project_reset", "storage.project_update", "storage.python_pin", "storage.remove",
    "storage.run", "storage.sync", "storage.upgrade", "storage.uv", "storage.write_file",
    "storage.write_files", "storage.write_staged", "transfer.*",
    "toolkit.[!g]*", "toolkit.g[!c]*", "toolkit.gc?*",  # each but toolkit.gc, which is upkeep
)  # fmt: skip


def plan(s: Session) -> str:
    return ok(s.dispatch("docs.show", doc="Plan"))["id"]


def moves(s: Session) -> list[tuple[str, str | None]]:
    """Its last moves; the list says the last as the page does."""
    one = initiative(s, "Billing")
    (line,) = initiatives(s)
    assert (line["moved"], line["moved_at"]) == (one["moved"], one["moved_at"])
    return [(move["what"], move["run_id"]) for move in one["moves"]]


@pytest.mark.parametrize("operation", CASES)
def test_a_change_moves_it_and_the_same_again_does_not(s, operation):
    thing, change, nothing = CASES[operation]
    start(s, "Billing")
    link(s, "Billing", thing(s))
    was = moves(s)
    result = change(s)
    assert result.ok, result.errors
    after = moves(s)
    assert len(after) == len(was) + 1, "the change moved nothing"
    if nothing is not None:
        again = nothing(s)
        assert again.ok, again.errors
        assert moves(s) == after, "it moved with nothing changed"


def test_every_operation_has_its_answer():
    """An operation of yours that is in none of these: say in `toft_work.moved.UPKEEP` that it is
    no work on a thing, or give it a case here, or a place among those that make or name none."""
    unknown = []
    for one in (handler for spec in MODULES for handler in spec.handlers):
        if one.safety_tier == "S0":
            continue
        answers = [
            one.name in CASES,
            one.name in MAKES,
            one.name in CALLED_FOR_A_CHANGE,
            any(fnmatchcase(one.name, name) for name in NAMES_NOTHING),
            any(fnmatchcase(one.name, name) for name, report in UPKEEP.items() if not report)
            and one.name not in ASKED_FOR,
        ]
        if sum(answers) != 1:
            unknown.append((one.name, answers))
    assert unknown == []


def test_a_capture_that_is_sorted_into_one_says_so_once_and_as_what_it_is(s, clock, monkeypatch):
    start(s, "Billing")
    captured = [ok(s.dispatch("inbox.capture", text=text))["id"] for text in ("Bo", "Load failed")]
    clock.move(seconds=1)
    ok(s.dispatch("inbox.sort", captures=captured[:1], as_="note", initiative="Billing"))
    assert [what for what, _ in moves(s)] == ["Bo belongs to it now", "Bo was made", "Made"]
    act_before(monkeypatch, Relink, "run", lambda: clock.move(seconds=1))  # its next step
    ok(s.dispatch("inbox.sort", captures=captured[1:], as_="problem", initiative="Billing"))
    assert [what for what, _ in moves(s)][:2] == [
        "Load failed belongs to it now",
        "Load failed changed",
    ]


def test_a_task_that_was_done_before_does_not_move_beside_another(s):
    start(s, "Billing")
    start(s, "Reports")
    there, other = new(s, "Load"), new(s, "Look")
    link(s, "Billing", there)
    link(s, "Reports", other)
    ok(s.dispatch("work.set_status", status="done", tasks=[there]))
    was = initiative(s, "Billing")["moves"]
    both = s.dispatch("work.set_status", status="done", tasks=[there, other])
    assert ok(both)["changed"] == 1 and both.artifacts == (other,)
    assert initiative(s, "Billing")["moves"] == was
    assert initiative(s, "Reports")["moved"] == "“Look” is done"
    # `@last` is still the task that was named, when none of them changed
    assert s.dispatch("work.set_status", status="done", tasks=[there]).artifacts == (there,)


def test_a_stage_moves_it_whichever_way_it_is_set(s):
    start(s, "Billing")
    link(s, "Billing", document("idea")(s))
    said = []
    for way, stage in ((True, "researching"), (False, "designed"), (True, "designed")):
        if way:
            ok(s.dispatch("docs.set_fields", doc="Plan", fields={"stage": stage}))
        else:
            artifact(s, "set_stage", id=plan(s), stage=stage)
        said.append([what for what, _ in moves(s)].count("Plan changed"))
    assert said == [1, 2, 2]  # the last one found it at that stage


def test_the_first_stage_of_a_new_document_is_its_making(s, clock):
    """`docs.new` sets it through the artifacts module: a run of toft's own, not of yours."""
    start(s, "Billing")
    id_ = document("idea")(s)
    clock.move(seconds=1)
    link(s, "Billing", id_)
    assert [what for what, _ in moves(s)][:2] == ["Plan belongs to it now", "Plan was made"]


def test_what_happened_in_one_moment_is_told_whole_and_in_its_order(s):
    start(s, "Billing")
    id_ = document("note")(s)
    ok(s.dispatch("work.initiative_set_status", initiative="Billing", status="paused"))
    link(s, "Billing", id_)
    said = [what for what, _ in moves(s)]
    assert said == ["Plan belongs to it now", "Set to paused", "Plan was made", "Made"]
    (line,) = initiatives(s)
    assert line["moved"] == said[0]


def test_what_is_put_back_as_it_was_moves_it(s):
    """An earlier text of a query, or an earlier pipeline, is the latest again: no new revision,
    but another one than before."""
    start(s, "Billing")
    link(s, "Billing", query(s), a_pipeline(s))
    ok(save_query("SELECT 2")(s))
    ok(s.dispatch("pipeline.save", document=pipeline("id > 2")))
    was = len(moves(s))
    back = [save_query("SELECT 1")(s), s.dispatch("pipeline.save", document=pipeline("id > 1"))]
    assert [(ok(one)["new"], ok(one)["changed"]) for one in back] == [(False, True)] * 2
    assert [what for what, _ in moves(s)[:2]] == ["nightly changed", "by_day changed"]
    assert len(moves(s)) == min(was + 2, 7)


def test_a_library_file_that_is_there_already_or_gets_another_title_moves_nothing(s, tmp_path):
    start(s, "Billing")
    link(s, "Billing", library_file(s).artifacts[0])
    was = moves(s)
    assert "paper.pdf was added" in [what for what, _ in was]
    (tmp_path / "same.pdf").write_bytes(b"%PDF-1.4")
    for upkeep in (
        library_file(s),
        s.dispatch("docs.library_add", file=str(tmp_path / "same.pdf")),
        s.dispatch("docs.library_rename", file="paper.pdf", to="Paper"),
        s.dispatch("docs.library_delete", file="Paper"),
        s.dispatch("docs.library_restore", file="Paper"),
    ):
        assert ok(upkeep) and [run for _, run in moves(s)] == [run for _, run in was]


def test_a_line_that_became_a_task_says_so_of_both(s, clock, monkeypatch):
    start(s, "Billing")
    text = "- [ ] Ask\n"
    link(s, "Billing", ok(s.dispatch("docs.new", title="Plan", kind="note", text=text))["id"])
    was = [what for what, _ in moves(s)]
    ok(s.dispatch("docs.make_task", doc="Plan"))  # it only lists them
    assert [what for what, _ in moves(s)] == was
    clock.move(seconds=1)
    # the task is made first, and a moment later its link is written
    act_before(monkeypatch, MakeTask, "linked", lambda: clock.move(seconds=1))
    ok(s.dispatch("docs.make_task", doc="Plan", line=1))
    assert [what for what, _ in moves(s)] == ["Plan changed", "“Ask” was added", *was]


def test_a_tick_that_is_taken_back_moved_nothing(s):
    start(s, "Billing")
    link(s, "Billing", document("design")(s))
    was = moves(s)
    ticked = s.dispatch("docs.design_tick", doc="Plan", line=1)
    assert moves(s)[0] == ("Plan changed", ticked.run_id)
    ok(s.dispatch("docs.undo", run_id=ticked.run_id))
    assert moves(s) == was


def test_a_table_that_is_emptied_or_dropped(s):
    start(s, "Billing")
    link(s, "Billing", table(s))
    ok(orders(s, mode="overwrite"))
    assert moves(s)[0][0] == "sales.orders was written"
    dropped = s.dispatch("dataset.drop", table="sales.orders")  # to the trash, as any thing goes
    assert dropped.ok and dropped.run_id not in [run for _, run in moves(s)]


def test_the_notebook_of_a_new_pipeline_was_made_for_it(s, clock):
    start(s, "Billing")
    ok(s.dispatch("storage.create", scope="raw"))
    ok(s.dispatch("storage.create", scope="sales", kind="lake"))
    ok(s.dispatch("storage.write_file", b"code\nEUR\n", scope="raw", path="rates.csv"))
    its = {"scope": "raw", "file": "rates.csv", "table": "sales.rates"}
    (notebook,) = s.dispatch("pipeline.new", name="rates", **its).artifacts
    clock.move(seconds=1)
    link(s, "Billing", notebook)
    said = [what for what, _ in moves(s)][:2]
    assert said == ["rates.ipynb belongs to it now", "rates.ipynb was made"]
