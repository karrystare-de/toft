"""The CI split: `pytest --part I/N` runs only the test files of part I of N, dealt whole by
their stored times on the system it runs on (`tests/durations.json`), so CI can spread one run over
N runners; a file longer than a part's share has its tests dealt one by one over every part. The
parts must cover the suite exactly once. Ported from debox (1291f13: conftest.py and
tests/unit/core/test_ci_split.py)."""

from __future__ import annotations

import gc
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
SYSTEMS = ("darwin", "linux", "win32")  # `sys.platform` on each of CI's
NEW = "tests/unit/brand_new/test_brand_new.py"

_spec = importlib.util.spec_from_file_location("root_conftest", ROOT / "conftest.py")
root_conftest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(root_conftest)
deal, part_of, part_of_test = root_conftest.deal, root_conftest.part_of, root_conftest.part_of_test
with_new = root_conftest.with_new
SPREAD = root_conftest.SPREAD

_script = importlib.util.spec_from_file_location(
    "refresh_durations", ROOT / "scripts" / "refresh_durations.py"
)
refresh_durations = importlib.util.module_from_spec(_script)
sys.modules["refresh_durations"] = refresh_durations  # its dataclasses look their module up there
_script.loader.exec_module(refresh_durations)


def _repo_test_files() -> list[str]:
    return sorted(
        path.relative_to(ROOT).as_posix()
        for top in ("tests", "plugins")
        for path in (ROOT / top).rglob("test_*.py")
    )


def _sizes() -> dict[str, int]:
    return root_conftest.file_sizes(ROOT, ["tests", "plugins"])


def _stored(system: str = "linux") -> dict[str, float]:
    return root_conftest.read_durations(ROOT, system)


def _totals(seconds: dict[str, float], count: int) -> list[float]:
    """Each part's stored time; a spread file gives every part its share."""
    totals = [0.0] * count
    for f, part in deal(seconds, count).items():
        for index in range(count) if part == SPREAD else [part - 1]:
            totals[index] += seconds[f] / count if part == SPREAD else seconds[f]
    return totals


def test_the_stored_times_are_of_cis_systems():
    kept = json.loads((ROOT / "tests" / "durations.json").read_text(encoding="utf-8"))
    assert tuple(kept) == SYSTEMS


@pytest.mark.parametrize("system", SYSTEMS)
def test_the_stored_times_name_test_files_by_their_path_from_the_root(system):
    stored = _stored(system)
    assert stored, "tests/durations.json is missing or empty: see docs/developing.md to refresh it"
    assert all(f.startswith(("tests/", "plugins/")) and f.endswith(".py") for f in stored)
    assert all("\\" not in f and s >= 0.0 for f, s in stored.items())


@pytest.mark.parametrize("system", SYSTEMS)
@pytest.mark.parametrize("count", range(1, 14))
def test_every_test_file_of_the_repo_gets_one_part_and_every_part_gets_files(count, system):
    dealt = deal(with_new(_stored(system), _sizes()), count)
    assert sorted(dealt) == _repo_test_files()
    parts = list(dealt.values())
    assert all(1 <= part <= count or part == SPREAD for part in parts)
    assert set(range(1, count + 1)) <= set(parts)


def test_the_deal_is_the_same_every_time():
    assert deal(with_new(_stored(), _sizes()), 3) == deal(with_new(_stored(), _sizes()), 3)


def test_the_deal_does_not_depend_on_the_order_times_are_stored_in():
    stored = _stored()
    assert deal(dict(reversed(stored.items())), 3) == deal(stored, 3)


def test_a_new_files_time_is_estimated_from_its_size():
    """At the pace of the files that have a time: here 6 s over 300 bytes."""
    stored = {"a": 4.0, "b": 2.0}
    sizes = {"a": 100, "b": 200, "new": 50}
    assert with_new(stored, sizes) == {"a": 4.0, "b": 2.0, "new": 1.0}


def test_a_deleted_files_time_weighs_on_no_part():
    assert with_new({"a": 4.0, "gone": 9.0}, {"a": 100, "new": 100}) == {"a": 4.0, "new": 4.0}


