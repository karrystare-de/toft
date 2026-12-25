"""What of personal's goes into a tenant's project folder (`storage.context`): nothing the owner did
not pick for that very project, no title either, and what they picked again at each refresh."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import inline_session

from .test_context import MODULES, files, link, new, ok, refused, write

NOTE, TASK, WORDS = "Zanzibar salary talk", "Quokka raise", "Xylophone words"
LEFT = "CONTEXT_PERSONAL_LEFT_OUT"


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=MODULES) as session:
        yield session


@pytest.fixture
def project(s) -> Path:
    return Path(ok(s.dispatch("storage.create", scope="orders", kind="project"))["path"])


@pytest.fixture
def mine(s) -> tuple[str, str]:
    """A document and a task of personal's, by the ids a tenant names them by."""
    with inline_session("personal", modules=MODULES) as personal:
        note = new(personal, NOTE, f"{WORDS} of a document\n")
        task = ok(personal.dispatch("work.create", title=TASK, description=f"{WORDS} of a task"))
    return f"personal:{note}", f"personal:{task['id']}"


@pytest.fixture
def linked(s, project, mine) -> tuple[str, str]:
    for one in mine:
        link(s, "orders", "references", one)
    return mine


def held(project: Path) -> str:
    """Every byte under the project's folder, git's and the names of the files too."""
    parts = [f"{p.relative_to(project)}\n".encode() + p.read_bytes()
             for p in project.rglob("*") if p.is_file()]  # fmt: skip
    return b"\n".join(parts).decode("utf-8", "replace").lower()


def holds(project: Path) -> tuple[bool, bool]:
    """Whether anything of the document, and of the task, is in the project's folder."""
    found = held(project)
    note = any(words in found for words in ("zanzibar", "of a document"))
    return note, any(words in found for words in ("quokka", "of a task"))


def left(result: ExecutionResult) -> list[str]:
    """The titles that the call says it left out."""
    assert result.status is Status.SUCCESS, result.errors
    assert [w.code for w in result.warnings] == ([LEFT] if result.report[OUT] else [])
    return [one["title"] for one in result.report[OUT]]


OUT = "personal_left_out"


def test_what_is_not_picked_leaves_no_byte_and_is_said_by_name(s, project, linked):
    done = write(s)
    assert left(done) == [NOTE, TASK] and done.report["personal"] == []
    assert holds(project) == (False, False)
    (said,) = done.warnings
    assert NOTE in said.message and TASK in said.message and "2 documents and tasks" in said.message
    assert f'toft storage context orders --bring "{NOTE}"' in said.hint
    index = files(project)["README.md"]
    assert "2 more of what is linked is the owner's own" in index
    kept = (toft_home() / "tenants/t/catalogs/runs.sqlite").read_bytes()
    assert LEFT.encode() in kept and b"Zanzibar" not in kept and b"Quokka" not in kept


def test_what_is_picked_is_copied_marked_and_brought_again(s, project, linked):
    done = write(s, bring=[NOTE, f"personal:{TASK}"])
    assert left(done) == [] and [one["title"] for one in done.report["personal"]] == [NOTE, TASK]
    for _ in range(2):  # and at the next refresh, with no word of it
        found = files(project)
        copy, tasks = found["documents/zanzibar-salary-talk.md"], found["tasks.md"]
        for text, words in ((copy, "of a document"), (tasks, "of a task")):
            assert words in text and "**Personal.**" in text.split(words)[0]
        assert copy.index("**Personal.**") < 400  # in its first lines
        assert left(write(s)) == []


def test_one_that_is_linked_since_is_not_brought_by_a_refresh(s, project, mine):
    link(s, "orders", "references", mine[0])
    assert left(write(s, bring=[NOTE])) == []
    link(s, "orders", "references", mine[1])
    assert left(write(s)) == [TASK] and holds(project) == (True, False)


