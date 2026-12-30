"""VS Code's buttons of a project name its scope and its level (`toft.storage.buttons`). A rename, a
move, a restore under another name and an update of the project set both in the buttons that are
toft's, and change nothing else of the file; `storage doctor` names a button that goes elsewhere."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core import paths
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import buttons
from toft.storage.buttons import Names
from toft.testing import tenant_command

from .conftest import err, ok, on_windows

TASKS = ".vscode/tasks.json"


@pytest.fixture
def home(made, create, uv) -> Path:
    def make() -> None:
        create("acme")
        with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
            d.register(STORAGE)
            d.register(ARTIFACTS)
            ok(d.dispatch("storage.create", scope="shop", kind="project"))

    return made.copy("acme-shop-buttons", make)


@pytest.fixture
def d(home) -> Iterator[Dispatcher]:
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as opened:
        opened.register(STORAGE)
        opened.register(ARTIFACTS)
        yield opened


def named(root: Path) -> set[tuple[str, ...]]:
    """What each of toft's buttons calls, without its operation: its level and its project."""
    tasks = json.loads((root / TASKS).read_text("utf-8"))["tasks"]
    ours = [task["args"] for task in tasks if task["label"].startswith("toft: ")]
    assert len(ours) == 7
    return {(*args[: args.index("storage")], args[args.index("storage") + 2]) for args in ours}


def renames(d: Dispatcher):
    ok(d.dispatch("storage.rename", scope="shop", new="store"))
    return "store"


def moves(d: Dispatcher):
    ok(d.dispatch("storage.move", scope="shop", under="work"))
    return "work/shop"


def restores(d: Dispatcher):
    gone = ok(d.dispatch("storage.trash", scope="shop"))
    ok(d.dispatch("storage.restore", trash_id=gone["trash_id"], as_="back"))
    return "back"


@pytest.mark.parametrize("change", [renames, moves, restores])
def test_the_buttons_go_with_their_project(d, home, change):
    files = home / "tenants/acme/files"
    assert named(files / "shop") == {("--tenant", "acme", "shop")}
    before = (files / "shop" / TASKS).read_bytes()
    now = change(d)
    assert named(files / now) == {("--tenant", "acme", now)}
    # and nothing else of the file
    assert (files / now / TASKS).read_bytes() == before.replace(b'"shop"', f'"{now}"'.encode())
    assert ok(d.dispatch("storage.doctor"))["project_buttons"] == []


def test_a_rename_says_which_buttons_it_set_and_where_the_old_name_still_stands(d, home):
    """Its README.md and AGENTS.md are the owner's text by now: they say how to call another
    project."""
    root = home / "tenants/acme/files"
    said = [ok(d.dispatch("storage.rename", scope="shop", new="store", dry_run=dry))
            for dry in (True, False)]  # fmt: skip
    for report in said:
        assert report["buttons"] == [f"toft: {op}" for op in
            ("lint", "format", "test", "sync", "lock", "add", "debug")]  # fmt: skip
        assert report["note"].startswith("README.md and AGENTS.md still call it shop")
    assert "toft storage lint shop" in (root / "store/README.md").read_text("utf-8")
    for name in ("README.md", "AGENTS.md"):
        path = root / "store" / name
        path.write_text(path.read_text("utf-8").replace("shop", "store"), encoding="utf-8")
    again = ok(d.dispatch("storage.rename", scope="store", new="store2", dry_run=True))
    assert again["note"].startswith("README.md and AGENTS.md still call it store ")
    (root / "store/README.md").write_text("A store of toft.\n", encoding="utf-8")
    (root / "store/AGENTS.md").unlink()
    again = ok(d.dispatch("storage.rename", scope="store", new="store2"))
    assert "note" not in again and again["buttons"]


def test_a_scope_that_is_no_project_has_no_buttons_to_name(d, home):
    ok(d.dispatch("storage.create", scope="notes"))
    report = ok(d.dispatch("storage.rename", scope="notes", new="papers"))
    assert set(report) == {"from", "to", "path"}


