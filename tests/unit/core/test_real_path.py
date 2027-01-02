"""`real_path`: where a path really is, in one spelling, though the file is made, moved or
deleted as the system is asked. The changes are forced (`act_as_looked_up`), so no test but the
last waits for one to come by chance."""

from __future__ import annotations

import ntpath
import os
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from toft.core import paths
from toft.core.errors import HandlerError
from toft.core.paths import (
    is_within,
    last_name,
    long_form,
    place_in,
    real_path,
    resolved,
    same_path,
)
from toft.core.scoped_paths import ScopedPath
from toft.testing import act_as_looked_up

windows = pytest.mark.skipif(sys.platform != "win32", reason="how Windows answers")
RACE_S = 2.0


@pytest.fixture
def folder(tmp_path) -> Path:
    """A folder holding `in/a.txt`, beside one that is `out`."""
    root = Path(os.path.realpath(tmp_path))
    (root / "in").mkdir()
    (root / "out").mkdir()
    (root / "in/a.txt").write_bytes(b"inside")
    return root


# -- a path that stays as it is ----------------------------------------------------------------


@pytest.mark.parametrize(
    "asked",
    ["in", "in/a.txt", "in/none.txt", "none/a.txt", "in/a.txt/x", "in/../out/x", "door/x", "door"],
)
def test_it_is_what_the_system_says_of_a_path_that_does_not_change(folder, link, link_kind, asked):
    link(folder / "door", folder / "out", link_kind)
    (folder / "out/x").write_bytes(b"")
    assert real_path(folder / asked) == os.path.realpath(folder / asked)
    assert resolved(folder / asked) == (folder / asked).resolve()


def test_a_relative_path_is_taken_from_the_working_folder(folder, monkeypatch):
    monkeypatch.chdir(folder / "in")
    assert real_path("a.txt") == str(folder / "in" / "a.txt")
    assert real_path("../out") == str(folder / "out")


def test_a_link_that_leads_to_itself_is_refused_as_path_resolve_refuses_it(folder):
    try:
        (folder / "ring").symlink_to(folder / "ring")
    except OSError:
        pytest.skip("no right to make a symlink")
    with pytest.raises(RuntimeError):
        resolved(folder / "ring")


def test_a_name_with_a_null_is_refused_as_path_resolve_refuses_it(folder):
    with pytest.raises(ValueError):
        resolved(folder / "a\0b")


# -- one that changes as it is asked for -------------------------------------------------------


@windows
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
@pytest.mark.parametrize("change", ["deleted", "moved here", "moved out"])
def test_a_file_that_goes_as_it_is_looked_up_is_where_it_was(folder, monkeypatch, change, after):
    file = folder / "in/a.txt"
    changes = {
        "deleted": file.unlink,
        "moved here": lambda: file.rename(folder / "in/b.txt"),
        "moved out": lambda: file.rename(folder / "out/a.txt"),
    }
    act_as_looked_up(monkeypatch, file, changes[change], after=after)
    assert real_path(file) == str(file) and not file.exists()


@windows
def test_a_folder_that_goes_as_what_is_in_it_is_looked_up_is_where_it_was(folder, monkeypatch):
    missing = folder / "in/none.txt"
    act_as_looked_up(monkeypatch, folder / "in", lambda: (folder / "in").rename(folder / "out/in"))
    assert real_path(missing) == str(missing) and not (folder / "in").exists()


@windows
def test_another_file_put_there_as_it_is_looked_up_is_found_there(folder, monkeypatch):
    file, new = folder / "in/a.txt", folder / "in/new.txt"
    new.write_bytes(b"new")

    def swap() -> None:
        file.rename(folder / "out/old.txt")
        new.rename(file)

    act_as_looked_up(monkeypatch, file, swap)
    assert real_path(file) == str(file) and file.read_bytes() == b"new"


@windows
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
def test_a_link_leads_where_it_leads_though_its_target_goes_meanwhile(
    folder, link, link_kind, monkeypatch, after
):
    """Never the link's own place, as if it were a file that went: it leads out."""
    link(folder / "in/door", folder / "out", link_kind)
    target = folder / "out"
    act_as_looked_up(monkeypatch, folder / "in/door", target.rmdir, after=after)
    assert real_path(folder / "in/door") == str(target) and not target.exists()


