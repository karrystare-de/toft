"""`docs.start_project`: a project made from a design, with what goes with it, all of it or
nothing; and what a kill or a failure at any step leaves."""

from __future__ import annotations

import itertools
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, get_args

import pytest

import toft_docs
from toft.contracts import ExecutionResult, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home
from toft.dispatch import HandlerContext
from toft.modules import MODULES as EVERY
from toft.session import Session
from toft.storage.configs import ProjectKind
from toft.testing import inline_session
from toft_docs import clock
from toft_docs.catalog import DocsCatalog
from toft_docs.design_templates import DESIGNS
from toft_docs.start_project import Kind

from .conftest import catalog_file, new, ok, refused

MODULES = (toft_docs.MODULE,)
SECRET = "password=Hunter2-Zx91-marker"
QUESTIONS = """## Context

The reload takes 3 h 40 min.

## Open questions

- [ ] Who owns the vault entry?
  Ana, or Bo.
- [x] Which reader?
- [ ] @ana: how long is a watermark kept?
"""


@pytest.fixture
def design(s) -> str:
    """The id of a design that is agreed on, with two open questions, in one initiative."""
    id_ = new(s, "Orders extract, by SCN", kind="design", text=QUESTIONS)
    for one in ok(s.dispatch("docs.design_show", doc=id_))["checklist"]:
        ok(s.dispatch("docs.design_tick", doc=id_, line=one["line"]))
    moved = s.dispatch("artifacts.set_stage", id=id_, stage="designed")
    assert moved.ok
    billing = s.dispatch("work.initiative_create", name="Billing", goal="Off the old one")
    ok(s.dispatch("work.initiative_link", initiative=ok(billing)["id"], things=[id_]))
    return id_


def begin(s: Session, design: str, **params: Any) -> ExecutionResult:
    return s.dispatch("docs.start_project", doc=design, **params)


def stage(s: Session, id_: str) -> str:
    return ok(s.dispatch("artifacts.get", id=id_))["stage"]


def links(s: Session, id_: str) -> set[tuple[str, str, str]]:
    """Its links, but those to what is put away."""
    found = ok(s.dispatch("artifacts.linked", ids=[id_]))["links"]
    away = ("trashed", "missing")
    return {(x["type"], x["direction"], x["name"]) for x in found if x["status"] not in away}


def tasks(s: Session) -> list[str]:
    return [one["title"] for one in ok(s.dispatch("work.list", status="all"))["tasks"]]


def projects(s: Session) -> list[str]:
    return [x["name"] for x in ok(s.dispatch("storage.list"))["scopes"] if x["kind"] == "project"]


def package(s: Session, name: str) -> dict[str, str]:
    top = Path(ok(s.dispatch("storage.show", scope=name))["path"], ".toft/docs")
    return {p.relative_to(top).as_posix(): p.read_text("utf-8") for p in top.rglob("*.md")}


def state(s: Session, design: str) -> tuple[Any, ...]:
    """What the owner sees of it all."""
    return stage(s, design), sorted(links(s, design)), sorted(tasks(s)), projects(s)


NAME = "orders-extract-by-scn"


# -- what it makes ----------------------------------------------------------------------------


def test_it_makes_the_project_its_link_its_tasks_and_its_context_package(s, design):
    done = ok(begin(s, design))
    assert (done["project"], done["kind"]) == (NAME, "component")
    assert (done["stage_was"], done["stage"]) == ("designed", "building")
    assert [one["line"] for one in done["tasks"]] == [7, 10]
    titles = ["Who owns the vault entry?", "Question: @ana: how long is a watermark kept?"]
    assert [one["title"] for one in done["tasks"]] == titles
    assert (stage(s, design), sorted(tasks(s)), projects(s)) == ("building", sorted(titles), [NAME])
    assert ("implements", "<-", NAME) in links(s, design)
    of_project = {(type_, name) for type_, _, name in links(s, done["project_id"])}
    assert of_project == {
        ("implements", "Orders extract, by SCN"), ("part_of", "Billing"),
        *(("part_of", title) for title in titles),
    }  # fmt: skip
    one = ok(s.dispatch("work.show", task=done["tasks"][0]["id"]))
    assert "Ana, or Bo." in one["description"] and "Orders extract, by SCN" in one["description"]
    assert [x["name"] for x in one["initiatives"]] == ["Billing"]
    files = package(s, NAME)
    assert "The reload takes" in files[f"designs/{NAME}.md"]
    assert "building" in files[f"designs/{NAME}.md"] and "Ana, or Bo." in files["tasks.md"]
    made = ok(s.dispatch("storage.show", scope=NAME))
    assert Path(made["path"], "pyproject.toml").is_file()