@pytest.mark.parametrize("how", ["comments", "a folder"])
def test_a_rename_stands_when_the_buttons_can_t_be_set(d, home, how):
    path = home / "tenants/acme/files/shop" / TASKS
    text = path.read_text("utf-8")
    path.unlink()
    if how == "a folder":
        path.mkdir()
    else:
        path.write_text(f"// mine\n{text}", encoding="utf-8")
    result = d.dispatch("storage.rename", scope="shop", new="store")
    assert ok(result)["buttons"] == []
    (left,) = [w for w in result.warnings if w.code == "BUTTONS_LEFT"]
    assert "store" in left.message and ".vscode/tasks.json" in left.message
    assert "toft storage project_update store" in left.hint
    assert ("comments" in left.hint) == (how == "comments")


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_rename_says_that_the_buttons_are_marked_read_only(d, home, dry_run):
    """Windows replaces no such file, and says of it what it says of one that is open. Elsewhere
    the mark is about what the file holds, and the folder decides."""
    files = home / "tenants/acme/files"
    (files / "shop" / TASKS).chmod(0o400)
    result = d.dispatch("storage.rename", scope="shop", new="store", dry_run=dry_run)
    path = files / ("shop" if dry_run else "store") / TASKS
    if sys.platform != "win32":
        assert len(ok(result)["buttons"]) == 7 and not result.warnings
        return
    assert ok(result)["buttons"] == []
    (left,) = [w for w in result.warnings if w.code == "BUTTONS_LEFT"]
    assert left.message.endswith("could not be changed: it is read-only")
    command = f'attrib -r "{path}"'
    assert command in left.hint and "comments" not in left.hint
    if not dry_run:  # what the hint says, one after the other
        assert named(files / "store") == {("--tenant", "acme", "shop")}
        subprocess.run(command, check=True)
        assert "toft storage project_update store" in left.hint
        assert len(ok(d.dispatch("storage.project_update", scope="store"))["buttons"]) == 7
        assert named(files / "store") == {("--tenant", "acme", "store")}


def test_a_read_only_file_without_buttons_of_toft_s_is_no_word_worth(d, home):
    """There is nothing in it to change."""
    tasks = home / "tenants/acme/files/shop" / TASKS
    tasks.write_text('{"version": "2.0.0", "tasks": []}', encoding="utf-8")
    tasks.chmod(0o400)
    result = d.dispatch("storage.rename", scope="shop", new="store")
    assert ok(result)["buttons"] == [] and not result.warnings


@pytest.mark.parametrize("dry_run", [True, False])
def test_an_update_that_a_read_only_file_stops_has_written_nothing(d, home, dry_run):
    root = home / "tenants/acme/files/shop"
    older(root, lambda task: task["args"].__setitem__(4, "other") if task["args"][4:] else None)
    shutil.rmtree(root / "tests")  # the update would write these before it comes to the buttons
    (root / TASKS).chmod(0o400)
    result = d.dispatch("storage.project_update", scope="shop", dry_run=dry_run)
    if sys.platform != "win32":
        assert ok(result)["buttons"]
        return
    error = err(result, "FILE_READ_ONLY")
    assert ".vscode/tasks.json" in error.message and f'attrib -r "{root / TASKS}"' in error.hint
    assert not (root / "tests").exists()


@on_windows
def test_an_update_that_a_held_file_stops_names_it_and_what_it_wrote(d, home, monkeypatch):
    """It named no file, and said nothing of the ones that were written by then."""
    monkeypatch.setattr(paths, "DENIED_S", 0.1)
    root = home / "tenants/acme/files/shop"
    shutil.rmtree(root / "tests")
    older(root, lambda task: task["args"].__setitem__(4, "other") if task["args"][4:] else None)
    with open(root / TASKS, encoding="utf-8"):
        error = err(d.dispatch("storage.project_update", scope="shop"), "RESOURCE_BUSY")
    assert error.message == ".vscode/tasks.json is open in another program"
    there = [path for path in ("tests/test_shop.py", "AGENTS.md") if (root / path).exists()]
    assert there and "nothing was changed" not in error.hint and "run it again" in error.hint
    assert all(f"{path}" in error.hint for path in there if path.startswith("tests"))
    ok(d.dispatch("storage.project_update", scope="shop"))
    assert named(root) == {("--tenant", "acme", "shop")}


def test_a_project_without_buttons_is_renamed_without_a_word_of_them(d, home):
    shutil.rmtree(home / "tenants/acme/files/shop/.vscode")
    result = d.dispatch("storage.rename", scope="shop", new="store")
    assert ok(result)["buttons"] == [] and not result.warnings