@windows
@pytest.mark.parametrize("way", ["plain", "through a link"])
def test_files_that_each_go_to_one_place_are_where_they_were(folder, link, monkeypatch, way):
    """A program that empties a folder as fast as it fills: every look but the last finds a file
    that goes to `out/a.txt`, so the looks agree with each other, and with no link on the way."""
    link(folder / "door", folder / "in", "junction")
    file = folder / ("in" if way == "plain" else "door") / "a.txt"
    real, left = ntpath._getfinalpathname, [None] * 5

    def looked(asked: str) -> str:
        if left and ntpath.basename(asked) == "a.txt":
            left.pop()
            return str(long_form(folder / "out/a.txt"))
        return real(asked)

    monkeypatch.setattr(ntpath, "_getfinalpathname", looked)
    assert real_path(file) == str(folder / "in/a.txt") and not left


@windows
def test_a_file_that_never_rests_gives_an_answer_and_no_endless_wait(folder, monkeypatch):
    """Each look finds it somewhere else: the last answer is given, for the caller to refuse."""
    looks = iter(range(1000))
    monkeypatch.setattr(ntpath, "_getfinalpathname", lambda _: rf"\\?\D:\gone\{next(looks)}")
    assert not is_within(real_path(folder / "in/a.txt"), folder)
    assert next(looks) < 50


@windows
def test_a_short_name_and_a_drive_that_stands_for_a_folder_are_followed(folder, monkeypatch):
    """What leads elsewhere with no link on the way: `LONGNA~1`, and a `subst` or mapped drive."""
    real, long = ntpath._getfinalpathname, folder / "long name/a.txt"
    long.parent.mkdir()
    long.write_bytes(b"")

    def looked(asked: str) -> str:
        asked = asked.replace("LONGNA~1", "long name")
        return real(asked.replace("Q:\\", str(folder) + "\\"))

    monkeypatch.setattr(ntpath, "_getfinalpathname", looked)
    assert real_path(folder / "LONGNA~1" / "a.txt") == str(long)
    assert real_path("Q:/long name/a.txt") == str(long)
    assert real_path("Q:/none/a.txt") == str(folder / "none/a.txt")


@windows
def test_a_folder_a_server_keeps_elsewhere_is_followed_without_looking_again(folder, monkeypatch):
    """A DFS folder is no link by its mark, and leads to another place all the same."""
    real, lstat, looks = ntpath._getfinalpathname, os.lstat, []

    def looked(asked: str) -> str:
        looks.append(asked)
        return real(asked.replace("shared", "out"))

    def marked(path, *args, **kwargs):
        if ntpath.basename(path) == "shared":
            return SimpleNamespace(st_reparse_tag=0x8000000A)  # IO_REPARSE_TAG_DFS
        return lstat(path, *args, **kwargs)

    monkeypatch.setattr(ntpath, "_getfinalpathname", looked)
    monkeypatch.setattr(os, "lstat", marked)
    (folder / "out/a.txt").write_bytes(b"")
    assert real_path(folder / "shared/a.txt") == str(folder / "out/a.txt")
    assert len(looks) == 2  # the file, and the folder that leads there


# -- one spelling ------------------------------------------------------------------------------


@windows
def test_the_long_form_of_a_path_is_given_plain(folder):
    assert real_path(long_form(folder / "in/a.txt")) == str(folder / "in/a.txt")
    assert real_path(long_form(folder / "in/none.txt")) == str(folder / "in/none.txt")


@windows
def test_a_path_on_a_server_is_given_plain(monkeypatch):
    monkeypatch.setattr(ntpath, "_getfinalpathname", lambda _: r"\\?\UNC\host\share\a.txt")
    assert real_path("Z:/a.txt") == r"\\host\share\a.txt"


@windows
def test_a_name_windows_would_change_keeps_the_form_that_leads_to_it(folder):
    """`b ` is no name to Windows but in its long form: plain, it would lead to `b`."""
    odd = long_form(folder / "in" / "b ")
    odd.mkdir()
    (folder / "in/b").mkdir()
    found = real_path(odd)
    assert found == str(odd) and os.path.samefile(found, odd)
    assert is_within(found, folder / "in") and not same_path(found, folder / "in/b")