def test_a_dry_run_lists_it_all_and_makes_nothing(s, design):
    was = state(s, design)
    said = ok(begin(s, design, dry_run=True))
    assert (said["project"], said["kind"], said["link"]) == (NAME, "component", "implements")
    assert (said["stage_was"], said["stage"]) == ("designed", "building")
    assert len(said["tasks"]) == 2 and said["initiatives"] == ["Billing"]
    assert said["dry_run"] is True and "undo" not in said and "project_id" not in said
    assert state(s, design) == was and starts_kept() == []


def test_a_name_a_kind_and_the_questions_can_be_picked(s, design):
    done = ok(begin(s, design, name="work/orders", kind="library", leave_out=[7]))
    assert (done["project"], done["kind"], done["left_out"]) == ("work/orders", "library", 1)
    assert tasks(s) == ["Question: @ana: how long is a watermark kept?"]
    ok(begin(s, design, name="other", leave_out=[7, 10]))
    assert len(tasks(s)) == 1 and sorted(projects(s)) == ["other", "work/orders"]


def test_the_stage_can_be_kept_and_a_later_one_stays(s, design):
    done = ok(begin(s, design, name="one", keep_stage=True))
    assert (done["stage_was"], done["stage"], stage(s, design)) == ("designed",) * 3
    s.dispatch("artifacts.set_stage", id=design, stage="validated")
    done = ok(begin(s, design, name="two"))
    assert (done["stage_was"], done["stage"], stage(s, design)) == ("validated",) * 3


def test_an_open_checklist_is_warned_of_and_the_questions_are_tasks_now(s):
    id_ = new(s, "Orders", kind="design", text=QUESTIONS)
    done = begin(s, id_)
    assert done.ok and [w.code for w in done.warnings] == ["CHECKLIST_OPEN"]
    assert done.warnings[0].hint


@pytest.mark.parametrize("template", [one.name for one in DESIGNS])
def test_the_kind_follows_the_template(s, template):
    id_ = new(s, "Orders", kind="design", text="## Context\n", template=template)
    kinds = {"data model": "library", "decision record": None}
    kind = kinds.get(template, "component")
    assert ok(s.dispatch("docs.design_show", doc=id_))["project_kind"] == kind
    if kind is None:
        e = refused(begin(s, id_, dry_run=True), "KIND_NEEDED")
        assert "--kind" in e.hint
        kind = "script"
        assert ok(begin(s, id_, kind=kind, dry_run=True))["kind"] == kind
    else:
        assert ok(begin(s, id_, dry_run=True))["kind"] == kind


def test_every_kind_of_project_can_be_picked():
    assert get_args(Kind) == tuple(ProjectKind)


def test_a_long_question_is_cut_as_a_title_and_whole_in_the_task(s):
    asked = "Which " + "very " * 60 + "long one?"
    id_ = new(s, "Orders", kind="design", text=f"## Open questions\n\n- [ ] {asked}\n")
    s.dispatch("docs.start_project", doc=id_)
    (one,) = ok(s.dispatch("work.list"))["tasks"]
    assert len(one["title"]) <= 200 and one["title"].endswith("…")
    assert asked in ok(s.dispatch("work.show", task=one["id"]))["description"]


# -- what it refuses, before it makes anything ------------------------------------------------


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize(
    ("params", "code", "says"),
    [
        ({"name": "taken"}, "SCOPE_EXISTS", ""),
        ({"name": "Not A Name"}, "INVALID_NAME", ""),
        ({"name": "con"}, "INVALID_NAME", ""),
        ({"leave_out": [7, 8]}, "QUESTION_NOT_FOUND", "design-show"),
        ({"base": 99}, "TEXT_CHANGED", "design-show"),
    ],
)
def test_what_can_not_be_made_is_refused_before_anything_is(s, design, params, code, says, dry_run):
    ok(s.dispatch("storage.create", scope="taken"))
    was = state(s, design)
    assert says in refused(begin(s, design, dry_run=dry_run, **params), code).hint
    assert state(s, design) == was and starts_kept() == []


def test_a_title_that_gives_no_name_asks_for_one(s):
    id_ = new(s, "注文", kind="design")
    assert "--name" in refused(begin(s, id_), "NAME_NEEDED").hint
    assert ok(s.dispatch("docs.design_show", doc=id_))["project_name"] is None
    assert begin(s, id_, name="orders").ok


