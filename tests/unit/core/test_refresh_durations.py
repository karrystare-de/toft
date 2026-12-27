"""scripts/refresh_durations.py: the times of the CI split, by system, from what CI's runs took."""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).parents[3]
_spec = importlib.util.spec_from_file_location(
    "refresh_durations", ROOT / "scripts" / "refresh_durations.py"
)
mod = importlib.util.module_from_spec(_spec)
sys.modules["refresh_durations"] = mod  # its dataclasses look their module up there
_spec.loader.exec_module(mod)

_split = importlib.util.spec_from_file_location("root_conftest", ROOT / "conftest.py")
root_conftest = importlib.util.module_from_spec(_split)
_split.loader.exec_module(root_conftest)

SYSTEMS = ("ubuntu", "macos", "windows")
PLATFORMS = ("darwin", "linux", "win32")  # the same by `sys.platform`, as conftest.py asks for them


class FakeGitHub:
    """What `gh api` answers of runs given as {run: {system: [each part's file times]}}. A part's
    None: it failed. Every part took 100 s, and 10 s more for each part before it. `files`: what
    each run's commit had."""

    def __init__(
        self, runs: dict[int, dict[str, list[dict[str, float] | None]]], files: Sequence[str] = ()
    ) -> None:
        self.asked: list[str] = []
        self.runs, self.files = runs, files
        self.logs: dict[int, str] = {}

    def __call__(self, path: str) -> str:
        assert path.startswith("repos/{owner}/{repo}/")
        asked = path.removeprefix("repos/{owner}/{repo}/").removeprefix("actions/")
        self.asked.append(asked)
        if asked.startswith("git/trees/c0ff"):
            assert asked.endswith("?recursive=1")
            return json.dumps({"tree": [{"path": path} for path in self.files]})
        listed, _, only = asked.partition("?")
        if listed == "workflows/ci.yml/runs":
            assert {"branch=main", "event=push", "status=success"} <= set(only.split("&"))
            return json.dumps({"workflow_runs": [{"id": run} for run in self.runs]})
        if asked.startswith("runs/"):
            return json.dumps({"jobs": self._jobs(int(asked.split("/")[1]))})
        return self.logs[int(asked.split("/")[1])]

    def _jobs(self, run: int) -> list[dict[str, Any]]:
        others = ["test (ubuntu-latest)", "light main", "e2e"]
        jobs = [self._job(run, name, 0, {"tests/unit/test_no.py": 9.0}) for name in others]
        for system, parts in self.runs[run].items():
            for at, times in enumerate(parts):
                name = f"test ({system}-latest, part {at + 1} of {len(parts)})"
                jobs.append(self._job(run, name, at, times))
        return jobs

    def _job(self, run: int, name: str, at: int, times: dict[str, float] | None) -> dict[str, Any]:
        job = len(self.logs) + 1
        lines = root_conftest.time_lines(times or {})
        lines = ["1 passed in 0.01s, a file time of 3 s", *lines, "Cleaning up"]
        self.logs[job] = "".join(f"2026-12-25T00:00:00.1234567Z {line}\r\n" for line in lines)
        minutes, seconds = divmod(100 + 10 * at, 60)
        return {
            "id": job,
            "head_sha": f"c0ff{run}",
            "name": name,
            "conclusion": "failure" if times is None else "success",
            "started_at": "2026-12-25T00:00:00Z",
            "completed_at": f"2026-12-25T00:{minutes:02}:{seconds:02}Z",
        }


@pytest.fixture
def checkout(tmp_path) -> Path:
    """A checkout with two test files and the times stored before."""
    (tmp_path / "tests").mkdir()
    for name in ("test_a.py", "test_b.py"):
        (tmp_path / "tests" / name).write_text("", encoding="utf-8")
    before = {system: {"tests/test_a.py": 1.0} for system in PLATFORMS}
    (tmp_path / "tests" / "durations.json").write_text(json.dumps(before), encoding="utf-8")
    return tmp_path