def test_one_is_taken_out_again_and_its_copy_goes(s, project, linked):
    write(s, bring=[NOTE, TASK])
    assert left(write(s, take_out=[NOTE])) == [NOTE] and holds(project) == (False, True)
    assert left(write(s)) == [NOTE] and holds(project) == (False, True)
    refused(write(s, take_out=[NOTE]), "PERSONAL_NOT_LINKED")  # it is not there


def test_one_that_is_unlinked_is_no_longer_picked(s, project, mine):
    link_id = link(s, "orders", "references", mine[0])
    write(s, bring=[NOTE])
    ok(s.dispatch("artifacts.unlink", link_id=link_id))
    assert left(write(s)) == [] and holds(project) == (False, False)
    link(s, "orders", "references", mine[0])
    assert left(write(s)) == [NOTE]


def test_the_original_of_a_copy_stays_picked_while_the_owner_links_it_themself(s, project):
    """Its own link to the copy that Use here made says nothing: the tenant has that text. So a
    pick of the original stands on the owner's link, and goes with it, as any other's."""
    with inline_session("personal", modules=MODULES) as personal:
        original = f"personal:{new(personal, NOTE, f'{WORDS} of a document', kind='design')}"
    copy = ok(s.dispatch("tenant.use_here", name=original, to="Extract"))["id"]
    link(s, "orders", "implements", copy)
    assert left(write(s)) == [] and "owner's own" not in files(project)["README.md"]
    by_hand = link(s, copy, "references", original)
    assert left(write(s, bring=[NOTE])) == []
    assert "designs/zanzibar-salary-talk.md" in files(project)
    assert left(write(s)) == [] and "designs/zanzibar-salary-talk.md" in files(project)
    ok(s.dispatch("artifacts.unlink", link_id=by_hand))
    done = write(s)
    assert left(done) == [] and done.report["personal"] == []
    assert "designs/zanzibar-salary-talk.md" not in files(project)
    assert "designs/extract.md" in files(project)  # the text is there, as the tenant's own


def test_one_that_cannot_be_read_just_now_is_said_and_stays_picked(s, project, mine):
    design = new(s, "Orders extract", kind="design")
    link(s, "orders", "implements", design)
    link(s, design, "references", mine[0])
    write(s, bring=[NOTE])
    kept = toft_home() / "tenants/personal/catalogs/artifacts.sqlite"
    with closing(sqlite3.connect(kept)) as con:
        (version,) = con.execute("PRAGMA user_version").fetchone()
        con.execute(f"PRAGMA user_version = {version - 1}")  # made by an older toft
    assert "CONTEXT_CUT" in [w.code for w in write(s).warnings]
    assert holds(project) == (False, False)
    with closing(sqlite3.connect(kept)) as con:
        con.execute(f"PRAGMA user_version = {version}")
    assert left(write(s)) == [] and holds(project) == (True, False)


def test_what_a_design_of_the_project_is_linked_to_can_be_picked_too(s, project, mine):
    design = new(s, "Orders extract", kind="design")
    link(s, "orders", "implements", design)
    link(s, design, "references", mine[0])
    assert left(write(s)) == [NOTE] and holds(project) == (False, False)
    assert left(write(s, bring=[mine[0]])) == []
    copy = files(project)["documents/zanzibar-salary-talk.md"]
    assert "the design “Orders extract” references it" in copy


def test_a_title_in_a_link_of_a_tenants_text_goes_too(s, project, mine):
    text = f"See [[personal:{NOTE}]], ![[personal:{NOTE}#Pay|there]] and `[[personal:{TASK}]]`.\n"
    link(s, "orders", "references", new(s, "Backoff", text))
    task = ok(s.dispatch("work.create", title="Load May", description=text))["id"]
    link(s, task, "part_of", "orders")
    ok(write(s))
    assert holds(project) == (False, False)
    assert files(project)["documents/backoff.md"].count("not copied") == 3
    link(s, "orders", "references", mine[0])
    write(s, bring=[NOTE])  # its title is no secret of this folder any more
    assert f"[[personal:{NOTE}]]" in files(project)["documents/backoff.md"]
    assert holds(project) == (True, False)