def test_only_a_design_that_is_not_put_away_starts_one(s, personal, design):
    refused(begin(s, new(s, "Plan")), "NOT_A_DESIGN")
    mine = new(personal, "Backoff", kind="design")
    refused(begin(s, f"personal:{mine}"), "PERSONAL_READ_ONLY")
    ok(s.dispatch("artifacts.set_status", id=design, status="archived"))
    assert "unarchive" in refused(begin(s, design), "DESIGN_ARCHIVED").hint
    ok(s.dispatch("docs.delete", doc=design))
    refused(begin(s, design), "DOCUMENT_TRASHED")
    assert projects(s) == []


def test_a_question_that_looks_like_a_secret_is_refused_and_reaches_no_error(s):
    text = f"## Open questions\n\n- [ ] Is it {SECRET}?\n- [ ] Who?\n"
    id_ = new(s, "Orders", kind="design", text=text)
    e = refused(begin(s, id_), "SECRET_IN_TEXT")
    assert "line 3" in e.message and "--leave-out 3" in e.hint
    assert "Hunter2" not in e.message + e.hint and projects(s) == []
    s.dispatch("docs.start_project", doc=id_, leave_out=[3])
    assert tasks(s) == ["Who?"]
    history = (toft_home() / "tenants/t/catalogs/runs.sqlite").read_bytes()
    wal = toft_home() / "tenants/t/catalogs/runs.sqlite-wal"
    history += wal.read_bytes() if wal.exists() else b""
    for word in (b"Hunter2-Zx91", b"Who?"):
        assert word not in history


def test_no_run_and_no_log_holds_the_owners_words(s, design):
    ok(begin(s, design))
    folder = toft_home() / "tenants/t"
    kept = b"".join(p.read_bytes() for p in (folder / "catalogs").glob("runs.sqlite*"))
    kept += b"".join(p.read_bytes() for p in folder.rglob("*.log"))
    assert b"docs.start_project" in kept
    for word in ("vault entry", "watermark", "Orders extract, by SCN", "Ana, or Bo"):
        assert word.encode() not in kept


# -- a step that fails --------------------------------------------------------------------------

STEPS = ("storage.create", "artifacts.relink", "artifacts.set_stage", "work.create_for")


@contextmanager
def broken(
    monkeypatch: pytest.MonkeyPatch, operation: str, *, after: bool, by: BaseException, nth: int = 1
) -> Iterator[None]:
    """The `nth` call of `operation` (but a dry run) fails: before it does anything, or `after` all
    of it."""
    handler = next(h for spec in EVERY for h in spec.handlers if h.name == operation)
    real, calls = handler.on_handle, itertools.count(1)

    def failing(self: Any, request: Any) -> Any:
        if getattr(request.params, "dry_run", False) or next(calls) != nth:
            return real(self, request)
        if after:
            real(self, request)
        raise by

    with monkeypatch.context() as patch:
        patch.setattr(handler, "on_handle", failing)
        yield


LOST = HandlerError(ErrorCategory.RESOURCE, "DISK_FULL", "the disk is full", "Free some room.")


@pytest.mark.parametrize("by", [LOST, KeyboardInterrupt()], ids=["fails", "Ctrl-C"])
@pytest.mark.parametrize("after", [False, True], ids=["before it", "after it"])
@pytest.mark.parametrize("step", STEPS)
def test_when_a_step_fails_nothing_is_made(s, design, monkeypatch, step, after, by):
    was = state(s, design)
    with broken(monkeypatch, step, after=after, by=by):
        if isinstance(by, HandlerError):
            assert refused(begin(s, design), "DISK_FULL").hint.startswith("Free some room.")
        else:
            with pytest.raises(KeyboardInterrupt):
                begin(s, design)
    assert state(s, design) == was and starts_kept() == []
    assert ok(s.dispatch("docs.doctor"))["findings"] == []
    assert ok(begin(s, design))["project"] == NAME  # and it can be done again


def test_a_context_package_that_can_not_be_written_is_a_warning(s, design, monkeypatch):
    with broken(monkeypatch, "storage.context", after=False, by=LOST):
        done = begin(s, design)
    assert done.ok and [w.code for w in done.warnings] == ["CONTEXT_NOT_WRITTEN"]
    assert f"toft storage context {NAME}" in done.warnings[0].hint
    assert len(tasks(s)) == 2 and stage(s, design) == "building"


