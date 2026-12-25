"""`storage.context`: read-only copies of what is linked to a project (its designs, documents and
decisions, and its open tasks), for the coding agents that work in it. They are written again when
it is asked for, and never read back."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import toft_docs
import toft_work
from toft.contracts import ExecutionResult, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home
from toft.session import Session
from toft.storage import context as context_module
from toft.testing import inline_session

MODULES = (toft_docs.MODULE, toft_work.MODULE)
SECRET = "password=Hunter2-Zx91-marker"
TEXT = "## Problem\n\nThe reload takes 3 h 40 min. See [[Use the SCN]].\n"


def ok(result: ExecutionResult) -> dict[str, Any]:
    assert result.status is Status.SUCCESS, result.errors
    assert result.warnings == (), result.warnings
    return dict(result.report)


def refused(result: ExecutionResult, code: str) -> Any:
    assert result.status is Status.FAILED, result.report
    assert [e.code for e in result.errors] == [code] and result.errors[0].hint
    return result.errors[0]


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=MODULES) as session:
        yield session


@pytest.fixture
def project(s) -> Path:
    """The folder of a new project, `orders`."""
    return Path(ok(s.dispatch("storage.create", scope="orders", kind="project"))["path"])


def new(s, title: str, text: str = TEXT, kind: str = "note", **params: Any) -> str:
    return ok(s.dispatch("docs.new", title=title, text=text, kind=kind, **params))["id"]


def link(s, source: str, type_: str, target: str) -> str:
    done = s.dispatch("artifacts.link", source=source, type=type_, target=target)
    return ok(done)["link_id"]


def write(s, scope: str = "orders", **params: Any) -> ExecutionResult:
    return s.dispatch("storage.context", scope=scope, **params)


def files(project: Path) -> dict[str, str]:
    """What is in the context package, by its path there."""
    top = project / ".toft/docs"
    return {
        p.relative_to(top).as_posix(): p.read_text("utf-8")
        for p in sorted(top.rglob("*"))
        if p.is_file()
    }


def read_only(path: Path) -> bool:
    return not path.stat().st_mode & stat.S_IWUSR


# -- what is written -------------------------------------------------------------------------


def test_the_linked_documents_and_open_tasks_are_copied_read_only(s, project):
    link(s, "orders", "implements", new(s, "Orders extract, by SCN", kind="design"))
    link(s, "orders", "references", new(s, "Use the SCN", kind="decision"))
    link(s, new(s, "Đơn hàng"), "explains", "orders")  # a link that leads to it
    task = ok(s.dispatch("work.create", title="Ask Ana", due="2026-12-30", description="By mail"))
    link(s, task["id"], "part_of", "orders")
    done = ok(write(s))
    found = files(project)
    assert set(found) == {
        "README.md", "designs/orders-extract-by-scn.md", "decisions/use-the-scn.md",
        "documents/don-hang.md", "tasks.md",
    }  # fmt: skip
    assert (done["name"], done["documents"], done["tasks"]) == ("orders", 3, 1)
    assert {one["path"] for one in done["files"]} == {f".toft/docs/{rel}" for rel in found}
    design = found["designs/orders-extract-by-scn.md"]
    assert design.startswith("<!-- toft") and "toft storage context orders" in design
    assert "# Orders extract, by SCN" in design and TEXT in design and "captured" in design
    tasks = found["tasks.md"]
    assert "Ask Ana" in tasks and "By mail" in tasks and "2026-12-30" in tasks
    index = found["README.md"]
    assert "(designs/orders-extract-by-scn.md)" in index and "Đơn hàng" in index
    assert "1 open task" in index
    assert all(read_only(project / ".toft/docs" / rel) for rel in found)


def test_git_never_keeps_them(s, project):
    link(s, "orders", "implements", new(s, "Orders extract", kind="design"))
    ok(write(s))
    status = ok(s.dispatch("storage.git", scope="orders", args=["status", "--porcelain"]))
    assert "toft/docs" not in str(status)


def test_the_draft_is_what_is_copied_when_there_is_one(s, project):
    id_ = new(s, "Orders extract", kind="design")
    link(s, "orders", "implements", id_)
    edit = ok(s.dispatch("docs.show", doc=id_))["edit"]
    ok(s.dispatch("docs.draft", id=id_, text="The new words\n", base=edit))
    ok(write(s))
    design = files(project)["designs/orders-extract.md"]
    assert "The new words" in design and "The reload" not in design and "draft" in design


def test_a_task_that_is_closed_is_left_out_and_subtasks_stand_under_theirs(s, project):
    kept = ok(s.dispatch("work.create", title="Load May"))["id"]
    ok(s.dispatch("work.create", title="Check the total", parent=kept, description="Twice"))
    over = ok(s.dispatch("work.create", title="Load April", parent=kept))["id"]
    gone = ok(s.dispatch("work.create", title="Ask Bo"))["id"]
    for one in (kept, gone):
        link(s, one, "part_of", "orders")
    ok(s.dispatch("work.set_status", status="done", tasks=[gone]))
    ok(s.dispatch("work.set_status", status="dropped", tasks=[over]))
    assert ok(write(s))["tasks"] == 1
    tasks = files(project)["tasks.md"]
    assert tasks.index("Load May") < tasks.index("Check the total") < tasks.index("Twice")
    assert "Load April" not in tasks and "Ask Bo" not in tasks


def test_two_titles_that_make_one_name_are_two_files_and_stay_so(s, project):
    first, second = new(s, "Orders: extract"), new(s, "Orders extract!")
    nameless = new(s, "注文")
    for one in (first, second, nameless):
        link(s, "orders", "references", one)
    ok(write(s))
    was = files(project)
    assert {"documents/orders-extract.md", "documents/orders-extract-2.md"} <= set(was)
    assert f"documents/{nameless.lower()}.md" in was
    assert "# Orders: extract" in was["documents/orders-extract.md"]
    ok(write(s))
    assert set(files(project)) == set(was)


def test_what_only_mentions_the_project_is_counted_and_not_copied(s, project):
    new(s, "Today", "We talked about [[orders]].\n")
    ok(write(s))
    found = files(project)
    assert set(found) == {"README.md"} and "1 document only mentions" in found["README.md"]


def test_what_else_is_linked_is_named(s, project):
    ok(s.dispatch("storage.create", scope="raw", kind="folder"))
    link(s, "orders", "depends_on", "raw")
    ok(write(s))
    index = files(project)["README.md"]
    assert "raw" in index and "depends on" in index


# -- writing it again ------------------------------------------------------------------------


def test_running_again_refreshes_them_and_reads_nothing_back(s, project):
    id_ = new(s, "Orders extract", kind="design")
    link(s, "orders", "implements", id_)
    ok(write(s))
    copy = project / ".toft/docs/designs/orders-extract.md"
    copy.chmod(0o666)
    copy.write_text(copy.read_text("utf-8") + "an agent's own words\n", encoding="utf-8")
    ok(s.dispatch("docs.save", doc=id_, text="Two\n"))
    ok(write(s))
    assert "Two" in copy.read_text("utf-8") and "agent's own" not in copy.read_text("utf-8")
    assert read_only(copy)
    assert ok(s.dispatch("docs.show", doc=id_))["text"] == "Two\n"


def test_a_document_taken_off_since_is_removed_and_a_renamed_one_moves(s, project):
    gone, kept = new(s, "Backoff"), new(s, "Orders extract", kind="design")
    link_id = link(s, "orders", "references", gone)
    link(s, "orders", "implements", kept)
    ok(write(s))
    ok(s.dispatch("artifacts.unlink", link_id=link_id))
    ok(s.dispatch("docs.rename", doc=kept, to="Orders by SCN"))
    done = ok(write(s))
    assert set(files(project)) == {"README.md", "designs/orders-by-scn.md"}
    assert not (project / ".toft/docs/documents").exists()
    assert done["removed"] == 2


def test_a_file_of_somebody_else_there_stays_and_is_told_of(s, project):
    (project / ".toft/docs/documents").mkdir(parents=True, exist_ok=True)
    mine = project / ".toft/docs/documents/orders-extract.md"
    mine.write_text("mine\n", encoding="utf-8")
    link(s, "orders", "references", new(s, "Orders extract"))
    done = write(s)
    assert done.status is Status.SUCCESS
    assert [w.code for w in done.warnings] == ["CONTEXT_OTHER_FILES"] and done.warnings[0].hint
    assert mine.read_text("utf-8") == "mine\n"
    assert "documents/orders-extract-2.md" in files(project)


def test_a_file_in_the_place_of_the_index_is_refused_before_anything(s, project):
    link(s, "orders", "references", new(s, "Orders extract"))
    index = project / ".toft/docs/README.md"
    index.write_text("mine\n", encoding="utf-8")
    refused(write(s), "CONTEXT_PLACE_TAKEN")
    assert files(project) == {"README.md": "mine\n"}


def test_it_goes_through_no_link(s, project, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (project / ".toft/docs/README.md").unlink()
    (project / ".toft/docs").rmdir()
    _junction(project / ".toft/docs", outside)
    refused(write(s), "PATH_OUTSIDE_SCOPE")
    (project / ".toft/docs").rmdir() if os.name == "nt" else (project / ".toft/docs").unlink()
    inside = project / "src"
    _junction(project / ".toft/docs", inside)  # a link within the project is one too
    refused(write(s), "CONTEXT_PLACE_TAKEN")
    assert not (inside / "README.md").exists() and list(outside.iterdir()) == []


@pytest.mark.parametrize("folder", ["designs", "decisions", "documents"])
def test_nor_through_one_in_the_place_of_its_folders(s, project, tmp_path, folder):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "theirs.md").write_text("theirs\n", encoding="utf-8")
    _junction(project / ".toft/docs" / folder, outside)
    link(s, "orders", "references", new(s, "Orders extract"))
    refused(write(s), "CONTEXT_PLACE_TAKEN")
    assert [p.name for p in outside.iterdir()] == ["theirs.md"]


def _junction(link_: Path, target: Path) -> None:
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link_))
    else:
        link_.symlink_to(target, target_is_directory=True)


def test_one_at_a_time(s, project, monkeypatch):
    monkeypatch.setattr(context_module, "WAIT_S", 0.0)
    seen: list[Any] = []
    real = context_module.gather

    def meanwhile(*args: Any) -> Any:
        if not seen:
            seen.append(None)
            seen.append(write(s))
        return real(*args)

    monkeypatch.setattr(context_module, "gather", meanwhile)
    ok(write(s))
    assert refused(seen[1], "CONTEXT_RUNNING")


# -- what is left out ------------------------------------------------------------------------


def test_what_is_archived_superseded_or_deleted_is_left_out_and_named(s, project):
    old, away, newer = new(s, "Old way"), new(s, "Put away"), new(s, "New way")
    trashed = new(s, "Thrown away")
    for one in (old, away, trashed):
        link(s, "orders", "references", one)
    ok(s.dispatch("artifacts.set_status", id=old, status="superseded", superseded_by=newer))
    ok(s.dispatch("artifacts.set_status", id=away, status="archived"))
    ok(s.dispatch("docs.delete", doc=trashed))
    done = ok(write(s))
    found = files(project)
    assert set(found) == {"README.md"} and done["documents"] == 0
    assert "Old way" in found["README.md"] and "superseded" in found["README.md"]
    assert "Put away" in found["README.md"] and "Thrown away" not in found["README.md"]


def test_a_secret_in_a_text_reaches_no_file(s, project):
    """A task refuses one, and so does a title: a document's text may hold one."""
    link(s, "orders", "references", new(s, "Login", f"Use {SECRET} there.\n"))
    done = write(s)
    assert [w.code for w in done.warnings] == ["CONTEXT_SECRETS_HIDDEN"]
    assert "documents/login.md" in done.warnings[0].message and done.warnings[0].hint
    held = b"".join(p.read_bytes() for p in project.rglob("*") if p.is_file())
    assert b"Hunter2-Zx91-marker" not in held and b"Use password=" in held
    # nor does the file's name, which is the title's, reach run history
    kept = (toft_home() / "tenants/t/catalogs/runs.sqlite").read_bytes()
    assert b"CONTEXT_SECRETS_HIDDEN" in kept and b"login.md" not in kept