def refreshed(checkout: Path, github: FakeGitHub, *runs: int) -> tuple[Any, list[str]]:
    """What is stored then, by system, and what was said."""
    said: list[str] = []
    mod.refresh(runs, checkout, github, said.append)
    text = (checkout / "tests" / "durations.json").read_bytes().decode("utf-8")
    assert "\r" not in text and text.endswith("}\n")
    kept = json.loads(text)
    assert list(kept) == sorted(kept)
    assert all(list(times) == sorted(times) for times in kept.values())
    assert [p.name for p in (checkout / "tests").iterdir() if p.suffix == ".tmp"] == []
    return kept, said


def on_each(times: dict[str, float]) -> dict[str, dict[str, float]]:
    return dict.fromkeys(PLATFORMS, times)


def everywhere(*parts: dict[str, float] | None) -> dict[str, list[dict[str, float] | None]]:
    return {system: list(parts) for system in SYSTEMS}


A, B = "tests/test_a.py", "tests/test_b.py"


def test_each_file_gets_its_middle_time_of_the_runs(checkout):
    """One runner that took twice as long over its part changes nothing."""
    runs = {n: everywhere({A: 30.0}, {B: b}) for n, b in ((1, 10.0), (2, 20.0), (3, 10.0))}
    times, said = refreshed(checkout, FakeGitHub(runs), 1, 2, 3)
    assert times == on_each({A: 30.0, B: 10.0})
    assert said[-1] == "tests/durations.json: 2 files, from macos, ubuntu, windows"


def test_each_system_keeps_its_own_times(checkout):
    run = {"ubuntu": [{A: 15.0, B: 5.0}], "macos": [{A: 3.0, B: 9.0}], "windows": [{A: 40, B: 41}]}
    times, _ = refreshed(checkout, FakeGitHub({1: run}), 1)
    assert times == {
        "darwin": {A: 3.0, B: 9.0},
        "linux": {A: 15.0, B: 5.0},
        "win32": {A: 40.0, B: 41.0},
    }
    for system, its in times.items():  # as `--part` reads them there
        assert root_conftest.read_durations(checkout, system) == its


def test_a_system_that_no_run_had_keeps_the_times_it_has(checkout):
    """A pull request's run has no macOS, unless it was asked for."""
    kept = {"darwin": {A: 7.0, "tests/test_gone.py": 9.0}, "linux": {A: 1.0}}
    (checkout / "tests" / "durations.json").write_text(json.dumps(kept), encoding="utf-8")
    run = {"ubuntu": [{A: 15.0, B: 5.0}], "windows": [{A: 40.0, B: 41.0}]}
    times, said = refreshed(checkout, FakeGitHub({1: run}), 1)
    assert times["darwin"] == {A: 7.0} and times["linux"] == {A: 15.0, B: 5.0}
    assert said[-1] == "tests/durations.json: 2 files, from ubuntu, windows; macos as it was"


def test_a_file_spread_over_the_parts_has_the_sum_of_them(checkout):
    parts = everywhere({A: 10.0, B: 4.0}, {A: 12.0})
    assert refreshed(checkout, FakeGitHub({1: parts}), 1)[0] == on_each({A: 22.0, B: 4.0})


def test_a_file_that_is_gone_is_left_out(checkout):
    parts = everywhere({A: 10.0, B: 4.0, "tests/test_gone.py": 90.0})
    assert refreshed(checkout, FakeGitHub({1: parts}), 1)[0] == on_each({A: 10.0, B: 4.0})


def test_a_file_whose_tests_no_part_runs_takes_no_time(checkout):
    """Its tests are integration ones: were it left out, the deal would think it a new one, which
    gets a time by its size. A new one, which the runs did not have yet, is left out."""
    for name in ("test_live.py", "test_new.py", "conftest.py"):
        (checkout / "tests" / name).write_text("", encoding="utf-8")
    had = [A, B, "tests/test_live.py", "tests/conftest.py", "tests/test_gone.py", "README.md"]
    github = FakeGitHub({1: everywhere({A: 10.0, B: 4.0})}, had)
    times, _ = refreshed(checkout, github, 1)
    assert times == on_each({A: 10.0, B: 4.0, "tests/test_live.py": 0.0})