def older(root: Path, change) -> str:
    """The project's buttons, as an older toft or a rename of its day left them (`change` of each
    one's words); the file's text."""
    path = root / TASKS
    tasks = json.loads(path.read_text("utf-8"))
    for task in tasks["tasks"]:
        change(task)
    text = json.dumps(tasks, indent=2) + "\n"
    path.write_bytes(text.encode())
    return text


def test_the_doctor_names_a_button_that_goes_elsewhere_and_an_update_mends_it(d, home):
    root = home / "tenants/acme/files/shop"

    def one_of_another(task) -> None:
        if task["label"] == "toft: add":
            task["args"][4] = "other"

    before = older(root, one_of_another)
    result = d.dispatch("storage.doctor")
    assert result.report["project_buttons"] == [{"scope": "shop", "buttons": ["toft: add"]}]
    (found,) = [w for w in result.warnings if w.code == "PROJECT_BUTTONS_ELSEWHERE"]
    assert "toft: add" in found.message and "shop" in found.message
    assert "toft storage project_update shop" in found.hint
    for dry in (True, False):
        assert (root / TASKS).read_text("utf-8") == before
        report = ok(d.dispatch("storage.project_update", scope="shop", dry_run=dry))
        assert report["buttons"] == ["toft: add"] and report["added"] == []
        assert ("review" in report) is not dry
    assert (root / TASKS).read_text("utf-8") == before.replace('"other"', '"shop"')
    assert ok(d.dispatch("storage.doctor"))["project_buttons"] == []
    assert ok(d.dispatch("storage.project_update", scope="shop"))["buttons"] == []


def test_a_button_without_a_level_is_wrong_once_there_are_two(d, home, create, monkeypatch):
    """Each project made while its tenant was the only one has such buttons."""
    root = home / "tenants/acme/files/shop"
    older(root, lambda task: task["args"].__delitem__(slice(0, 2)))
    assert ok(d.dispatch("storage.doctor"))["project_buttons"] == []
    create("beta")
    tenant_command("tenant.archive", name="beta")  # no call goes there by itself
    assert ok(d.dispatch("storage.doctor"))["project_buttons"] == []
    tenant_command("tenant.unarchive", name="beta")
    with monkeypatch.context() as m:
        m.setenv("TOFT_TENANT", "acme")  # this window's, and VS Code has none
        (found,) = ok(d.dispatch("storage.doctor"))["project_buttons"]
    assert len(found["buttons"]) == 7
    ok(d.dispatch("storage.project_update", scope="shop"))
    assert named(root) == {("--tenant", "acme", "shop")}
    assert ok(d.dispatch("storage.doctor"))["project_buttons"] == []


def test_a_button_of_another_home_is_wrong(d, home):
    root = home / "tenants/acme/files/shop"

    def moved(task) -> None:
        task["options"]["env"]["TOFT_HOME"] = str(home / "old")

    older(root, moved)
    (found,) = ok(d.dispatch("storage.doctor"))["project_buttons"]
    assert len(found["buttons"]) == 7
    ok(d.dispatch("storage.project_update", scope="shop"))
    tasks = json.loads((root / TASKS).read_text("utf-8"))["tasks"]
    assert {task["options"]["env"]["TOFT_HOME"] for task in tasks} == {str(toft_home())}


def test_a_home_written_another_way_is_no_other_home(d, home):
    """In other letters or slashes, which Windows takes for the same folder."""
    root = home / "tenants/acme/files/shop"
    same = str(toft_home() / "x") + "/.."
    if os.name == "nt":
        same = same.swapcase().replace("\\", "/")

    def written_so(task) -> None:
        task["options"]["env"]["TOFT_HOME"] = same

    text = older(root, written_so)
    assert ok(d.dispatch("storage.doctor"))["project_buttons"] == []
    assert ok(d.dispatch("storage.rename", scope="shop", new="store"))["buttons"]
    now = (root.with_name("store") / TASKS).read_text("utf-8")
    assert now == text.replace('"shop"', '"store"')


def test_a_command_for_another_project_does_not_call_this_one(d, home):
    root = home / "tenants/acme/files/shop"
    for name in ("README.md", "AGENTS.md"):
        others = (
            "Run `toft storage add shop-api polars`, `toft storage lint work/shop` or a shop.\n"
        )
        (root / name).write_text(others, encoding="utf-8")
    said = ok(d.dispatch("storage.rename", scope="shop", new="store", dry_run=True))
    assert "note" not in said and said["buttons"]


