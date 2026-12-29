"""A project whose folder toft moved: its venv's programs (pytest, a command of its own) hold the
old folder's path and don't start, so the next call that syncs makes the venv again. A recorder
stands in for uv (`projects.spawn`), which writes a venv's `activate` as uv does; the real one's is
`tests/integration/test_project_template.py`'s."""

# the fixtures of the tests beside it, and tests that take them
# ruff: noqa: F401, F811

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from toft.storage import projects, rebuilding, template

from .conftest import err, ok
from .test_project_lifecycle import d, home, project, put
from .test_project_uv import PY, FakeUv, venv_python
from .test_project_uv import sync as uv_sync

ACTIVATE = Path(template.venv_python()).parent / "activate"  # in the venv
UVS = 'VIRTUAL_ENV={}\nif cygpath; then\n    VIRTUAL_ENV=$(cygpath -u "$VIRTUAL_ENV")\nfi\n'
PYTHONS = "        VIRTUAL_ENV=$(cygpath {0})\n    export VIRTUAL_ENV={0}\n"  # `python -m venv`


def made_at(root: Path, words: str = UVS, named: Path | None = None) -> Path:
    """A venv in project folder `root`, as uv makes one there; a file of its own shows whether it
    is still that one."""
    venv = venv_python(root).parents[1]
    path = str(named or venv).replace("'", "'\"'\"'")
    put(venv / ACTIVATE, words.format(f"'{path}'"))
    return put(venv / "first.txt", "the venv it had")


@pytest.fixture
def fake(monkeypatch) -> FakeUv:
    """uv, whose sync makes the venv where there is none."""
    recorder = FakeUv()

    def sync(call) -> None:
        root = Path(call.argv[call.argv.index("--project") + 1])
        if not (root / ".venv").exists():
            made_at(root)
            (root / ".venv/first.txt").unlink()

    recorder.does["sync"] = sync
    monkeypatch.setattr(projects, "spawn", recorder)
    return recorder


def commands(fake: FakeUv) -> list[str]:
    return [argv[0] for argv in fake.argvs]


SYNC = ["sync", "pip", "sync"]
MOVES = {
    "renamed": ("storage.rename", {"scope": "p", "new": "q"}, "q"),
    "moved": ("storage.move", {"scope": "p", "under": "work"}, "work/p"),
}


@pytest.mark.parametrize("how", MOVES)
def test_a_project_that_toft_moved_gets_a_venv_for_its_new_folder(d, project, fake, how, capsys):
    first = made_at(project)
    op, params, new = MOVES[how]
    ok(d.dispatch(op, **params))
    assert not fake.calls  # the move itself stays quick, and needs no network
    root = project.parent / new
    ok(d.dispatch("storage.test", scope=new))
    assert commands(fake) == [*SYNC, "run"] and not (root / first.relative_to(project)).exists()
    said = [ln for ln in capsys.readouterr().err.splitlines() if ln.startswith("toft: ")]
    assert said == [f"toft: the venv of {new} was made for another folder: making it again"]
    fake.calls.clear()
    keep = put(root / ".venv/second.txt")
    ok(d.dispatch("storage.test", scope=new))
    assert keep.exists() and "toft: " not in capsys.readouterr().err  # once is enough


def test_a_project_restored_under_another_name_gets_a_venv_for_it(d, project, fake):
    first = made_at(project)
    gone = ok(d.dispatch("storage.trash", scope="p"))
    ok(d.dispatch("storage.restore", trash_id=gone["trash_id"], as_="q"))
    ok(d.dispatch("storage.test", scope="q"))
    assert not (project.parent / "q" / first.relative_to(project)).exists()
    assert (project.parent / "q/.venv" / ACTIVATE).is_file()


@pytest.mark.parametrize(
    "call",
    [
        ("storage.sync", {}),
        ("storage.run", {"task": "probe"}),
        ("storage.add", {"packages": ("six",)}),
        ("storage.uv", {"args": ("remove", "six")}),
        ("storage.python_pin", {"python": PY}),
        ("storage.build", {}),
    ],
    ids=lambda call: call[0],
)
def test_whatever_syncs_makes_it_again(d, project, fake, call):
    made_at(project, named=project.parent / "elsewhere/.venv")
    op, params = call
    ok(d.dispatch(op, scope="p", **params))
    assert not (project / ".venv/first.txt").exists() and (project / ".venv" / ACTIVATE).is_file()


@pytest.mark.parametrize("words", [UVS, PYTHONS], ids=["uv", "python -m venv"])
def test_a_venv_that_stands_where_it_was_made_stays(d, project, fake, words, capsys):
    keep = made_at(project, words)
    ok(d.dispatch("storage.sync", scope="p"))
    assert keep.exists() and fake.argvs == uv_sync(project)
    assert "another folder" not in capsys.readouterr().err


@pytest.mark.parametrize("words", [UVS, PYTHONS], ids=["uv", "python -m venv"])
def test_a_folder_with_a_quote_and_a_letter_beyond_ascii_is_read(d, project, fake, words):
    made_at(project, words, named=project.parent / "an 'odd' ü/.venv")
    ok(d.dispatch("storage.sync", scope="p"))
    assert not (project / ".venv/first.txt").exists()