def test_a_run_that_does_not_count_says_of_no_file_that_it_takes_no_time(checkout):
    runs = {1: everywhere({A: 10.0}), 2: everywhere({A: 10.0}, None)}
    github = FakeGitHub(runs)
    refreshed(checkout, github, 1, 2)
    assert [a for a in github.asked if a.startswith("git/")] == ["git/trees/c0ff1?recursive=1"]


@pytest.mark.parametrize("lacks", [None, {}], ids=["it failed", "its log holds no times"])
def test_a_system_whose_run_lacks_a_part_is_left_out_of_it(checkout, lacks):
    """Its files would seem to take no time."""
    whole, half = everywhere({A: 10.0}, {B: 4.0}), everywhere({A: 90.0}, {B: 90.0})
    half["macos"][1] = lacks
    times, said = refreshed(checkout, FakeGitHub({1: whole, 2: whole, 3: whole, 4: half}))
    assert times == on_each({A: 10.0, B: 4.0})
    assert "run 4: macos left out, 1 of 2 parts have times" in said


def test_without_a_run_given_it_reads_the_last_green_ones_on_main(checkout):
    github = FakeGitHub({7: everywhere({A: 10.0, B: 4.0}), 8: everywhere({A: 10.0, B: 4.0})})
    assert refreshed(checkout, github)[0] == on_each({A: 10.0, B: 4.0})
    assert "per_page=5" in github.asked[0]
    assert [a for a in github.asked if a.startswith("runs/")] == [
        f"runs/{run}/jobs?per_page=100" for run in (7, 8)
    ]


def test_it_says_how_long_each_system_s_parts_took(checkout):
    _, said = refreshed(checkout, FakeGitHub({1: everywhere({A: 10.0}, {B: 4.0}, {B: 1.0})}), 1)
    assert "run 1: windows, 3 parts: 110 s each, the longest 120 s (part 3)" in said


def test_without_any_times_it_says_what_to_do_and_keeps_the_stored_ones(checkout):
    before = (checkout / "tests" / "durations.json").read_bytes()
    with pytest.raises(mod.RefreshError, match="gh run list --workflow ci.yml"):
        mod.refresh([1], checkout, FakeGitHub({1: everywhere({}, {})}), lambda _: None)
    assert (checkout / "tests" / "durations.json").read_bytes() == before


def test_a_log_with_colours_is_read(monkeypatch):
    """Every log has some, and gh holds back an answer with them unless it is told not to."""

    def gh(argv: list[str], **_: Any) -> Any:
        if "--allow-escape-sequences" not in argv:
            return mod.subprocess.CompletedProcess(argv, 1, stdout="", stderr="it has colours")
        return mod.subprocess.CompletedProcess(argv, 0, stdout="\x1b[32m1 passed", stderr="")

    monkeypatch.setattr(mod.subprocess, "run", gh)
    assert mod.ask_github("repos/x/actions/jobs/1/logs") == "\x1b[32m1 passed"


def test_a_gh_that_is_missing_or_refused_is_told_of(monkeypatch, capsys):
    def missing(*_: Any, **__: Any) -> Any:
        raise FileNotFoundError

    monkeypatch.setattr(mod.subprocess, "run", missing)
    assert mod.main([]) == 1
    assert "https://cli.github.com" in capsys.readouterr().err
    refused = mod.subprocess.CompletedProcess([], 1, stdout="", stderr="HTTP 404: Not Found\n")
    monkeypatch.setattr(mod.subprocess, "run", lambda *_, **__: refused)
    assert mod.main(["12"]) == 1
    err = capsys.readouterr().err
    assert "HTTP 404" in err and "gh auth status" in err
