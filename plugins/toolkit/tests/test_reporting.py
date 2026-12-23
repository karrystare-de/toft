"""What a kit says, as toft reports it: each path by its name in toft, in one pass over a text
however many files there are."""

from __future__ import annotations

import sys
from pathlib import PurePath, PurePosixPath, PureWindowsPath

import pytest

from toft_toolkit.kits import kits_of
from toft_toolkit.params import Shape, shape_of
from toft_toolkit.reporting import Words

from .toolkit_helpers import make_kit

OUT = PureWindowsPath(r"C:\t\kit-1\out")


@pytest.fixture
def shape(kits) -> Shape:
    make_kit(kits, "say", "@dataclass\nclass Params: pass\n\ndef process(c, p): return {}")
    return shape_of(kits_of(kits).by_name["say"])


def words(shape: Shape, *named: tuple[PurePath, str]) -> Words:
    made = Words(shape, ())
    for path, label in named:
        made.path(path, label)
    return made


def calls(shape: Shape, count: int) -> int:
    """How many functions reporting a result of `count` files calls."""
    files = [OUT / f"part-{n:05}.csv" for n in range(count)]
    made = words(shape, (OUT, "work:"), *((f, f"work:{f.name}") for f in files))
    found = {"parts": [{"file": str(f), "rows": 1} for f in files]}
    made.report({})  # what it does once
    seen = 0

    def count_it(_frame, event, _arg) -> None:
        nonlocal seen
        seen += event in ("call", "c_call")

    sys.setprofile(count_it)
    try:
        report = made.report(found)
    finally:
        sys.setprofile(None)
    assert report["parts"][-1]["file"] == f"work:part-{count - 1:05}.csv"
    return seen


def test_twice_the_files_is_twice_the_work(shape):
    few, many = calls(shape, 100), calls(shape, 200)
    assert many < 2.5 * few


@pytest.mark.parametrize(
    ("said", "want"),
    [
        (r"C:\t\kit-1\out\a.csv", "work:in/x.csv"),
        ("C:/t/kit-1/out/a.csv", "work:in/x.csv"),
        (repr(r"C:\t\kit-1\out\a.csv"), "'work:in/x.csv'"),
        (r"C:\t\kit-1\out\a.csv.gz", "work:in/x.gz"),  # the longer one is another file
        (r"no C:\u\a.csv, C:\t\kit-1\out\a.csv: 2 rows", r"no C:\u\a.csv, work:in/x.csv: 2 rows"),
        (r"C:\t\kit-1\out\new\b.csv", "work:in/new/b.csv"),  # one we did not name
        (repr(r"C:\t\kit-1\out\new\b.csv"), "'work:in/new/b.csv'"),
        (r"C:\t\kit-1\out", "work:in"),
        (r"C:\t\kit-1\out\a.csvC:\t\kit-1\out\a.csv", "work:in/x.csvwork:in/x.csv"),
        (r"a\d+ in C:\t", r"a\d+ in C:\t"),  # none of ours: as it was
    ],
)
def test_a_path_is_called_what_toft_calls_it(shape, said, want):
    made = words(
        shape,
        (OUT, "work:in"),
        (OUT / "a.csv", "work:in/x.csv"),
        (OUT / "a.csv.gz", "work:in/x.gz"),
    )
    assert made.text(said) == want


def test_a_posix_path_is_too_and_nothing_is_without_files(shape):
    made = words(shape, (PurePosixPath("/t/o"), "work:"), (PurePosixPath("/t/o/a"), "work:a"))
    assert made.text("/t/o/a and /t/o/b\\c") == "work:a and work:/b\\c"
    assert Words(shape, ()).text("/t/o/a") == "/t/o/a"
