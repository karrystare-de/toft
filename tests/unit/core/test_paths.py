"""toft.core.paths.locate: where a path lies under TOFT_HOME, decided by file identity."""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from toft.console import address
from toft.core import paths
from toft.core.paths import (
    at_rest,
    case_insensitive,
    has_streams,
    home_hidden,
    in_private_folder,
    locate,
    path_too_long,
    same_name_key,
    seen,
    shown_home,
    write_atomic,
)
from toft.dispatch import Dispatcher, NullRunStore
from toft.testing import act_as_looked_up, held_open

from ..pressing import in_a_call, pressed_at_each_step


@pytest.fixture
def home(seed) -> Path:
    h = seed("acme", "bee")
    (h / "tenants/acme/files/raw").mkdir()
    return h


def test_areas(home, tmp_path):
    t = home / "tenants"
    assert locate(home, "acme", tmp_path / "elsewhere.csv").area == "outside"
    assert locate(home, "acme", tmp_path).area == "above"
    assert locate(home, "acme", home).area == "home"
    assert locate(home, "acme", home / "tenants.sqlite").area == "home"
    assert locate(home, "acme", t).area == "tenants"
    p = locate(home, "acme", t / "bee/files/x.csv")
    assert (p.area, p.tenant, p.rest) == ("tenant", "bee", "files/x.csv")
    p = locate(home, "acme", t / "personal/files/x.csv")
    assert (p.area, p.tenant, p.rest) == ("tenant", "personal", "files/x.csv")
    assert locate(home, "acme", t / "acme").area == "own"
    assert locate(home, "acme", t / "acme/catalogs/storage.sqlite").area == "catalogs"
    assert locate(home, "acme", t / "acme/temp/trash/x").area == "temp"
    p = locate(home, "acme", t / "acme/files/raw/new.csv")
    assert (p.area, p.rest) == ("files", "raw/new.csv")


def test_before_home_exists_everything_is_outside(tmp_path):
    assert locate(tmp_path / "none", "acme", tmp_path / "none/tenants/bee").area == "outside"


def test_links_are_followed(home, tmp_path, link):
    link(tmp_path / "link", home / "tenants/bee/files")
    assert locate(home, "acme", tmp_path / "link" / "x.csv").area == "tenant"


def test_case_variants_above_and_below_home(home):
    if not case_insensitive(home.parent):  # a case-sensitive volume has no such variants
        assert not (home.parent.parent / home.parent.name.swapcase()).exists()
        return
    parent = home.parent
    swapped = parent.parent / parent.name.swapcase() / home.name
    assert locate(home, "acme", swapped / "tenants").area == "tenants"
    assert locate(home, "acme", swapped / "TENANTS/BEE/files").area == "tenant"
    assert locate(home, "acme", swapped / "Tenants/Acme/CATALOGS").area == "catalogs"
    p = locate(home, "acme", swapped / "tenants/acme/FILES/RAW/New.csv")
    assert (p.area, p.rest) == ("files", "raw/New.csv")  # on-disk names; missing tail as given
    assert locate(home, "acme", parent.parent / parent.name.swapcase()).area == "above"


def test_listdir_is_cached_and_skipped_when_names_match(home, monkeypatch):
    raw = home / "tenants/acme/files/raw"
    for i in range(30):
        (raw / f"f{i}.csv").write_bytes(b"x")
    calls = []
    real = os.listdir
    monkeypatch.setattr(os, "listdir", lambda p=".": calls.append(p) or real(p))
    cache: dict = {}
    for i in range(30):
        assert locate(home, "acme", raw / f"f{i}.csv", cache).area == "files"
    assert len(calls) <= 6  # one per parent folder at most, not one per file
    calls.clear()
    if case_insensitive(home / "tenants"):
        for i in range(30):
            p = locate(home, "acme", home / f"TENANTS/acme/files/RAW/f{i}.csv", cache)
            assert p.rest == f"raw/f{i}.csv"
        assert len(calls) <= 6


def test_the_case_probe_says_when_it_works():
    assert "letters" in case_insensitive.__doc__


# -- write_atomic --------------------------------------------------------------------------