def test_a_folder_named_another_way_is_the_same(d, project, fake, link, tmp_path):
    """TOFT_HOME reached through a link, a drive letter in small letters: its programs start."""
    link(tmp_path / "by-link", project)
    keep = made_at(project, named=tmp_path / "by-link/.venv")
    ok(d.dispatch("storage.sync", scope="p"))
    assert keep.exists()
    if sys.platform == "win32":
        keep = made_at(project, named=Path(str(project / ".venv").swapcase()))
        ok(d.dispatch("storage.sync", scope="p"))
        assert keep.exists()


UNTOLD = {
    "one that can be moved": 'VIRTUAL_ENV=\'\'"$(dirname -- "$(dirname -- "$SCRIPT")")"\'\'\n',
    "no word of it": "# nothing\n",
    "an odd quote": "VIRTUAL_ENV='D:/x\n",
    "none": None,
}


@pytest.mark.parametrize("words", UNTOLD.values(), ids=UNTOLD)
def test_a_venv_that_does_not_say_its_folder_stays(d, project, fake, words):
    keep = made_at(project)
    activate = project / ".venv" / ACTIVATE
    activate.unlink()
    if words is not None:
        put(activate, words)
    ok(d.dispatch("storage.sync", scope="p"))
    assert keep.exists()


def test_without_a_network_the_old_venv_goes_on_and_the_run_says_why(d, project, fake, capsys):
    keep = made_at(project, named=project.parent / "elsewhere/.venv")
    makes = fake.does["sync"]

    def offline(call) -> None:
        """uv has all that the old venv needs, and nothing for a new one."""
        fake.exits["sync"] = 0 if keep.exists() else 2
        makes(call)

    fake.does["sync"] = offline
    ok(d.dispatch("storage.run", scope="p", task="probe"))  # Python itself starts in it
    assert keep.exists() and fake.argvs[-1][0] == "run"
    said = capsys.readouterr().err
    assert "could not be made again (SYNC_FAILED" in said and "pytest" in said
    assert "toft storage sync p" in said


def test_a_program_that_holds_the_old_venv_stops_no_task(
    d,
    project,
    fake,
    capsys,
    monkeypatch,
):
    keep = made_at(project, named=project.parent / "elsewhere/.venv")

    def held(one, to) -> None:
        raise PermissionError(13, "Access is denied", str(one))

    monkeypatch.setattr(rebuilding, "_rename", held)
    ok(d.dispatch("storage.run", scope="p", task="probe"))
    assert keep.exists() and "could not be made again (RESET_BLOCKED" in capsys.readouterr().err


def test_ctrl_c_while_it_is_made_again_brings_the_old_one_back(d, project, fake, capsys):
    keep = made_at(project, named=project.parent / "elsewhere/.venv")

    def ends(call) -> None:
        raise KeyboardInterrupt

    fake.does["sync"] = ends
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.test", scope="p")
    assert keep.exists() and "reset" not in capsys.readouterr().err


def test_a_second_call_while_it_is_made_again_says_so(d, project, fake):
    made_at(project, named=project.parent / "elsewhere/.venv")
    said, asked = [], []

    def meanwhile(call) -> None:
        if not asked:
            asked.append(True)
            said.append(d.dispatch("storage.lint", scope="p"))

    fake.does["sync"] = meanwhile
    ok(d.dispatch("storage.test", scope="p"))
    e = err(said[0], "RESET_RUNNING")
    assert "venv" in e.message and "run this again" in e.hint


def test_a_venv_that_begins_to_be_made_again_just_now_is_left_to_that_call(
    d, project, fake, monkeypatch
):
    """The other call began after this one had looked: it holds the old venv, and the new one is
    not whole. Nothing is synced into either."""
    keep = made_at(project, named=project.parent / "elsewhere/.venv")
    held = []

    def begun(tenant, row):
        kept = reset_folder(tenant, row)
        held.append(rebuilding._hold(row.name, kept))
        return kept

    reset_folder = projects.reset_folder
    monkeypatch.setattr(projects, "reset_folder", begun)
    try:
        err(d.dispatch("storage.test", scope="p"), "RESET_RUNNING")
    finally:
        for one in held:
            one.close()
    assert held and not fake.calls and keep.exists()


def test_a_venv_that_is_a_link_is_not_toft_s_to_make_again(d, project, fake, link):
    """The person chose which of their venvs it is (one that leads out of it is refused)."""
    keep = made_at(project / "venvs/one", named=project.parent / "elsewhere/.venv")
    link(project / ".venv", project / "venvs/one/.venv")
    ok(d.dispatch("storage.sync", scope="p"))
    assert os.path.realpath(project / ".venv") == os.path.realpath(keep.parent)
    assert keep.exists()


def test_a_build_after_a_move_gets_its_backend_and_is_made(d, project, fake):
    made_at(project)
    ok(d.dispatch("storage.rename", scope="p", new="q"))
    ok(d.dispatch("storage.build", scope="q"))
    done = commands(fake)
    # the new venv, and then the sync that has what the build needs in it
    assert done[:3] == SYNC and "build" in done[3:]
    assert ["pip", "install"] in [argv[:2] for argv in fake.argvs[3 : 3 + done[3:].index("build")]]