def test_a_short_password_that_a_title_or_a_task_may_have_reaches_no_file(s, project):
    """Only what surely is a secret is refused in them; what may be one is hidden in a copy."""
    link(s, "orders", "references", new(s, "The password: t1ger"))
    link(s, ok(s.dispatch("work.create", title="Set password=t2ger"))["id"], "part_of", "orders")
    trashed = new(s, "Use password: t3ger")
    link(s, "orders", "references", trashed)
    ok(s.dispatch("artifacts.set_status", id=trashed, status="archived"))
    done = write(s)
    assert [w.code for w in done.warnings] == ["CONTEXT_SECRETS_HIDDEN"]
    found = files(project)
    assert "# Open tasks" in found["tasks.md"] and "Also linked" not in found["README.md"]
    assert not [path for path, text in found.items() for n in "123" if f"t{n}ger" in text]


def test_more_than_it_takes_is_left_out_and_said(s, project, monkeypatch):
    monkeypatch.setattr(context_module, "MOST_DOCUMENTS", 1)
    monkeypatch.setattr(context_module, "MOST_TASKS", 1)
    for title in ("One", "Two"):
        link(s, "orders", "references", new(s, title))
        link(s, ok(s.dispatch("work.create", title=title))["id"], "part_of", "orders")
    done = write(s)
    assert [w.code for w in done.warnings] == ["CONTEXT_CUT"] and done.warnings[0].hint
    assert (done.report["documents"], done.report["tasks"]) == (1, 1)
    monkeypatch.setattr(context_module, "MOST_DOCUMENTS", 9)
    monkeypatch.setattr(context_module, "MOST_BYTES", 60)
    assert write(s).report["documents"] == 0  # each is larger than that