def test_an_update_that_only_sets_the_names_keeps_the_buttons_out_of_git_too(d, home):
    """They have this computer's names by then; an older project has them in git."""
    root = home / "tenants/acme/files/shop"
    ignore = root / ".gitignore"
    lines = ignore.read_text("utf-8").splitlines(keepends=True)
    assert f"{TASKS}\n" in lines
    ignore.write_text("".join(line for line in lines if line.strip() != TASKS), encoding="utf-8")
    ok(d.dispatch("storage.project_update", scope="shop"))
    assert TASKS not in ignore.read_text("utf-8")  # nothing is written into them

    def of_another(task) -> None:
        task["args"][4] = "other"

    older(root, of_another)
    report = ok(d.dispatch("storage.project_update", scope="shop"))
    assert len(report["buttons"]) == 7 and TASKS in ignore.read_text("utf-8").splitlines()


def test_git_forgets_the_buttons_of_an_older_project_as_the_readme_says(d, home):
    root = home / "tenants/acme/files/shop"
    ok(d.dispatch("storage.git", scope="shop", args=["add", "-f", TASKS]))
    ok(d.dispatch("storage.git", scope="shop", args=["rm", "--cached", TASKS]))
    assert (root / TASKS).is_file()


# -- the text ------------------------------------------------------------------------------------

NOW = Names("work/shop", "acme", Path("C:/toft"))
LINT = '{"label": "toft: lint", "command": "toft", "args": ["storage", "lint", "shop"]}'


@pytest.mark.parametrize(
    ("text", "then"),
    [
        (LINT, LINT.replace('["storage"', '["--tenant", "acme", "storage"')),
        (  # the owner has more in it
            LINT.replace('"shop"', '"shop",\r\n  "--",\t"-k", "shop"'),
            LINT.replace('["storage"', '["--tenant", "acme", "storage"').replace(
                '"shop"', '"shop",\r\n  "--",\t"-k", "shop"'
            ),
        ),
        (
            LINT.replace('["storage"', '[\n "--tenant",\n "b\\u00e9ta",\n "storage"'),
            LINT.replace('["storage"', '[\n "--tenant",\n "acme",\n "storage"'),
        ),
    ],
    ids=["no level", "more words", "another level"],
)
def test_only_the_names_change(text, then):
    whole = '{"tasks" : [ {"label": "mine", "args": ["shop"]},\n%s ],\n "x": [{"tasks": 1}]}\n'
    set_ = buttons.with_names(whole % text, NOW)
    assert set_ is not None and set_.labels == ("toft: lint",)
    then = then.replace('"lint", "shop"', '"lint", "work/shop"')
    assert set_.text == whole % then


@pytest.mark.parametrize(
    "text",
    [
        LINT.replace("toft: lint", "Lint the other one"),
        LINT.replace('"command": "toft"', '"command": "make"'),
        LINT.replace('"storage"', '"notebook"'),
        LINT.replace('"lint", "shop"', '"lint"'),
        # the owner put a word before the name, and toft can't tell the two apart
        LINT.replace('"lint", "shop"', '"lint", "--dry-run", "shop"'),
        LINT.replace('"storage", "lint", "shop"', '"runs", "list", 3'),
        LINT.replace('"args": ["storage", "lint", "shop"]', '"args": "storage lint shop"'),
        '"a word"',
    ],
)
def test_a_button_that_is_not_toft_s_own_stays_as_it_is(text):
    whole = f'{{"tasks": [{text}]}}'
    set_ = buttons.with_names(whole, NOW)
    assert set_ is not None and (set_.text, set_.labels) == (whole, ())
    assert buttons.elsewhere(whole, NOW) == ()


@pytest.mark.parametrize("text", ["", "[]", "// x\n{}", '{"tasks": {}}', '{"tasks": [{},]}'])
def test_a_file_that_holds_no_plain_list_of_buttons_can_t_be_set(text):
    assert buttons.with_names(text, NOW) is None


def test_a_file_without_any_button_has_none_to_set():
    set_ = buttons.with_names('{"version": "2.0.0"}', NOW)
    assert set_ is not None and set_.labels == ()


def test_of_two_lists_the_one_that_vs_code_reads_is_set():
    first, last = LINT, LINT.replace("shop", "b")
    set_ = buttons.with_names(f'{{"tasks": [{first}], "tasks": [{last}]}}', NOW)
    assert set_ is not None and f'"tasks": [{first}], ' in set_.text
    assert json.loads(set_.text)["tasks"][0]["args"][-1] == "work/shop"