def test_one_name_spelled_two_ways_has_one_key():
    composed, decomposed = "caf\u00e9.csv", "cafe\u0301.csv"
    assert same_name_key(composed) == same_name_key(decomposed) == composed  # NFC, as storage
    folds = sys.platform in ("win32", "darwin")  # where case does not matter
    assert (same_name_key("Report.CSV") == same_name_key("report.csv")) is folds
    assert same_name_key("STRASSE") == same_name_key("stra\u00dfe") or not folds


@pytest.mark.parametrize("flush", [True, False])
def test_write_atomic_has_the_file_on_the_disk_before_it_moves_it(tmp_path, monkeypatch, flush):
    """With `flush`. A power cut then leaves the old file or the new one, never an empty one."""
    events = []
    fsync, replace = os.fsync, os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: (events.append(os.fstat(fd).st_size), fsync(fd)))
    monkeypatch.setattr(os, "replace", lambda *a: (events.append("moved"), replace(*a)))
    write_atomic(tmp_path / "f.json", b"12345", flush=flush)
    assert events == ([5, "moved"] if flush else ["moved"])


def test_write_atomic_writes_the_file_whole_and_leaves_nothing_else(tmp_path):
    target = tmp_path / "origin.json"
    write_atomic(target, b'{"a": 1}')
    write_atomic(target, b'{"a": 2}')
    assert target.read_bytes() == b'{"a": 2}' and os.listdir(tmp_path) == ["origin.json"]