def test_a_document_that_cannot_be_read_leaves_the_others(s, project, monkeypatch):
    link(s, "orders", "references", new(s, "One"))
    broken = new(s, "Two")
    link(s, "orders", "references", broken)
    real = toft_docs.handlers.Show.on_handle

    def fails(self, request):
        if request.params.doc == broken:
            raise HandlerError(ErrorCategory.INTERNAL, "TEXT_LOST", "its text is lost", "Restore.")
        return real(self, request)

    monkeypatch.setattr(toft_docs.handlers.Show, "on_handle", fails)
    done = write(s)
    assert done.status is Status.SUCCESS and [w.code for w in done.warnings] == ["CONTEXT_CUT"]
    assert "documents/one.md" in files(project) and "TEXT_LOST" in files(project)["README.md"]


# -- what is refused -------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["folder", "lake"])
def test_only_a_project_has_one(s, kind):
    ok(s.dispatch("storage.create", scope="raw", kind=kind))
    e = refused(write(s, "raw"), "NOT_A_PROJECT")
    assert "--kind project" in e.hint
    refused(write(s, "gone"), "SCOPE_NOT_FOUND")


def test_a_dry_run_lists_the_files_and_writes_none(s, project):
    link(s, "orders", "references", new(s, "Orders extract"))
    was = files(project)
    said = ok(write(s, dry_run=True))
    assert said["dry_run"] is True and files(project) == was
    assert [one["path"] for one in said["files"]] == [
        ".toft/docs/README.md", ".toft/docs/documents/orders-extract.md",
    ]  # fmt: skip