@pytest.mark.parametrize(("step", "nth"), [("storage.trash", 1), ("artifacts.set_stage", 2)])
def test_what_can_not_be_taken_back_is_said_and_the_doctor_ends_it(
    s, design, monkeypatch, step, nth
):
    was = state(s, design)
    with (
        broken(monkeypatch, "work.create_for", after=False, by=LOST),
        broken(monkeypatch, step, after=False, by=LOST, nth=nth),
    ):
        e = refused(begin(s, design), "DISK_FULL")
    assert "Free some room." in e.hint and "toft docs doctor --repair" in e.hint
    later(monkeypatch)
    assert found_by_doctor(s) == ["START_UNFINISHED"]
    assert "doctor" in refused(begin(s, design), "START_UNFINISHED").hint
    ok(s.dispatch("docs.doctor", repair=True))
    assert state(s, design) == was and starts_kept() == []


# -- a kill --------------------------------------------------------------------------------------


def found_by_doctor(s: Session) -> list[str]:
    return [one["code"] for one in s.dispatch("docs.doctor").report["findings"]]


def later(monkeypatch: pytest.MonkeyPatch, **by: float) -> None:
    """Two minutes later, or `by`."""
    moment = datetime.now(UTC) + timedelta(**(by or {"minutes": 2}))
    monkeypatch.setattr(clock, "now", lambda: moment)
    monkeypatch.setattr("toft_work.clock.now", lambda: moment.astimezone())


def starts_kept() -> list[tuple[Any, ...]]:
    """The starts that are not at their end."""
    with closing(sqlite3.connect(catalog_file())) as con:
        return con.execute("SELECT state FROM starts WHERE state != 'made'").fetchall()


class Kills:
    """Copies of the home as a kill leaves it, after each step of a call: what may have changed one
    of the catalogs, or the project's folder."""

    def __init__(self, to: Path) -> None:
        self.to, self.kept, self.seen = to, dict[str, Path](), set[tuple[Any, ...]]()

    def keep(self, step: str) -> None:
        folder = toft_home() / "tenants/t"
        names = [f for f in (folder / "catalogs").iterdir() if not f.name.startswith("runs")]
        held = tuple(f.read_bytes() for f in sorted(names) if not f.name.endswith("-shm"))
        held += tuple(
            sorted(str(p) for p in (folder / "files").rglob("*") if ".git" not in p.parts)
        )
        if held not in self.seen:
            self.seen.add(held)
            name = f"{len(self.kept)} {step}"
            self.kept[name] = self.to / str(len(self.kept))
            shutil.copytree(toft_home(), self.kept[name], ignore=shutil.ignore_patterns("*-shm"))


@contextmanager
def at_each_step(monkeypatch: pytest.MonkeyPatch, act: Callable[[str], None]) -> Iterator[None]:
    transaction, dispatch = DocsCatalog.transaction, HandlerContext.dispatch

    @contextmanager
    def after_it(catalog: DocsCatalog) -> Iterator[None]:
        with transaction(catalog):
            yield
        act("docs")

    def then(self: HandlerContext, op: str, *args: Any, **kwargs: Any) -> Any:
        result = dispatch(self, op, *args, **kwargs)
        act(op)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(DocsCatalog, "transaction", after_it)
        patch.setattr(HandlerContext, "dispatch", then)
        yield


@contextmanager
def session_in(monkeypatch: pytest.MonkeyPatch, home: Path) -> Iterator[Session]:
    monkeypatch.setenv("TOFT_HOME", str(home))
    with inline_session(modules=MODULES) as s:
        yield s


def repaired(s: Session, design: str) -> tuple[Any, ...]:
    """The state once `toft doctor --repair` ran, as often as it takes, twice at most: the tasks are
    work's to put right, which comes after docs."""
    for _ in range(2):
        for module in ("artifacts", "docs", "storage", "work"):
            s.dispatch(f"{module}.doctor", repair=True)
    for module in ("docs", "work"):
        assert ok(s.dispatch(f"{module}.doctor"))["findings"] == []
    return state(s, design)


def killed(s: Session, design: str, monkeypatch, tmp_path, act: Callable[[], Any]) -> list[Path]:
    kills = Kills(tmp_path / "kills")
    kills.keep("before")
    with at_each_step(monkeypatch, kills.keep):
        act()
    kills.keep("after")
    s.close()
    return kills.kept


