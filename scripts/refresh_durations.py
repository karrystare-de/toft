"""Write tests/durations.json, each test file's time on each system, from what CI's own runs took.

    uv run python scripts/refresh_durations.py                # the last five green runs on main
    uv run python scripts/refresh_durations.py 51676296912    # these runs, a branch's too

`--part I/N` (the root conftest.py) deals the test files over CI's parts by these times, so the
parts take as long as each other only while the times are true. Each part prints how long its
files took at the end of its log ("Time of each test file"); this reads those logs with
GitHub's `gh`, which must be signed in, and says how long the parts of each system took.

A file's time on a system is the middle one of the runs, as a runner is now and then half as fast
as another: give three runs or more. Each system has times of its own, by its `sys.platform`; one
that none of the runs has, as macOS in a pull request's, keeps those that are stored. A file whose
tests no part runs (integration or end-to-end ones) takes 0. One that is newer than the runs gets no
time: the deal estimates it.

Commit the file it writes. When yours conflicts with another branch's, take either and run this
again."""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DURATIONS = "tests/durations.json"
WORKFLOW, BRANCH, RUNS = "ci.yml", "main", 5
REPOSITORY = "repos/{owner}/{repo}"  # gh fills in the one of the working folder
ACTIONS = f"{REPOSITORY}/actions"
# CI's name of each system, and `sys.platform` there, by which the root conftest.py reads the times
PLATFORMS = {"macos": "darwin", "ubuntu": "linux", "windows": "win32"}
TEST_FILE = re.compile(r"^(tests|plugins)/(.+/)?test_[^/]+\.py$")

PART = re.compile(r"^test \((?P<system>\w+)-latest, part (?P<part>\d+) of (?P<parts>\d+)\)$")
# a line of a part's log (`time_lines` in the root conftest.py), after the time GitHub puts there
FILE_TIME = re.compile(r"\bfile time +(?P<seconds>\d+\.\d+) s  (?P<file>\S+\.py)\s*$", re.MULTILINE)

Gh = Callable[[str], str]  # what GitHub answers to `gh api PATH`, as text


class RefreshError(Exception):
    """Why there are no new times, and what to do about it."""


@dataclass(frozen=True)
class Part:
    """One part of a system's tests in one run: how long its job took, and each file's time."""

    number: int
    of: int
    commit: str
    took: float
    files: Mapping[str, float]


@dataclass
class System:
    """What the runs say of one system: each run's times by file, its commit and longest part."""

    runs: list[dict[str, float]] = field(default_factory=list)
    commits: set[str] = field(default_factory=set)
    longest: list[str] = field(default_factory=list)


def ask_github(path: str) -> str:
    # a log has colours, which gh holds back unless told so; nothing here prints what a log says
    asked = ["gh", "api", "--allow-escape-sequences", path]
    try:
        done = subprocess.run(
            asked, cwd=REPO, capture_output=True, encoding="utf-8", errors="replace"
        )
    except FileNotFoundError:
        raise RefreshError("this needs GitHub's gh: https://cli.github.com") from None
    if done.returncode:
        raise RefreshError(
            f"gh api {path} failed: {done.stderr.strip()} (is gh new, and `gh auth status` ok?)"
        )
    return done.stdout


def last_runs(gh: Gh) -> list[int]:
    """The last green runs on main, newest first."""
    asked = f"branch={BRANCH}&event=push&status=success&per_page={RUNS}"
    found = json.loads(gh(f"{ACTIONS}/workflows/{WORKFLOW}/runs?{asked}"))
    return [int(run["id"]) for run in found["workflow_runs"]]


def file_times(log: str) -> dict[str, float]:
    return {found["file"]: float(found["seconds"]) for found in FILE_TIME.finditer(log)}


def _seconds(job: Mapping[str, str]) -> float:
    began, ended = (datetime.fromisoformat(job[at]) for at in ("started_at", "completed_at"))
    return (ended - began).total_seconds()


def parts_of(run: int, gh: Gh) -> dict[str, list[Part]]:
    """Each system's parts in `run`: those that passed, with the times their logs hold."""
    jobs = json.loads(gh(f"{ACTIONS}/runs/{run}/jobs?per_page=100"))["jobs"]
    named = [(PART.match(job["name"]), job) for job in jobs if job["conclusion"] == "success"]
    passed = [(name, job) for name, job in named if name is not None]
    with ThreadPoolExecutor(8) as pool:
        logs = list(pool.map(lambda one: gh(f"{ACTIONS}/jobs/{one[1]['id']}/logs"), passed))
    found: dict[str, list[Part]] = defaultdict(list)
    for (name, job), log in zip(passed, logs, strict=True):
        part, of = int(name["part"]), int(name["parts"])
        its = Part(part, of, job["head_sha"], _seconds(job), file_times(log))
        found[name["system"]].append(its)
    return dict(found)