def test_another_kind_of_personals_is_counted_and_not_named(s, project):
    with inline_session("personal", modules=MODULES) as personal:
        ok(personal.dispatch("storage.create", scope="zanzibar-files"))
    link(s, "orders", "depends_on", "personal:zanzibar-files")
    assert left(write(s)) == [] and holds(project) == (False, False)
    assert "1 more of what is linked is the owner's own" in files(project)["README.md"]


def test_a_name_that_is_none_says_which_there_are(s, project, linked):
    e = refused(write(s, bring=["Zanzibar salary tolk"]), "PERSONAL_NOT_LINKED")
    assert f"Did you mean `{NOTE}`?" in e.hint and TASK in e.hint
    assert holds(project) == (False, False)
    kept = (toft_home() / "tenants/t/catalogs/runs.sqlite").read_bytes()
    assert b"Zanzibar" not in kept


def test_two_of_one_title_are_named_by_their_ids(s, project, mine):
    with inline_session("personal", modules=MODULES) as personal:
        other = "personal:" + ok(personal.dispatch("work.create", title=NOTE))["id"]
    for one in (mine[0], other):
        link(s, "orders", "references", one)
    refused(write(s, bring=[NOTE]), "PERSONAL_NOT_LINKED")
    assert [one["name"] for one in write(s).report[OUT]] == [mine[0], other]
    write(s, bring=[other])
    assert "documents/zanzibar-salary-talk.md" not in files(project)
    assert "tasks.md" in files(project)


def test_a_dry_run_picks_nothing(s, project, linked):
    said = write(s, bring=[NOTE], dry_run=True)
    assert [one["title"] for one in said.report["personal"]] == [NOTE]
    assert left(write(s)) == [NOTE, TASK]


def test_the_shell_completes_what_can_be_picked(s, project, linked):
    write(s, bring=[NOTE])
    offered = ok(s.dispatch("storage.context_choices", scope="orders"))["personal"]
    assert [(one["name"], one["picked"]) for one in offered] == [(NOTE, True), (TASK, False)]


def test_the_choice_goes_with_the_project_and_comes_back_with_it(s, project, linked):
    write(s, bring=[NOTE])
    ok(s.dispatch("storage.rename", scope="orders", new="sales"))
    trashed = ok(s.dispatch("storage.trash", scope="sales"))["trash_id"]
    ok(s.dispatch("storage.restore", trash_id=trashed))
    ok(s.dispatch("storage.create", scope="orders", kind="project"))  # its old name, another one
    assert left(write(s, "sales")) == [TASK] and write(s, "orders").report["personal"] == []


def test_in_personals_own_project_everything_linked_is_copied(s):
    with inline_session("personal", modules=MODULES) as me:
        project = Path(ok(me.dispatch("storage.create", scope="mine", kind="project"))["path"])
        link(me, "mine", "references", new(me, NOTE, f"See [[personal:{NOTE}]]\n"))
        ok(write(me, "mine"))
        copy = files(project)["documents/zanzibar-salary-talk.md"]
        assert "**Personal.**" not in copy and f"[[personal:{NOTE}]]" in copy


def test_a_project_whose_gitignore_does_not_name_the_folder_is_warned_of(s, project):
    """An older project, or one made of a copy. The file is the owner's to change."""
    ignore = project / ".gitignore"
    lines = [line for line in ignore.read_text("utf-8").splitlines() if ".toft" not in line]
    ignore.write_text("\n".join(lines) + "\n", encoding="utf-8")
    done = write(s)
    (said,) = done.warnings
    assert said.code == "CONTEXT_NOT_IGNORED" and ".toft/" in said.hint
    assert ignore.read_text("utf-8").splitlines() == lines
    ignore.write_text("\n".join([*lines, ".toft/"]) + "\n", encoding="utf-8")
    ok(write(s))
    ok(s.dispatch("storage.git", scope="orders", args=["add", "-f", ".toft/docs/README.md"]))
    assert [w.code for w in write(s).warnings] == ["CONTEXT_NOT_IGNORED"]  # git has it already
