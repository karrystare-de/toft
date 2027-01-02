"""What a refusal says that nobody typed. "Did you mean `Call Lena`?" names a title of the owner's,
and so does what tells apart the things that the first part of an id names. Who called sees it, in
the terminal and in the console; run history and the log keep it in no run that the call made. So
each param that takes a thing by its title is given one a letter off here."""

from __future__ import annotations

import dataclasses
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult
from toft.core.errors import HandlerError
from toft.core.params import describe
from toft.core.tenant import toft_home
from toft.modules import MODULES
from toft.session import Session
from toft.testing import inline_commands, inline_session, run_cli

WORD = "Zqsecret"  # in every title there is, and in nothing that a call is given
TYPED = "Zqsecrit"
PLAN, FILE, TASK, INITIATIVE, MEETING, NOTE, VIEW = (
    "plan of the move", "paper", "task to do", "initiative", "meeting", "note", "view of all",
)  # fmt: skip
# what a param says that it takes, where that is a thing with a title -> one of those
TITLED = {
    "artifact": PLAN, "context_personal": PLAN, "design_personal": PLAN, "document": PLAN,
    "initiative": INITIATIVE, "library_file": FILE, "personal_thing": PLAN,
    "schedule_entry": MEETING, "waiting": NOTE, "work_task": TASK,
}  # fmt: skip
# and each other param that a thing is looked up by all the same
TITLED_TOO = {
    "artifacts.touch.ids": PLAN, "artifacts.views.name": VIEW, "docs.unfinished.id": PLAN,
    "inbox.capture.about": PLAN, "inbox.capture_file.about": PLAN, "inbox.sort.about": PLAN,
    "schedule.create.about": PLAN, "schedule.read.entry": MEETING, "schedule.update.about": PLAN,
    "tenant.made_from.id": PLAN,
}  # fmt: skip
# what else a call needs before it looks for the thing; in braces an id of `_filled`
NEEDS: dict[str, dict[str, Any]] = {
    "artifacts.describe": {"text": "x"},
    "artifacts.link": {"source": "{task}", "type": "related_to", "target": "{task}"},
    "artifacts.rename": {"name": "x"},
    "artifacts.set_classification": {"level": "internal"},
    "artifacts.set_stage": {"stage": "designed"},
    "artifacts.set_status": {"id": "{plan}", "status": "archived"},
    "artifacts.set_status.superseded_by": {"status": "superseded"},
    "artifacts.tag": {"tags": ["x"]},
    "artifacts.tag_many": {"tags": ["x"]},
    "artifacts.untag": {"tags": ["x"]},
    "artifacts.untag_many": {"tags": ["x"]},
    "artifacts.views": {"action": "pin"},
    "docs.design_add_line": {"text": "x"},
    "docs.design_remove_line": {"line": 1},
    "docs.design_tick": {"line": 1},
    "docs.library_put_back": {"path": "{path}"},
    "docs.library_rename": {"to": "x"},
    "docs.library_set_source": {"source": "x"},
    "docs.name_version": {"of_version": 1, "name": "x"},
    "docs.new": {"title": "x"},
    "docs.rename": {"to": "x"},
    "docs.set_fields": {"fields": {"owner": "x"}},
    "docs.set_kind": {"kind": "note"},
    "docs.set_kind_many": {"kind": "note"},
    "docs.start_project.bring": {"doc": "{design}"},
    "docs.tick_question": {"line": 1},
    "inbox.capture": {"text": "x"},
    "inbox.capture_file": {"value": b"x", "name": "x.txt"},
    "inbox.sort": {"captures": ["{note}"], "as_": "task"},
    "parcel.export": {"for_whom": "me", "to": "{folder}"},
    "parcel.plan": {"for_whom": "me"},
    "schedule.create": {"title": "x", "day": "fri", "at": "9:00"},
    "schedule.put_back": {"on": "2027-01-08"},
    "schedule.update": {"entry": "{meeting}", "at": "10:00"},
    "storage.context": {"scope": "work/fx"},
    "work.add": {"line": "x"},
    "work.add_refused": {"line": "x"},
    "work.create": {"title": "x"},
    "work.initiative_link": {"initiative": "{initiative}", "things": ["{task}"]},
    "work.initiative_set_status": {"status": "paused"},
    "work.initiative_unlink": {"initiative": "{initiative}", "things": ["{task}"]},
    "work.initiative_update": {"goal": "x"},
    "work.set_due": {"due": "fri"},
    "work.set_priority": {"priority": "high"},
    "work.set_status": {"status": "waiting"},
    "work.update": {"task": "{task}", "due": "fri"},
}
# those whose refusal names nothing close; a call of theirs may have been told a title all the same
SAY_NONE = {
    "docs.edit.doc",  # it opens an editor, which no test has
    "inbox.capture.about", "inbox.capture_file.about",  # a warning: the thing is kept already
    "runs.counts.artifact", "runs.list.artifact",  # a whole id
    "work.add_refused.initiative", "work.add_refused.parent",  # says it to the Inbox alone
    "work.initiative_link.things", "work.initiative_unlink.things",  # what else to do
}  # fmt: skip