def test_write_atomic_that_fails_leaves_the_old_file_and_no_staged_one(tmp_path, monkeypatch):
    target = tmp_path / "origin.json"
    target.write_bytes(b"old")

    def refused(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", refused)
    with pytest.raises(OSError):
        write_atomic(target, b"new")
    assert target.read_bytes() == b"old" and os.listdir(tmp_path) == ["origin.json"]


def test_shown_home_writes_the_home_folder_as_a_tilde(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert shown_home(tmp_path / "src" / "toft") == str(Path("~", "src", "toft"))
    assert shown_home(Path("/elsewhere")) == str(Path("/elsewhere"))


def test_home_hidden_writes_the_home_folder_as_a_tilde_wherever_text_names_it(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    lock = tmp_path / "toft_home" / "uv.lock"
    said = f"failed to remove `{lock}`; see {lock.as_uri()} and {lock.as_posix()}"
    hidden = home_hidden(said)
    assert str(tmp_path) not in hidden and tmp_path.as_posix() not in hidden
    assert hidden.count("~") == 3 and "uv.lock" in hidden
    if sys.platform == "win32":  # Windows names it in any case
        assert str(tmp_path).upper() not in home_hidden(str(lock).upper())
    assert home_hidden("nothing of the home folder") == "nothing of the home folder"


def test_home_hidden_leaves_a_folder_that_only_starts_like_the_home_folder(tmp_path, monkeypatch):
    home = tmp_path / "stare"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    other = tmp_path / "stare2" / "uv.lock"
    assert home_hidden(f"see {other} and {home}") == f"see {other} and ~"
    assert home_hidden(f"`{home / 'x'}`.") == f"`{Path('~') / 'x'}`."


def test_a_file_written_by_a_name_with_a_colon_has_another_stream(tmp_path):
    """On Windows `a:b` is a stream of the file `a`; elsewhere it is a file of its own."""
    (tmp_path / "a").write_text("1", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    assert not has_streams(tmp_path / "a") and not has_streams(tmp_path / "sub")
    for name in ("a:b", "sub:b"):  # as text: a Path reads `a:` as a drive
        Path(f"{tmp_path}/{name}").write_text("2", encoding="utf-8")
    windows = sys.platform == "win32"
    assert has_streams(tmp_path / "a") is windows and has_streams(tmp_path / "sub") is windows


def test_the_mark_windows_puts_on_a_download_is_no_stream_of_its_maker(tmp_path):
    (tmp_path / "a").write_text("1", encoding="utf-8")
    Path(f"{tmp_path}/a:Zone.Identifier").write_text("[ZoneTransfer]", encoding="utf-8")
    assert not has_streams(tmp_path / "a")
    assert not has_streams(tmp_path / "gone")


# -- a file another program holds for a moment --------------------------------------------------


def test_what_windows_refuses_for_a_held_file_is_tried_until_it_is_let_go():
    refusals = [held_open(), held_open()]

    def do() -> str:
        if refusals:
            raise refusals.pop()
        return "done"

    assert paths.while_held(do) == "done" and refusals == []


def test_a_file_that_is_never_let_go_is_refused_after_a_while(monkeypatch):
    monkeypatch.setattr(paths, "DENIED_S", 0.05)
    tries: list[int] = []

    def do() -> None:
        tries.append(1)
        raise held_open()

    with pytest.raises(PermissionError):
        paths.while_held(do)
    assert len(tries) > 1
    tries.clear()
    with pytest.raises(PermissionError):
        paths.while_held(do, for_s=0)  # where another look comes later
    assert len(tries) == 1


@pytest.fixture
def waited(monkeypatch):
    """What `while_held` waits, by a clock that only it moves."""
    clock = SimpleNamespace(now=0.0)

    def sleep(seconds: float) -> None:
        clock.now += seconds

    monkeypatch.setattr(paths, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep))
    return clock


def test_all_waits_of_a_call_have_one_bound(waited):
    def never() -> None:
        raise held_open()

    with paths.one_wait():
        for _ in range(100):
            with pytest.raises(PermissionError), paths.one_wait():  # one within another is its own
                paths.while_held(never)
        assert 1.9 < waited.now < 2.1
        paths.while_held(lambda: None)
        with pytest.raises(PermissionError):  # who says how long has that
            paths.while_held(never, for_s=0.5)
        assert 2.4 < waited.now < 2.6
    with pytest.raises(PermissionError):  # outside one, each has its own
        paths.while_held(never)
    assert 4.4 < waited.now < 4.6


def test_a_part_of_a_call_may_have_less_of_the_bound_or_none(waited):
    def never() -> None:
        raise held_open()

    def refused_after(bound: float | None = None) -> float:
        before = waited.now
        with pytest.raises(PermissionError):
            if bound is None:
                paths.while_held(never)
            else:
                with paths.one_wait(bound):
                    paths.while_held(never)
        return waited.now - before

    with paths.one_wait():
        assert refused_after(0) == 0
        assert 0.45 < refused_after(0.5) < 0.55
        assert 1.45 < refused_after() < 1.55  # what that part left
        assert refused_after(5) == 0  # nobody gets more than the call has
    with paths.one_wait(0):
        assert refused_after(2) == 0


def test_a_wait_that_ended_well_takes_nothing_from_the_next(waited):
    """A scanner that looks at each of 4,000 files for 30 ms never uses up a call's patience."""

    def looked_at_for(seconds: float):
        until = waited.now + seconds

        def do() -> None:
            if waited.now < until:
                raise held_open()

        return do

    with paths.one_wait():
        for _ in range(50):
            paths.while_held(looked_at_for(1.0))
    assert waited.now > 49


def test_ctrl_c_wherever_it_comes_in_a_call_leaves_no_bound_behind(waited):
    """Left there, it would be that of all that this notebook does from then on."""

    def never() -> None:
        raise held_open()

    def work() -> None:
        with paths.one_wait(0):
            pass

    for got in pressed_at_each_step(in_a_call(work)):
        before = waited.now
        with pytest.raises(PermissionError):
            paths.while_held(never)
        assert 1.9 < waited.now - before < 2.1, got.pressed


def test_a_bound_that_ctrl_c_left_behind_outside_any_call_goes_with_the_next_call(waited):
    def never() -> None:
        raise held_open()

    left = paths.one_wait(0)
    left.__enter__()  # a press came before its end did
    with paths.one_wait(anew=True):
        pass
    with pytest.raises(PermissionError):
        paths.while_held(never)
    assert 1.9 < waited.now < 2.1


def denied(path, to=None) -> PermissionError:
    """What Windows says of a move, and of a deletion, that it denies."""
    exc = PermissionError(13, "Access is denied", str(path), None, None if to is None else str(to))
    exc.winerror = 5
    return exc


def test_a_move_that_is_denied_is_tried_again_but_where_no_wait_helps(tmp_path, waited):
    """ "Access denied" is what Windows says when what a move would replace is open, or a file in a
    folder that moves; and for ever of a file that is read-only, or a folder in the way."""
    there, shut, folder = tmp_path / "there", tmp_path / "shut", tmp_path / "folder"
    there.write_bytes(b"")
    shut.write_bytes(b"")
    shut.chmod(0o400)
    folder.mkdir()
    for to, tried in ((there, True), (tmp_path / "new", True), (shut, False), (folder, False)):
        refusals, waited.now = [denied(there, to)], 0.0

        def move(refusals=refusals) -> None:
            if refusals:
                raise refusals.pop()

        if tried:
            paths.when_let_go(move)
        else:
            with pytest.raises(PermissionError):
                paths.when_let_go(move)
        assert (waited.now > 0) is tried, to
    with pytest.raises(PermissionError):  # of a deletion it says "in use"
        paths.when_let_go(lambda: (_ for _ in ()).throw(denied(there)))
    shut.chmod(0o600)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' locks")
def test_bytes_that_another_program_locked_are_a_held_file(tmp_path):
    """A read of an open file is refused without a name and without Windows' own number."""
    import msvcrt

    (tmp_path / "a.db").write_bytes(b"rows")
    with open(tmp_path / "a.db", "r+b") as theirs, open(tmp_path / "a.db", "rb") as ours:
        msvcrt.locking(theirs.fileno(), msvcrt.LK_NBLCK, 4)
        with pytest.raises(PermissionError) as refused:
            ours.read()
        assert paths.held_open(refused.value)
    # toft's own refusals, and one that names a file that nobody holds, are none
    assert not paths.held_open(PermissionError(13, "it leads somewhere else"))
    assert not paths.held_open(PermissionError(13, "Permission denied", str(tmp_path / "a.db")))


@pytest.mark.parametrize("error", [PermissionError(13, "no"), FileNotFoundError(2, "gone")])
def test_any_other_refusal_is_told_at_once(error):
    tries: list[int] = []

    def do() -> None:
        tries.append(1)
        raise error

    with pytest.raises(type(error)):
        paths.while_held(do)
    assert len(tries) == 1


# -- whether a file was written to -----------------------------------------------------------------

S = 1_000_000_000  # a second, in ns
NOW = 1_800_000_000 * S


@pytest.fixture
def look(monkeypatch):
    """`look(age_s, ...)`: `seen` of a file that was changed so long ago, at `NOW`."""
    monkeypatch.setattr(time, "time_ns", lambda: NOW)

    def at(age_s: float, *, changed_s: float = 1000, rests_s: float | None = None, **other):
        found = {"st_size": 5, "st_mtime_ns": NOW - int(age_s * S), "st_dev": 1, "st_ino": 2}
        found["st_ctime_ns"] = NOW - int(changed_s * S)
        how = {} if rests_s is None else {"rests_s": rests_s}
        return seen(lambda: SimpleNamespace(**(found | other)), **how)

    return at


def test_a_write_shows_in_the_size_or_the_time(look):
    before = look(100)
    for after in (look(100, st_size=6), look(1), look(101)):  # a time set back shows too
        assert before.moved(after) and not before.surely(after)
    assert not before.moved(look(100))


@pytest.mark.parametrize(
    ("age_s", "surely"), [(100, True), (3, True), (2.9, False), (0, False), (-86400, False)]
)
def test_the_same_time_is_sure_only_of_a_file_that_was_at_rest(look, age_s, surely):
    """FAT keeps a time to two seconds: a write after the look may leave it. So may one to a file
    that is dated in the future, for as long as it is."""
    before = look(age_s)
    assert before.surely(look(age_s)) is surely and not before.moved(look(age_s))


def test_another_file_with_the_same_time_is_not_surely_the_same(look):
    for other in ({"st_ino": 3}, {"st_dev": 3}):
        assert not look(100).surely(look(100, **other)) and not look(100).moved(look(100, **other))


@pytest.mark.skipif(os.name == "nt", reason="Windows gives the time a file was made instead")
def test_a_time_that_was_put_back_shows_in_the_change_time(look):
    assert not look(100).surely(look(100, changed_s=50))
    assert not look(100, changed_s=1).surely(look(100, changed_s=1))  # just now: a second may come


def test_a_server_s_clock_may_be_slow(look):
    """A file just written there looks as old as its clock is behind."""
    assert look(290).surely(look(290))
    slow = look(290, rests_s=paths.OTHER_CLOCK_S)
    assert not slow.surely(look(290)) and look(601, rests_s=600).surely(look(601))


def test_the_clock_is_read_before_the_file_is_looked_at(monkeypatch):
    """A process may be held up in between, and a write in that time must not look old."""
    clock = [NOW]
    monkeypatch.setattr(time, "time_ns", lambda: clock[0])

    def late() -> SimpleNamespace:
        found = SimpleNamespace(st_size=1, st_mtime_ns=NOW, st_ctime_ns=0, st_dev=1, st_ino=1)
        clock[0] += 60 * S
        return found

    before = seen(late)
    assert not before.surely(before)


@pytest.mark.parametrize(
    ("ago_s", "waited"),
    [
        (0.0001234, 0.02),  # a fine clock: its steps are shorter than that
        (0.0300001, 0),
        (-0.0100001, 0.03),  # this computer's clock is read in steps too
        (-7.0000001, 0),  # a server's clock is ahead: a wait that long is worth nothing
        (0, 2),  # no part of a second: a disk with steps of a second or two
        (1, 1),
        (2, 0),
        (-1, 3),  # FAT rounds a time up
        (-3, 0),
    ],
)
def test_a_file_that_was_just_written_is_waited_for(monkeypatch, ago_s, waited):
    clock, waits = [NOW], []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        clock[0] += round(seconds * S)

    # of `paths` alone: a thread that another test left would no longer sleep, and spin
    monkeypatch.setattr(paths, "time", SimpleNamespace(time_ns=lambda: clock[0], sleep=sleep))
    at = NOW - round(ago_s * S)

    def look() -> SimpleNamespace:  # its size is how often a wait let it be written to
        return SimpleNamespace(
            st_size=len(waits), st_mtime_ns=at, st_ctime_ns=0, st_dev=1, st_ino=1
        )

    assert at_rest(look).size == len(waits)  # it is looked at again after the wait
    assert sum(waits) == pytest.approx(waited, abs=0.001)
    at_rest(look)
    assert len(waits) == (waited > 0)  # and is at rest now


def test_the_wait_for_many_files_is_paid_once(coarse_disk, tmp_path):
    files = [tmp_path / f"{n}.csv" for n in range(20)]
    for file in files:
        coarse_disk.save(file, b"x")
    before = [at_rest(file.stat) for file in files]
    assert coarse_disk.waited == [1.5]
    for file, was in zip(files, before, strict=True):
        coarse_disk.save(file, b"y")
        assert was.moved(seen(file.stat))


def writes(file: Path) -> None:
    file.write_bytes(b"")


@pytest.mark.skipif(sys.platform != "win32", reason="how Windows says it")
@pytest.mark.parametrize("on", [False, True], ids=["long paths off", "long paths on"])
@pytest.mark.parametrize(
    "act", [writes, os.mkdir, os.listdir, lambda file: shutil.copy(file.parents[1] / "mine", file),
            lambda file: os.replace(file.parents[1] / "mine", file)],
    ids=["open", "mkdir", "listdir", "copy", "replace"],
)  # fmt: skip
def test_a_path_past_the_limit_is_told_from_one_that_is_not_there(tmp_path, monkeypatch, act, on):
    """With long paths off Windows says of it what it says of a folder that is not there, and
    `open` not even that: no error of Windows' at all."""
    monkeypatch.setattr(paths, "_takes_long_paths", lambda: on)
    # its own: a move holds what it moves, and the next one's copy of that would be refused
    (tmp_path / "mine").write_bytes(b"")
    for name, long in (("d" * 200, True), ("d", False)):
        with pytest.raises(FileNotFoundError) as refused:
            act(tmp_path / name / ("x" * 60 if long else "x"))
        assert path_too_long(refused.value) is (long and not on)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' long form")
def test_a_path_in_the_long_form_is_never_too_long(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "_takes_long_paths", lambda: False)
    with pytest.raises(FileNotFoundError) as refused:
        writes(paths.long_form(tmp_path / ("d" * 200) / ("x" * 60)))
    assert not path_too_long(refused.value)


def test_a_name_longer_than_the_disk_takes_is_too_long(tmp_path):
    if sys.platform == "win32":
        pytest.skip("Windows has a limit for the whole path")
    with pytest.raises(OSError) as refused:
        writes(tmp_path / ("x" * 300))
    assert path_too_long(refused.value)


@pytest.mark.skipif(sys.platform != "win32", reason="how Windows says where a file is")
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
def test_a_file_that_goes_as_toft_looks_is_still_whose_it_was(home, monkeypatch, after):
    file = home / "tenants/bee/files/x.csv"
    file.write_bytes(b"x")
    act_as_looked_up(monkeypatch, file, file.unlink, after=after)
    assert locate(home, "acme", file) == paths.Place("tenant", "bee", "files/x.csv")


def test_a_file_s_folder_is_made_when_it_alone_is_missing(tmp_path):
    file = tmp_path / "temp" / "x.sqlite"
    assert in_private_folder(str(file)) == file and file.parent.is_dir() and not file.exists()
    if os.name != "nt":
        assert file.parent.stat().st_mode & 0o777 == 0o700
    (file.parent / "kept").write_text("")
    assert in_private_folder(str(file)) == file and (file.parent / "kept").is_file()
    away = tmp_path / "not" / "there" / "x"  # a level that was deleted is not made again
    assert in_private_folder(str(away)) == away and not (tmp_path / "not").exists()


# -- a folder that is closed to its person ---------------------------------------------------------


def test_what_is_in_a_closed_folder_lies_where_its_folder_does(home, tmp_path, close):
    """Nobody can tell whether it is there: whoever reads it says that they may not."""
    theirs = tmp_path / "theirs"
    theirs.mkdir()
    close(home / "tenants/bee")
    close(theirs)
    assert locate(home, "acme", theirs / "a.csv").area == "outside"
    place = locate(home, "acme", home / "tenants/bee/files/x.csv")
    assert (place.area, place.tenant) == ("tenant", "bee")
    assert locate(home, "acme", home / "tenants/BEE/files/x.csv").area == "tenant"


def test_a_name_longer_than_any_lies_where_its_folder_does(tmp_path):
    (tmp_path / "home").mkdir()
    assert locate(tmp_path / "home", "acme", tmp_path / ("x" * 300)).area == "outside"


def test_what_is_closed_is_named_with_the_command_that_gives_it_back(tmp_path, close):
    home = tmp_path / "my home"
    (home / "tenants/acme").mkdir(parents=True)
    (home / "tenants.sqlite").touch()
    close(home)
    for asked in (home, home / "tenants.sqlite", home / "tenants/acme", home / "none/at/all"):
        error = paths.folder_closed(asked)
        assert error is not None and error.code == "FOLDER_CLOSED"
        assert str(home) in error.message and str(home) in error.hint
        assert "acme" not in error.hint  # the whole of it, by the folder that is closed
    if sys.platform == "win32":
        assert f'takeown /F "{home}" /R' in error.hint and "as administrator" in error.hint
    else:
        assert f"chmod -R u+rwX '{home}'" in error.hint  # it is this account's own


def test_what_may_be_listed_and_not_looked_into_is_closed_too(tmp_path, monkeypatch):
    """A folder one may read and not enter: its names are told, and nothing of what they name."""
    (tmp_path / "home").mkdir()
    (tmp_path / "home/tenants.sqlite").touch()
    real = os.stat

    def stat(path, **how):
        if str(path).endswith("tenants.sqlite"):
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, **how)

    monkeypatch.setattr(os, "stat", stat)
    error = paths.folder_closed(tmp_path / "home/tenants.sqlite")
    assert error is not None and "look into" in error.message
    assert "tenants.sqlite" not in error.message
    assert paths.folder_closed(tmp_path / "home") is None


def test_a_file_that_is_closed_is_named_itself(tmp_path, close):
    (tmp_path / "runs.sqlite").touch()
    close(tmp_path / "runs.sqlite")
    error = paths.folder_closed(tmp_path / "runs.sqlite")
    assert error is not None and "runs.sqlite" in error.message and " /R" not in error.hint


@pytest.mark.skipif(sys.platform == "win32", reason="Windows doesn't say whose a closed folder is")
def test_what_is_another_s_is_said_to_be_theirs(tmp_path, monkeypatch, close):
    monkeypatch.setattr(os, "geteuid", lambda: os.getuid() + 1)
    (tmp_path / "home").mkdir()
    close(tmp_path / "home")
    error = paths.folder_closed(tmp_path / "home")
    assert error is not None and "belongs to" in error.message and "sudo chown -R" in error.hint


def test_what_is_not_there_or_held_open_is_not_closed(tmp_path):
    assert paths.folder_closed(tmp_path / "none/at/all") is None
    (tmp_path / "a.txt").write_bytes(b"x")
    assert paths.folder_closed(tmp_path / "a.txt") is None
    if sys.platform == "win32":
        import _winapi

        handle = _winapi.CreateFile(
            str(tmp_path / "a.txt"), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0
        )
        try:
            assert paths.folder_closed(tmp_path / "a.txt") is None
        finally:
            _winapi.CloseHandle(handle)


# -- whose is what toft makes ----------------------------------------------------------------------

ME, ADMINISTRATORS = b"S-1-5-21-me", b"S-1-5-32-544"


class Token:
    """Who a process is to Windows, as a stand-in: an elevated one's `owner` is the group."""

    def __init__(self, owner: bytes, refuses: str = "") -> None:
        self.given: list[bytes] = []
        self._owner, self._refuses = owner, refuses

    def user(self) -> bytes:
        if self._refuses == "to say":
            raise OSError("no")
        return ME

    def owner(self) -> bytes:
        return self._owner

    def give(self, sid: bytes) -> None:
        if self._refuses == "to give":
            raise OSError("no")
        self.given.append(sid)


def test_what_an_elevated_toft_makes_is_its_person_s():
    elevated, usual = Token(ADMINISTRATORS), Token(ME)
    assert paths.give_to_its_person(elevated) and elevated.given == [ME]
    assert not paths.give_to_its_person(usual) and usual.given == []


@pytest.mark.parametrize("refuses", ["to say", "to give"])
def test_a_system_that_refuses_it_stops_nothing(refuses):
    assert not paths.give_to_its_person(Token(ADMINISTRATORS, refuses))


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows gives it to a group")
def test_a_dispatcher_and_a_console_say_so_before_they_make_anything(tmp_path, monkeypatch):
    """The two that may be the first toft of all, which makes its home."""
    first, second = Token(ADMINISTRATORS), Token(ADMINISTRATORS)
    monkeypatch.setattr(paths, "ProcessToken", lambda: first)
    Dispatcher(None, {}, NullRunStore())
    assert first.given == [ME]
    monkeypatch.setattr(paths, "ProcessToken", lambda: second)
    with contextlib.closing(address.take(tmp_path / "home").socket):
        assert second.given == [ME]


OWNERS = """
import ctypes, sys
from pathlib import Path
from ctypes import wintypes as w
from toft.core.paths import ProcessToken, make_private_folder
from toft.dispatch import Dispatcher, NullRunStore

def owner(path):
    advapi32, sd, sid = ctypes.WinDLL("advapi32"), w.LPVOID(), w.LPVOID()
    advapi32.GetNamedSecurityInfoW.argtypes = [w.LPCWSTR, ctypes.c_int, w.DWORD, *[w.LPVOID] * 5]
    found = ctypes.byref(sid), None, None, None, ctypes.byref(sd)
    assert advapi32.GetNamedSecurityInfoW(str(path), 1, 1, *found) == 0
    advapi32.GetLengthSid.argtypes = [w.LPVOID]
    return ctypes.string_at(sid, advapi32.GetLengthSid(sid))

me, folder = ProcessToken().user(), Path(sys.argv[1])
make_private_folder(folder / "before")
Dispatcher(None, {}, NullRunStore())
make_private_folder(folder / "after")
print("elevated" if owner(folder / "before") != me else "usual", owner(folder / "after") == me)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows gives it to a group")
def test_what_a_dispatcher_s_process_makes_is_its_person_s(tmp_path):
    """Here as it is anyway, and for GitHub's account, an administrator, by toft alone."""
    said = subprocess.run(
        [sys.executable, "-c", OWNERS, str(tmp_path)], capture_output=True, text=True, check=False
    )
    assert said.stdout.split()[1:] == ["True"], said.stdout + said.stderr