@pytest.mark.parametrize("stored", [{}, {"a": 0.0}], ids=["none stored", "none took time"])
def test_without_any_time_to_go_by_the_sizes_alone_deal_the_files(stored):
    times = with_new(stored, {"a": 0, "new": 30, "newer": 10})
    assert times["new"] == 3 * times["newer"] > 0


def test_new_files_go_to_the_lightest_parts():
    """Dealt with the others, however many land at once: a hash of their paths put 6 of 17
    into one part of six."""
    stored = {f"old{i}": 10.0 for i in range(9)}
    sizes = dict.fromkeys(stored, 100) | {f"new{i}": 100 for i in range(9)}
    parts = list(deal(with_new(stored, sizes), 6).values())
    assert [parts.count(i) for i in range(1, 7)] == [3] * 6


def test_a_file_the_deal_does_not_know_lands_in_the_same_one_part_whatever_else_is_stored():
    stored = _stored()
    dealt, fewer = deal(stored, 3), deal(dict(list(stored.items())[1:]), 3)
    assert NEW not in stored
    assert part_of(NEW, dealt, 3) == part_of(NEW, fewer, 3) == part_of(NEW, {}, 3) in {1, 2, 3}


def test_files_the_deal_does_not_know_spread_over_the_parts():
    """One outside `testpaths`, named on the command line, is placed by a hash of its path."""
    new = [f"tests/unit/brand_new/test_new_{i}.py" for i in range(30)]
    assert {part_of(f, {}, 3) for f in new} == {1, 2, 3}


def test_longest_files_go_first_to_the_lightest_part():
    seconds = {name: float(t) for name, t in zip("abcdefg", [7, 6, 5, 4, 3, 2, 1], strict=True)}
    assert deal(seconds, 2) == {"a": 1, "b": 2, "c": 2, "d": 1, "e": 1, "f": 2, "g": 2}
    assert _totals(seconds, 2) == [14.0, 14.0]


def test_files_of_the_same_time_are_dealt_by_name():
    assert deal({"b": 1.0, "a": 1.0, "c": 1.0}, 2) == {"a": 1, "b": 2, "c": 1}


def test_part_1_is_dealt_less_for_the_checks_that_it_runs_too():
    """`checks` is their share of all the tests' time."""
    seconds = {name: 5.0 for name in "abcd"}
    assert deal(seconds, 2) == {"a": 1, "b": 2, "c": 1, "d": 2}
    assert deal(seconds, 2, checks=0.1) == {"a": 2, "b": 1, "c": 2, "d": 1}
    assert deal(seconds, 2, checks=0.3) == {"a": 2, "b": 2, "c": 1, "d": 2}
    assert deal(seconds, 1, checks=0.3) == dict.fromkeys("abcd", 1)


def test_the_last_part_is_dealt_less_for_the_step_that_it_runs_too():
    seconds = {name: 5.0 for name in "abcd"}
    assert deal(seconds, 2, last=0.3) == {"a": 1, "b": 1, "c": 2, "d": 1}
    assert deal(seconds, 2, checks=0.3, last=0.3) == deal(seconds, 2)


def test_only_linuxs_last_part_has_the_integration_tests():
    """.github/workflows/ci.yml runs them there: tests/unit/core/test_ci.py holds it to that."""
    beside = {system: root_conftest.beside(system) for system in ("linux", "darwin", "win32")}
    assert beside.pop("linux") == (root_conftest.CHECKS, root_conftest.INTEGRATION)
    assert set(beside.values()) == {(root_conftest.CHECKS, 0.0)}


def test_a_file_longer_than_a_parts_share_is_spread_over_every_part():
    """No part could take less than such a file: its tests are dealt one by one instead, and
    each part starts the other files with its share of them."""
    seconds = {"big": 10.0, "a": 2.0, "b": 2.0, "c": 2.0}  # a part's share: 16 / 2 = 8
    assert deal(seconds, 2) == {"big": SPREAD, "a": 1, "b": 2, "c": 1}
    assert _totals(seconds, 2) == [9.0, 7.0]