@pytest.fixture(scope="module")
def filled(tmp_path_factory) -> Iterator[tuple[Path, Session, dict[str, str]]]:
    """Tenant t and personal, with a thing of each kind that has a title, and the ids of t's."""
    folder = tmp_path_factory.mktemp("hints")
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("TOFT_HOME", str(folder / "toft_home"))
        with inline_session() as s, inline_session("personal") as personal:
            ids, theirs = _filled(s, folder, WORD), _filled(personal, folder, f"{WORD} own")
            project = _made(s, "storage.create", scope="work/fx", kind="project")
            for source in (project, ids["design"]):
                target = f"personal:{theirs['plan']}"
                _made(s, "artifacts.link", source=source, type="related_to", target=target)
            _made(s, "storage.context", scope="work/fx", bring=[theirs["plan"]])
            yield folder / "toft_home", s, ids


@pytest.fixture
def level(filled, monkeypatch) -> tuple[Session, dict[str, str]]:
    home, s, ids = filled
    monkeypatch.setenv("TOFT_HOME", str(home))
    return s, ids


def _made(s: Session, operation: str, **params: Any) -> str:
    return next(iter(s.dispatch(operation, **params).raise_for_error().artifacts), "")


def _filled(s: Session, folder: Path, word: str) -> dict[str, str]:
    file, out = folder / f"{word} {FILE}", folder / "out"
    file.write_text(word, "utf-8")
    out.mkdir(exist_ok=True)
    view = {"action": "save", "name": f"{word} {VIEW}", "filter": {"type": "task"}}
    _made(s, "artifacts.views", **view)
    meeting = {"title": f"{word} {MEETING}", "day": "2027-01-08", "at": "9:00"}
    larger = {"name": f"{word} {INITIATIVE}", "goal": "all of it"}
    return {
        "path": str(file),
        "folder": str(out),
        "plan": _made(s, "docs.new", title=f"{word} {PLAN}"),
        "design": _made(s, "docs.new", title=f"{word} design", template="data pipeline"),
        "file": _made(s, "docs.library_add", file=str(file)),
        "task": _made(s, "work.create", title=f"{word} {TASK}"),
        "initiative": _made(s, "work.initiative_create", **larger),
        "meeting": _made(s, "schedule.create", **meeting),
        "note": _made(s, "inbox.capture", text=f"{word} {NOTE}"),
    }


def titled() -> dict[str, str]:
    """Each param that takes a thing by its title, and one that there is."""
    found = dict(TITLED_TOO)
    for handler in (h for spec in MODULES for h in spec.handlers if not h.child_only):
        try:
            fields = describe(handler.params_cls)
        except HandlerError:  # a kit of the checkout that is not ready to be called
            continue
        for one in fields:
            if one.complete in TITLED:
                found[f"{handler.name}.{one.name}"] = TITLED[one.complete]
    return found


def call(level, param: str, typed: str) -> ExecutionResult:
    s, ids = level
    operation, _, name = param.rpartition(".")
    handler = next(h for spec in MODULES for h in spec.handlers if h.name == operation)
    kind = next(str(f.type) for f in dataclasses.fields(handler.params_cls) if f.name == name)
    needs = {**NEEDS.get(operation, {}), **NEEDS.get(param, {})}
    given = {k: _with(v, ids) for k, v in needs.items()}
    return s.dispatch(operation, **given | {name: [typed] if "list[" in kind else typed})


