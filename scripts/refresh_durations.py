"""Write tests/durations.json, the time of each test file, from what CI's own runs took.

    uv run python scripts/refresh_durations.py                # the last five green runs on main
    uv run python scripts/refresh_durations.py 51676296912    # these runs, a branch's too

`--part I/N` (the root conftest.py) deals the test files over CI's parts by these times, so the
parts take as long as each other only while the times are true. Each part prints how long its
files took at the end of its log ("Time of each test file"); this reads those logs with
GitHub's `gh`, which must be signed in, and says how long the parts of each system took.

A file's time on a system is the middle one of the runs, as a runner is now and then half as fast
as another: give three runs or more. Each system's times are then put to one total and the mean
of the systems is stored, since one deal serves them all. A file whose tests no part runs
(integration or end-to-end ones) takes 0. One that is newer than the runs gets no time: the deal
estimates it.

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
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DURATIONS = "tests/durations.json"
WORKFLOW, BRANCH, RUNS = "ci.yml", "main", 5
REPOSITORY = "repos/{owner}/{repo}"  # gh fills in the one of the working folder
ACTIONS = f"{REPOSITORY}/actions"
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


def mean_of(systems: Iterable[Mapping[str, float]]) -> dict[str, float]:
    """Each file's mean time over the systems, whose times are first put to the same total: else
    the slowest system alone would say which files are long."""
    systems = list(systems)
    totals = [sum(times.values()) for times in systems]
    whole = statistics.mean(totals)
    files = {file for times in systems for file in times}
    return {
        file: statistics.mean(
            times.get(file, 0.0) * whole / total
            for times, total in zip(systems, totals, strict=True)
        )
        for file in files
    }


def write(times: Mapping[str, float], path: Path) -> None:
    text = json.dumps({f: round(times[f], 2) for f in sorted(times)}, indent=1) + "\n"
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
    times = mean_of(middle(system.runs) for system in systems.values())
    for commit in set().union(*(system.commits for system in systems.values())):
        for file in test_files(commit, gh):
            times.setdefault(file, 0.0)  # it was there and no part ran it
    kept = {file: took for file, took in times.items() if (root / file).is_file()}
    write(kept, root / DURATIONS)
    for system in systems.values():
        for line in system.longest:
            say(line)
    say(f"{DURATIONS}: {len(kept)} files, from {', '.join(sorted(systems))}")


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