def test_a_file_as_long_as_a_parts_share_stays_whole():
    assert deal({"big": 8.0, "a": 4.0, "b": 4.0}, 2) == {"big": 1, "a": 2, "b": 2}


def test_one_part_spreads_nothing():
    assert deal({"big": 10.0, "a": 1.0}, 1) == {"big": 1, "a": 1}


def test_a_spread_files_tests_are_dealt_by_their_id_and_a_whole_files_go_together():
    dealt = {"tests/big.py": SPREAD, "tests/whole.py": 2}
    big = [f"tests/big.py::test_{i}" for i in range(30)]
    parts = [part_of_test(test, dealt, 3) for test in big]
    assert set(parts) == {1, 2, 3}
    assert parts == [part_of_test(test, dealt, 3) for test in big]  # the same every time
    assert {part_of_test(f"tests/whole.py::test_{i}", dealt, 3) for i in range(30)} == {2}
    new = {part_of_test(f"tests/new.py::test_{i}", dealt, 3) for i in range(30)}
    assert new == {part_of("tests/new.py", dealt, 3)}


@pytest.mark.parametrize("system", SYSTEMS)
@pytest.mark.parametrize("count", [2, 3, 4])
def test_the_stored_times_split_the_repo_evenly(count, system):
    stored = _stored(system)
    totals = _totals(stored, count)
    assert max(totals) - min(totals) <= max(stored.values())


# The hooks themselves, on a small suite with the repository's own conftest.py.


def test_what_was_there_before_the_tests_is_left_out_of_every_collection(pytester):
    """A suite run inside a test leaves this one's as it is, and nothing of its own there."""
    before = gc.get_freeze_count()
    assert before > 10_000
    _suite(pytester)
    assert _run(pytester).ret == pytest.ExitCode.OK
    assert 0 < gc.get_freeze_count() <= before


TWO_TESTS = "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n"
FILES = [f"test_f{i}.py" for i in range(6)]


def _store(pytester: pytest.Pytester, times: dict[str, float], **others: dict[str, float]) -> None:
    """The stored times of this system, and of `others`."""
    text = json.dumps({**others, sys.platform: times})
    (pytester.path / "tests" / "durations.json").write_text(text, encoding="utf-8")


def _suite(pytester: pytest.Pytester, files: int = 6) -> None:
    """Six two-test files; four have a stored time and two are new."""
    pytester.makeconftest((ROOT / "conftest.py").read_text(encoding="utf-8"))
    pytester.makepyfile(**{f"test_f{i}": TWO_TESTS for i in range(files)})
    times = {f: float(10 - i) for i, f in enumerate(FILES[:4])}
    (pytester.path / "tests").mkdir()
    _store(pytester, times)


def _run(pytester: pytest.Pytester, *args: str) -> pytest.RunResult:
    return pytester.runpytest_inprocess("-p", "no:xdist", *args)


def _collected(pytester: pytest.Pytester, *args: str) -> list[str]:
    result = _run(pytester, "--collect-only", "-q", *args)
    assert result.ret == pytest.ExitCode.OK, result.stdout.str()
    return [line for line in result.outlines if "::" in line]


@pytest.mark.parametrize("named", [False, True], ids=["walked", "named on the command line"])
def test_the_parts_cover_the_collection_exactly_once(pytester, named):
    _suite(pytester)
    files = FILES if named else []
    everything = _collected(pytester, *files)
    parts = [_collected(pytester, "--part", f"{i}/3", *files) for i in (1, 2, 3)]
    assert all(parts)
    assert len(everything) == 12
    assert sorted(test for part in parts for test in part) == sorted(everything)


def test_the_files_without_a_stored_time_still_run(pytester):
    _suite(pytester)
    ran = [_collected(pytester, "--part", f"{i}/2") for i in (1, 2)]
    new = {"test_f4.py", "test_f5.py"}
    assert new <= {test.split("::")[0] for part in ran for test in part}


