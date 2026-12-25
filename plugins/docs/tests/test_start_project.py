"""`docs.start_project`: a project made from a design, with what goes with it, all of it or
nothing. `test_start_stopped.py` has what a kill leaves, `test_start_undo.py` how it is undone, and
`test_start_personal.py` what goes along of personal's."""

from __future__ import annotations

from pathlib import Path
from typing import Any, get_args

import pytest

from toft.contracts import Status
from toft.core.errors import HandlerError
from toft.core.tenant import toft_home
from toft.dispatch import HandlerContext
from toft.storage.configs import ProjectKind
from toft.testing import inline_session
from toft_docs.design_templates import DESIGNS
from toft_docs.start_project import Kind

from .conftest import QUESTIONS, new, ok, refused
from .start_kit import (
    LOST,
    MODULES,
    NAME,
    SECRET,
    begin,
    broken,
    links,
    package,
    projects,
    stage,
    starts_kept,
    state,
    tasks,
)  # fmt: skip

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


def test_nor_the_name_of_a_copy_that_a_warning_names(s):
    id_ = new(s, "Refunds of Ana", kind="design", text=f"## Context\n\nUse {SECRET} there.\n")
    done = begin(s, id_, name="extract")
    (hidden,) = [w.message for w in done.warnings if w.code == "CONTEXT_SECRETS_HIDDEN"]
    assert "designs/refunds-of-ana.md" in hidden
    runs = (toft_home() / "tenants/t/catalogs").glob("runs.sqlite*")
    kept = b"".join(p.read_bytes() for p in runs)
    assert b"CONTEXT_SECRETS_HIDDEN" in kept
    assert b"refunds-of-ana" not in kept and b"Hunter2" not in kept


# -- a step that fails ----------------------------------------------------------------------

STEPS = ("storage.create", "artifacts.relink", "artifacts.set_stage", "work.create_for")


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
    assert done.report["context"] is False
    assert len(tasks(s)) == 2 and stage(s, design) == "building"


def test_the_answer_of_a_design_says_how_a_project_would_start(s, design):
    said = ok(s.dispatch("docs.design_show", doc=design))
    assert (said["project_name"], said["project_kind"]) == (NAME, "component")
    assert said["unfinished_start"] is None
    assert said["edit"] == ok(s.dispatch("docs.show", doc=design))["edit"]


def test_a_start_that_fails_leaves_the_status_failed(s, design, monkeypatch):
    with broken(monkeypatch, "storage.create", after=False, by=LOST):
        assert begin(s, design).status is Status.FAILED


def test_a_name_that_is_taken_between_the_look_and_the_making_is_the_others(s, design, monkeypatch):
    real, seen = HandlerContext.dispatch, []

    def taking(self: HandlerContext, op: str, *args: Any, **kwargs: Any) -> Any:
        if op == "storage.create" and not kwargs.get("dry_run") and not seen:
            seen.append(None)
            with inline_session(modules=MODULES) as other:
                ok(other.dispatch("storage.create", scope=NAME, kind="project"))
        return real(self, op, *args, **kwargs)

    was = stage(s, design), links(s, design)
    monkeypatch.setattr(HandlerContext, "dispatch", taking)
    refused(begin(s, design), "SCOPE_EXISTS")
    assert projects(s) == [NAME] and tasks(s) == [] and starts_kept() == []
    assert (stage(s, design), links(s, design)) == was


def test_more_open_questions_than_tasks_at_once_are_refused_before_anything(s):
    many = "".join(f"- [ ] Question {n}?\n" for n in range(501))
    id_ = new(s, "Orders", kind="design", text=f"## Open questions\n\n{many}")
    refused(begin(s, id_), "INVALID_PARAMS")
    assert projects(s) == [] and starts_kept() == []
    assert ok(s.dispatch("storage.trash_list"))["trash"] == []  # none was made and taken back


def test_the_text_under_a_question_is_looked_at_for_a_secret_too(s):
    text = f"## Open questions\n\n- [ ] Who?\n  With {SECRET}.\n"
    e = refused(begin(s, new(s, "Orders", kind="design", text=text)), "SECRET_IN_TEXT")
    assert "Hunter2" not in e.message + e.hint and projects(s) == []
    assert "the open question on line 3 " in e.message and "--leave-out 3" in e.hint