@windows
@pytest.mark.parametrize("setting", [True, False], ids=["long paths on", "long paths off"])
def test_a_path_past_260_characters_leads_to_its_file(folder, link, monkeypatch, setting):
    monkeypatch.setattr(paths, "_takes_long_paths", lambda: setting)
    deep = folder / "in" / "/".join(["a" * 60] * 5)
    long_form(deep).mkdir(parents=True)
    (long_form(deep) / "a.txt").write_bytes(b"deep")
    link(folder / "short", deep, "junction")
    for given in (folder / "short/a.txt", long_form(deep / "a.txt")):
        found = real_path(given)
        assert len(str(deep)) > 300 and same_path(found, deep / "a.txt")
        assert found.startswith("\\\\?\\") is not setting
        assert is_within(found, folder / "in") and is_within(found, real_path(deep))
    assert (long_form(deep) / "a.txt").read_bytes() == b"deep"
    # a link that far down is followed, whatever the setting
    link(long_form(deep) / "door", folder / "out", "junction")
    assert real_path(deep / "door/x") == str(folder / "out/x")


@windows
@pytest.mark.parametrize("setting", [True, False], ids=["long paths on", "long paths off"])
def test_a_path_given_too_long_is_not_made_usable(folder, monkeypatch, setting):
    """Its use is refused while long paths are off (PATH_TOO_LONG): in the long form toft would
    make a file that few other programs can open."""
    monkeypatch.setattr(paths, "_takes_long_paths", lambda: setting)
    deep = folder / "in" / "/".join(["a" * 60] * 5)
    assert real_path(deep / "a.txt") == str(deep / "a.txt")
    long_form(deep).mkdir(parents=True)
    assert real_path(deep / "a.txt") == str(deep / "a.txt")


def test_a_place_is_told_below_a_folder_however_the_path_is_written(folder, link):
    inside = folder / "books"
    (inside / "q3").mkdir(parents=True)
    link(folder / "short", inside)
    for path in (inside / "q3/a.ipynb", inside / "gone/../q3/a.ipynb"):
        assert place_in(str(path), inside) == place_in(str(path), folder / "short") == "q3/a.ipynb"
    assert place_in(str(inside / "gone/b.ipynb"), inside) == "gone/b.ipynb"
    for path in (inside, inside / "../a.ipynb", folder / "books2/a.ipynb", "a.ipynb", "",
                 "D:/elsewhere/a.ipynb", r"\\gone\share\a.ipynb"):  # fmt: skip
        assert place_in(str(path), inside) is None


@pytest.mark.skipif(os.name != "nt", reason="Windows alone takes a name in any case")
def test_a_place_keeps_the_case_it_was_written_in(folder):
    path = "\\\\?\\" + str(folder).upper() + r"\Q3\a.ipynb"
    assert place_in(path, folder) == "Q3/a.ipynb"


@pytest.mark.parametrize("path", ["D:/work/late.ipynb", r"D:\work\late.ipynb", "late.ipynb"])
def test_the_last_name_of_a_path_of_any_system(path):
    assert last_name(path) == "late.ipynb"


def test_within_is_told_by_names_not_by_letters(folder):
    inside = str(folder / "in")
    assert is_within(inside, inside) and is_within(folder / "in/a.txt", inside)
    assert not is_within(folder / "in2/a.txt", inside) and not is_within(folder, inside)
    assert is_within(inside, Path(inside).anchor)


# -- by chance ---------------------------------------------------------------------------------


def test_a_file_inside_is_never_outside_while_others_change_it(folder):
    """The race itself, for RACE_S: two threads make, rename and delete a file, and each look
    through a scoped path finds it, or finds it gone."""
    file, said = folder / "in/a.txt", Counter[str]()
    scope = ScopedPath(scope="s", folder=folder / "in", writable=True)
    end = time.monotonic() + RACE_S

    def change() -> None:
        n = 0
        while time.monotonic() < end:
            n += 1
            try:
                file.write_bytes(b"x")
                file.replace(folder / "out" / f"{n % 3}.txt") if n % 2 else file.unlink()
            except OSError:
                pass

    changing = [threading.Thread(target=change) for _ in range(2)]
    for thread in changing:
        thread.start()
    while time.monotonic() < end:
        for use in (scope.joinpath("a.txt").os_path_to_read, scope.joinpath("a.txt").read_bytes):
            try:
                use()
                said["found"] += 1
            except HandlerError as exc:
                said[exc.code] += 1
            except OSError:
                said["gone or held"] += 1
    for thread in changing:
        thread.join()
    assert said["found"] > 0 and set(said) <= {"found", "gone or held"}, said