def test_a_write_that_fails_says_so_and_the_next_one_mends_it(s, project, monkeypatch):
    link(s, "orders", "references", new(s, "Orders extract"))
    ok(write(s))
    was = files(project)
    real = context_module.replaced

    def full(path, text):
        if path.name == "README.md":
            raise OSError(28, "No space left on device")
        real(path, text)

    with monkeypatch.context() as m:
        m.setattr(context_module, "replaced", full)
        e = refused(write(s), "CONTEXT_NOT_WRITTEN")
        assert "toft storage context orders" in e.hint
    ok(write(s))
    assert set(files(project)) == set(was)


# -- a project made by hand --------------------------------------------------------------------


def test_a_new_project_says_how_to_fill_it(s, project):
    """Its AGENTS.md sends every agent to that folder first."""
    assert "`.toft/docs/`" in (project / "AGENTS.md").read_text("utf-8")
    (only,) = files(project).items()
    assert only[0] == "README.md" and "toft storage context orders" in only[1]
    status = ok(s.dispatch("storage.git", scope="orders", args=["status", "--porcelain"]))
    assert "README" not in str(status.get("output", ""))
    ok(write(s))  # which takes that file's place
    assert "Written" in files(project)["README.md"]


def test_with_files_that_are_read_only_the_project_still_goes_to_the_trash_and_out(s, project):
    link(s, "orders", "references", new(s, "Orders extract"))
    ok(write(s))
    ok(s.dispatch("storage.rename", scope="orders", new="sales"))
    ok(s.dispatch("storage.context", scope="sales"))
    ok(s.dispatch("storage.trash", scope="sales"))
    ok(s.dispatch("storage.gc", older_than="0s"))
    assert not project.exists() and not (project.parent / "sales").exists()