def read_runs(runs: Iterable[int], gh: Gh, warn: Callable[[str], None]) -> dict[str, System]:
    """What each of `runs` says of each system. A system with a part that failed, or whose log
    holds no times, is left out of that run: its files would seem to take no time."""
    systems: dict[str, System] = defaultdict(System)
    for run in runs:
        for name, parts in sorted(parts_of(run, gh).items()):
            timed = [part for part in parts if part.files]
            if len(timed) < parts[0].of:
                warn(f"run {run}: {name} left out, {len(timed)} of {parts[0].of} parts have times")
                continue
            seconds: dict[str, float] = defaultdict(float)
            for part in timed:  # a file whose tests are spread over the parts is in each
                for file, took in part.files.items():
                    seconds[file] += took
            longest = max(timed, key=lambda part: part.took)
            mean = statistics.mean(part.took for part in timed)
            systems[name].runs.append(dict(seconds))
            systems[name].commits.add(longest.commit)
            systems[name].longest.append(
                f"run {run}: {name}, {longest.of} parts: {mean:.0f} s each, the longest "
                f"{longest.took:.0f} s (part {longest.number})"
            )
    return dict(systems)


def test_files(commit: str, gh: Gh) -> list[str]:
    tree = json.loads(gh(f"{REPOSITORY}/git/trees/{commit}?recursive=1"))["tree"]
    return [entry["path"] for entry in tree if TEST_FILE.match(entry["path"])]


def middle(runs: Sequence[Mapping[str, float]]) -> dict[str, float]:
    """Each file's middle time over the runs that had it."""
    files = {file for run in runs for file in run}
    return {file: statistics.median(run[file] for run in runs if file in run) for file in files}


def times_of(system: System, files: Mapping[str, Iterable[str]]) -> dict[str, float]:
    """Each file's time on a system: 0 for one that no part ran, though it was among the `files` of
    a run's commit."""
    there = {file for commit in system.commits for file in files[commit]}
    return dict.fromkeys(there, 0.0) | middle(system.runs)


def stored(path: Path) -> dict[str, dict[str, float]]:
    """The times that `path` holds, by `sys.platform`: of CI's systems alone."""
    held = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return {system: held[system] for system in PLATFORMS.values() if system in held}


def write(times: Mapping[str, Mapping[str, float]], path: Path) -> None:
    rounded = {system: {f: round(s, 2) for f, s in its.items()} for system, its in times.items()}
    text = json.dumps(rounded, indent=1, sort_keys=True) + "\n"
    stage = path.with_name(f"{path.name}.tmp")
    stage.write_text(text, encoding="utf-8", newline="\n")
    os.replace(stage, path)


def refresh(runs: Sequence[int], root: Path, gh: Gh, say: Callable[[str], None]) -> None:
    """Write `root`'s DURATIONS from `runs`, or from main's last ones when none is given."""
    chosen = list(runs) or last_runs(gh)
    systems = read_runs(chosen, gh, say)
    if not systems:
        raise RefreshError(
            f"no times in {', '.join(map(str, chosen)) or 'any run'}: CI writes them since "
            "tests/durations.json is made here. Give the runs of a branch that has this script: "
            "gh run list --workflow ci.yml"
        )
    commits = set().union(*(system.commits for system in systems.values()))
    files = {commit: test_files(commit, gh) for commit in commits}
    times = stored(root / DURATIONS)
    times |= {PLATFORMS[name]: times_of(system, files) for name, system in systems.items()}
    kept = {
        system: {file: took for file, took in its.items() if (root / file).is_file()}
        for system, its in times.items()
    }
    write(kept, root / DURATIONS)
    for system in systems.values():
        for line in system.longest:
            say(line)
    say(f"{DURATIONS}: {_said(kept, systems)}")


def _said(kept: Mapping[str, Mapping[str, float]], systems: Collection[str]) -> str:
    """How many files have times, from which systems' runs, and whose are the ones before."""
    files = {file for its in kept.values() for file in its}
    before = [
        name for name, platform in PLATFORMS.items() if name not in systems and platform in kept
    ]
    left = f"; {', '.join(before)} as {'it was' if len(before) == 1 else 'they were'}"
    return f"{len(files)} files, from {', '.join(sorted(systems))}{left if before else ''}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "runs", nargs="*", type=int, metavar="RUN", help="a run's id, as in its address"
    )
    try:
        refresh(parser.parse_args(argv).runs, REPO, ask_github, print)
    except RefreshError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