def test_after_a_kill_at_any_step_repair_ends_it(s, design, monkeypatch, tmp_path):
    before = state(s, design)
    homes = killed(s, design, monkeypatch, tmp_path, lambda: ok(begin(s, design)))
    assert len(homes) >= 6
    later(monkeypatch)
    ends = {}
    for step, home in homes.items():
        with session_in(monkeypatch, home) as after:
            ends[step] = repaired(after, design)
            if ends[step] != before:
                assert "tasks.md" in package(after, NAME)
    whole = list(ends.values())[-1]
    assert whole != before and projects_of(whole) == [NAME]
    wrong = {step: end for step, end in ends.items() if end not in (before, whole)}
    assert wrong == {}
    # from its first word on, which is before the project, it is gone on with
    steps = [step.split(" ", 1)[1] for step, end in ends.items() if end == whole]
    assert steps[0] == "docs"
    made_by = {"storage.create", "artifacts.relink", "artifacts.set_stage", "work.create_for"}
    assert made_by <= set(steps)


def projects_of(state_: tuple[Any, ...]) -> list[str]:
    return list(state_[-1])


def test_after_a_kill_the_same_call_goes_on(s, design, monkeypatch, tmp_path):
    homes = killed(s, design, monkeypatch, tmp_path, lambda: ok(begin(s, design, leave_out=[7])))
    (made,) = [home for step, home in homes.items() if step.endswith("storage.create")]
    with session_in(monkeypatch, made) as after:
        refused(begin(after, design), "START_RUNNING")  # it may be under way still
        later(monkeypatch)
        assert found_by_doctor(after) == ["START_UNFINISHED"]
        assert ok(after.dispatch("docs.design_show", doc=design))["unfinished_start"] == NAME
        assert "--name" in refused(begin(after, design, name="other"), "START_UNFINISHED").hint
        said = begin(after, design, dry_run=True)
        assert [w.code for w in said.warnings] == ["START_RESUMED"] and said.report["dry_run"]
        done = begin(after, design)
        assert done.ok and [w.code for w in done.warnings] == ["START_RESUMED"]
        assert [one["line"] for one in done.report["tasks"]] == [10]  # as it was asked for then
        assert projects(after) == [NAME] and len(tasks(after)) == 1
        assert ok(after.dispatch("docs.doctor"))["findings"] == []


def test_one_that_took_too_long_is_not_done_twice(s, design, monkeypatch):
    """Repair took it for a killed one, and went on with it in another window."""
    real, waiting = HandlerContext.dispatch, [1]

    def slow(self: HandlerContext, op: str, *args: Any, **kwargs: Any) -> Any:
        result = real(self, op, *args, **kwargs)
        if op == "storage.create" and not kwargs.get("dry_run") and waiting:
            waiting.clear()
            later(monkeypatch)
            with inline_session(modules=MODULES) as other:
                ok(other.dispatch("docs.doctor", repair=True))
        return result

    monkeypatch.setattr(HandlerContext, "dispatch", slow)
    refused(begin(s, design), "START_TAKEN_OVER")
    assert projects(s) == [NAME] and len(tasks(s)) == 2 and stage(s, design) == "building"


def test_a_second_press_while_one_is_under_way_makes_no_second_project(s, design, monkeypatch):
    real, seen = HandlerContext.dispatch, []

    def pressing(self: HandlerContext, op: str, *args: Any, **kwargs: Any) -> Any:
        if op == "storage.create" and not kwargs.get("dry_run") and not seen:
            seen.append(None)
            with inline_session(modules=MODULES) as other:
                seen[0] = begin(other, design, name="second")
        return real(self, op, *args, **kwargs)

    monkeypatch.setattr(HandlerContext, "dispatch", pressing)
    ok(begin(s, design))
    assert "Wait" in refused(seen[0], "START_RUNNING").hint
    assert projects(s) == [NAME]


# -- undo ---------------------------------------------------------------------------------------


def test_undo_takes_all_of_it_back_once(s, design):
    was = state(s, design)
    run = ok(begin(s, design))["undo"]
    done = ok(s.dispatch("docs.undo", run_id=run))
    assert (done["undone"], done["project"], done["tasks"]) == ("docs.start_project", NAME, 2)
    assert state(s, design) == was
    refused(s.dispatch("docs.undo", run_id=run), "CHANGE_NOT_FOUND")
    assert ok(begin(s, design))["project"] == NAME  # its name is free again


def test_a_project_that_comes_back_from_the_trash_after_undo_is_not_the_designs(s, design):
    was = links(s, design)
    ok(s.dispatch("docs.undo", run_id=ok(begin(s, design))["undo"]))
    (item,) = ok(s.dispatch("storage.trash_list"))["trash"]
    ok(s.dispatch("storage.restore", trash_id=item["trash_id"]))
    assert projects(s) == [NAME] and links(s, design) == was