def _with(value: Any, ids: dict[str, str]) -> Any:
    if isinstance(value, list):
        return [_with(one, ids) for one in value]
    return value.format(**ids) if isinstance(value, str) else value


def said(result: ExecutionResult) -> str:
    return " ".join(f"{one.message} {one.hint}" for one in (*result.errors, *result.warnings))


def history() -> set[str]:
    """What run history keeps that holds a title: its rows, whatever they are of."""
    path = toft_home() / "tenants" / "t" / "catalogs" / "runs.sqlite"
    with closing(sqlite3.connect(path)) as db:
        return {row for row in db.iterdump() if WORD in row}


@pytest.mark.parametrize("param", titled())
def test_a_title_that_a_hint_names_is_seen_and_not_kept(level, param):
    name, before = titled()[param], history()
    seen = [
        said(call(level, param, typed))
        for typed in (f"{TYPED} {name}", f"personal:{TYPED} own {name}")
    ]
    assert (f"Did you mean `{WORD} " in seen[0] or f"`personal:{WORD} " in seen[1]) == (
        param not in SAY_NONE
    ), seen
    assert history() == before


def test_nor_are_the_titles_of_those_that_the_first_part_of_an_id_names():
    with inline_session() as s:
        ids = [_made(s, "docs.new", title=f"{WORD} {n}") for n in "ab"]
        seen = said(s.dispatch("artifacts.get", id="01"))
        assert all(f"{id_} (document {WORD} {n})" in seen for id_, n in zip(ids, "ab", strict=True))
        meeting = {"title": "x", "day": "fri", "at": "9:00", "about": ["01"]}
        assert f"(document {WORD} a)" in said(s.dispatch("schedule.create", **meeting))
        with inline_session("personal") as personal:
            _made(personal, "docs.new", title=f"{WORD} c")
            _made(personal, "docs.new", title=f"{WORD} d")
        seen = said(s.dispatch("artifacts.get", id="personal:01"))
        assert f"(document personal:{WORD} c)" in seen and f"(document personal:{WORD} d)" in seen
        assert history() == set()


# what names a thing by its id, and is refused with its title -> how that is said
REFUSED: dict[str, tuple[dict[str, Any], str]] = {
    "artifacts.remove": ({"id": "{plan}"}, f"document '{WORD} {PLAN}' belongs to the docs module"),
    "artifacts.views": (
        {"action": "unpin", "id": "{task}"}, f"(task {WORD} {TASK}) is not pinned"
    ),
    "artifacts.set_status": (
        {"id": "{put_away}", "status": "active"}, f"document '{WORD} twice' already exists"
    ),
    "work.initiative_create": (  # which is told of its own in artifacts' run
        {"name": f"{WORD.lower()} {INITIATIVE}", "goal": "x"}, "another initiative has that name"
    ),
}  # fmt: skip


@pytest.mark.parametrize("operation", REFUSED)
def test_nor_the_title_of_what_was_named_by_its_id_or_in_other_letters(level, operation):
    s, ids = level
    if operation == "artifacts.set_status":
        ids["put_away"] = _made(s, "docs.new", title=f"{WORD} twice")
        _made(s, "docs.archive", doc=ids["put_away"])
        _made(s, "docs.new", title=f"{WORD.lower()} TWICE")
    before, (given, says) = history(), REFUSED[operation]
    refused = s.dispatch(operation, **{k: _with(v, ids) for k, v in given.items()})
    assert not refused.ok and says in said(refused)
    assert history() == before


def test_a_terminal_shows_the_title_that_history_does_not_keep(level, capsys, monkeypatch):
    before = history()
    inline_commands(monkeypatch)
    asked = ("--tenant", "t", "artifacts", "get", f"{TYPED} {PLAN}")
    code, _, err = run_cli(asked, capsys, monkeypatch)
    assert code == 3 and f"Did you mean `{WORD} {PLAN}`? Find them" in " ".join(err.split())
    assert history() == before