def test_new_files_are_dealt_by_their_size_in_a_run(pytester):
    """The old file is 3.5 times as big as each new one and took 30 s, so they are estimated
    at 8.6 s each: it fills one part, and the four of them the other."""
    pytester.makeconftest((ROOT / "conftest.py").read_text(encoding="utf-8"))
    new = [f"test_new_{i}" for i in range(4)]
    pytester.makepyfile(**dict.fromkeys(new, TWO_TESTS))
    pytester.makepyfile(test_old=TWO_TESTS + "# " + "x" * (len(TWO_TESTS) * 5 // 2))
    pytester.mkdir("tests")
    _store(pytester, {"test_old.py": 30.0})
    parts = [_collected(pytester, "--part", f"{i}/2") for i in (1, 2)]
    files = [sorted({test.split("::")[0] for test in part}) for part in parts]
    assert sorted(files) == [[f"{f}.py" for f in new], ["test_old.py"]]


def test_a_long_files_tests_are_shared_by_the_parts_exactly_once(pytester):
    _suite(pytester)
    many = "\n\n".join(f"def test_{i}():\n    pass\n" for i in range(30))
    pytester.makepyfile(test_long=many)
    _store(pytester, {f: 1.0 for f in FILES[:4]} | {"test_long.py": 100.0})
    everything = _collected(pytester)
    parts = [_collected(pytester, "--part", f"{i}/3") for i in (1, 2, 3)]
    assert sorted(test for part in parts for test in part) == sorted(everything)
    assert all(any(test.startswith("test_long.py::") for test in part) for part in parts)
    for part in parts:  # every other file stays whole
        files = {test.split("::")[0] for test in part} - {"test_long.py"}
        assert {t for t in part if t.split("::")[0] in files} == {
            f"{f}::{t}" for f in files for t in ("test_a", "test_b")
        }


def test_a_run_deals_by_the_times_of_its_own_system(pytester):
    """What starts programs or waits on the disk takes far longer on one system than on another:
    one time for all three put the longest files of macOS into one part."""
    _suite(pytester)
    longest_elsewhere = {f: float(i) for i, f in enumerate(FILES)}
    _store(pytester, dict.fromkeys(FILES, 1.0) | {"test_f0.py": 5.0}, plan9=longest_elsewhere)
    parts = [{t.split("::")[0] for t in _collected(pytester, "--part", f"{i}/2")} for i in (1, 2)]
    assert sorted(parts, key=len) == [{"test_f0.py"}, set(FILES[1:])]


def test_a_system_with_no_times_yet_deals_the_files_by_their_size(pytester):
    _suite(pytester)
    text = json.dumps({"plan9": {"test_f0.py": 99.0}})
    (pytester.path / "tests" / "durations.json").write_text(text, encoding="utf-8")
    parts = [_collected(pytester, "--part", f"{i}/2") for i in (1, 2)]
    assert [len(part) for part in parts] == [6, 6]


def test_a_run_deals_as_its_system_does(pytester):
    _suite(pytester)
    sizes = {f.name: f.stat().st_size for f in pytester.path.glob("test_*.py")}
    stored = root_conftest.read_durations(pytester.path, sys.platform)
    dealt = deal(with_new(stored, sizes), 2, *root_conftest.beside(sys.platform))
    for index in (1, 2):
        files = {test.split("::")[0] for test in _collected(pytester, "--part", f"{index}/2")}
        assert files == {file for file, part in dealt.items() if part == index}


def test_the_longest_file_and_the_checks_are_in_two_parts(pytester):
    """Part 1 has the checks, and was the longest part again and again. Nor is it in the last one,
    which has a step of its own on Linux."""
    _suite(pytester)
    assert "test_f0.py::test_a" in _collected(pytester, "--part", "2/3")


def test_a_part_keeps_whole_files(pytester):
    _suite(pytester)
    part = _collected(pytester, "--part", "2/3")
    files = {test.split("::")[0] for test in part}
    assert sorted(part) == sorted(f"{f}::{t}" for f in files for t in ("test_a", "test_b"))


def test_a_part_does_not_import_another_parts_files(pytester):
    _suite(pytester)
    pytester.makepyfile(test_boom="raise RuntimeError('imported')\n")
    sizes = {f.name: f.stat().st_size for f in pytester.path.glob("test_*.py")}
    stored = root_conftest.read_durations(pytester.path, sys.platform)
    boom = deal(with_new(stored, sizes), 3, *root_conftest.beside(sys.platform))["test_boom.py"]
    for index in {1, 2, 3} - {boom}:
        assert len(_collected(pytester, "--part", f"{index}/3")) > 0  # no collection error
    result = _run(pytester, "--collect-only", "-q", "--part", f"{boom}/3")
    assert result.ret == pytest.ExitCode.INTERRUPTED  # its own part does import it


def test_one_part_of_one_is_the_whole_run(pytester):
    _suite(pytester)
    assert _collected(pytester, "--part", "1/1") == _collected(pytester)


def test_the_parts_run_under_xdist(pytester):
    """CI runs each part with workers: every worker must collect the same tests, or xdist
    stops the run."""
    _suite(pytester)
    passed = []
    for index in (1, 2, 3):
        result = pytester.runpytest_inprocess("-n", "2", "--part", f"{index}/3")
        assert result.ret == pytest.ExitCode.OK, result.stdout.str()
        passed.append(result.parseoutcomes()["passed"])
    assert sum(passed) == 12


@pytest.mark.parametrize("value", ["0/3", "4/3", "2", "a/b", "1/0", "-1/2"])
def test_a_bad_part_says_how_to_write_one(pytester, value):
    _suite(pytester, files=1)
    result = _run(pytester, f"--part={value}")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*--part*I/N*for example 2/3*"])


def test_store_durations_records_the_files_that_ran(pytester):
    _suite(pytester, files=2)
    durations = pytester.path / "tests" / "durations.json"
    _store(pytester, {"test_f0.py": 99.0, "gone/test_old.py": 5.0}, plan9={"test_f1.py": 77.0})
    result = _run(pytester, "--store-durations", "test_f1.py")
    assert result.ret == pytest.ExitCode.OK
    kept = json.loads(durations.read_text(encoding="utf-8"))
    assert kept.pop("plan9") == {
        "test_f1.py": 77.0
    }  # another system's: this run knows nothing of it
    (stored,) = kept.values()
    # a file that ran is measured, one that did not keeps its time, a deleted one is dropped
    assert sorted(stored) == ["test_f0.py", "test_f1.py"]
    assert stored["test_f0.py"] == 99.0
    assert stored["test_f1.py"] >= 0.0
    assert list(durations.parent.iterdir()) == [durations]  # no staged copy left behind
    assert b"\r" not in durations.read_bytes()  # the same bytes whichever system refreshed it


def test_store_durations_under_xdist_records_every_workers_files(pytester):
    _suite(pytester)
    result = pytester.runpytest_inprocess("-n", "2", "--store-durations")
    assert result.ret == pytest.ExitCode.OK, result.stdout.str()
    assert sorted(root_conftest.read_durations(pytester.path, sys.platform)) == FILES


@pytest.mark.parametrize("xdist", [["-p", "no:xdist"], ["-n", "2"]], ids=["alone", "xdist"])
def test_a_part_in_ci_prints_how_long_each_file_took(pytester, monkeypatch, xdist):
    """The slowest first, in a group that GitHub shows folded: scripts/refresh_durations.py reads
    them there."""
    _suite(pytester)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    mine = {line.split("::")[0] for line in _collected(pytester, "--part", "1/2")}
    result = pytester.runpytest_inprocess(*xdist, "--part", "1/2")
    assert result.ret == pytest.ExitCode.OK
    lines = result.outlines
    began, ended = lines.index("::group::Time of each test file"), lines.index("::endgroup::")
    times = refresh_durations.file_times("\n".join(lines[began + 1 : ended]))
    assert set(times) == mine and len(times) == ended - began - 1
    assert list(times.values()) == sorted(times.values(), reverse=True)
    stored = root_conftest.read_durations(pytester.path, sys.platform)
    assert sorted(stored) == FILES[:4]  # it stores nothing


@pytest.mark.parametrize("args", [["--part", "1/2"], []], ids=["on your computer", "no part"])
def test_only_a_part_in_ci_prints_the_times(pytester, monkeypatch, args):
    _suite(pytester)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    if not args:
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert "file time" not in _run(pytester, *args).stdout.str()