def test_undo_is_refused_once_the_stage_was_changed(s, design):
    run = ok(begin(s, design))["undo"]
    s.dispatch("artifacts.set_stage", id=design, stage="validated")
    after = state(s, design)
    e = refused(s.dispatch("docs.undo", run_id=run), "CHANGED_SINCE")
    assert f"toft storage trash {NAME}" in e.hint and state(s, design) == after
    s.dispatch("artifacts.set_stage", id=design, stage="building")
    ok(s.dispatch("docs.undo", run_id=run))


def test_undo_is_refused_once_a_task_was_changed(s, design, monkeypatch):
    done = ok(begin(s, design))
    after = state(s, design)
    ok(s.dispatch("work.set_status", status="done", tasks=[done["tasks"][0]["id"]]))
    refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGED_SINCE")
    ok(s.dispatch("work.set_status", status="open", tasks=[done["tasks"][0]["id"]]))
    assert state(s, design) == after and starts_kept() == []
    later(monkeypatch, hours=2)
    refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGE_NOT_FOUND")


def test_undo_takes_nothing_back_once_the_tasks_can_not_be(s, design, monkeypatch):
    """Work lets go of what it can undo an hour after the tasks were made, and a refused Undo is
    no new hour of the project alone."""
    done = ok(begin(s, design))
    after = state(s, design)
    later(monkeypatch, minutes=50)
    ok(s.dispatch("work.set_status", status="done", tasks=[done["tasks"][0]["id"]]))
    refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGED_SINCE")
    ok(s.dispatch("work.set_status", status="open", tasks=[done["tasks"][0]["id"]]))
    later(monkeypatch, minutes=70)
    e = refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert "toft storage trash" in e.hint
    assert state(s, design) == after and starts_kept() == []


@pytest.mark.parametrize("change", ["a task", "the time"])
def test_a_killed_undo_that_can_no_longer_begin_leaves_the_project(
    s, design, monkeypatch, tmp_path, change
):
    done = ok(begin(s, design))
    made = state(s, design)
    homes = killed(
        s, design, monkeypatch, tmp_path, lambda: ok(s.dispatch("docs.undo", run_id=done["undo"]))
    )
    begun = {}
    for step, home in homes.items():
        with session_in(monkeypatch, home) as after:
            if starts_kept() and state(after, design) == made:
                begun[step] = home
    assert begun
    for home in begun.values():
        with session_in(monkeypatch, home) as after:
            if change == "a task":
                first = done["tasks"][0]["id"]
                ok(after.dispatch("work.set_status", status="done", tasks=[first]))
                later(monkeypatch)
            else:
                later(monkeypatch, hours=2)
            was = state(after, design)
            repaired(after, design)
            assert state(after, design) == was and starts_kept() == []


def test_after_a_kill_of_the_undo_repair_ends_it(s, design, monkeypatch, tmp_path):
    before = state(s, design)
    run = ok(begin(s, design))["undo"]
    made = state(s, design)
    homes = killed(
        s, design, monkeypatch, tmp_path, lambda: ok(s.dispatch("docs.undo", run_id=run))
    )
    assert len(homes) >= 5
    later(monkeypatch)
    begun, ends = [], []
    for home in homes.values():
        with session_in(monkeypatch, home) as after:
            begun.append(bool(starts_kept()))
            ends.append(repaired(after, design))
    # the first thing it writes is that it is at it: from then on it is taken back
    first = begun.index(True)
    assert ends[:first] == [made] * first and ends[first:] == [before] * (len(ends) - first)


def test_a_restore_forgets_what_can_be_undone(s, design):
    ok(begin(s, design))
    with DocsCatalog(catalog_file()) as catalog:
        catalog.carry_over(None)
        assert catalog.query("SELECT * FROM starts") == []


def test_the_answer_of_a_design_says_how_a_project_would_start(s, design):
    said = ok(s.dispatch("docs.design_show", doc=design))
    assert (said["project_name"], said["project_kind"]) == (NAME, "component")
    assert said["unfinished_start"] is None
    assert said["edit"] == ok(s.dispatch("docs.show", doc=design))["edit"]


def test_a_start_that_fails_leaves_the_status_failed(s, design, monkeypatch):
    with broken(monkeypatch, "storage.create", after=False, by=LOST):
        assert begin(s, design).status is Status.FAILED
