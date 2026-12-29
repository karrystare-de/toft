"""toft.core.errors: the error every expected failure raises, and the close-name hint."""

from __future__ import annotations

import copy
import json
import pickle
import subprocess
import sys
from pathlib import Path

import pytest

from toft.core.errors import (
    ErrorCategory,
    HandlerError,
    Place,
    about,
    add_hint,
    close_names,
    did_you_mean,
    with_names,
)

CATEGORIES = [
    "INVALID_INPUT",
    "NOT_FOUND",
    "PERMISSION",
    "CONFLICT",
    "UNSUPPORTED",
    "RESOURCE",
    "EXTERNAL",
    "INTERNAL",
]


def test_the_categories_are_the_eight_the_design_names():
    assert [c.value for c in ErrorCategory] == CATEGORIES


@pytest.mark.parametrize("category", list(ErrorCategory))
def test_an_error_takes_each_category(category):
    error = HandlerError(category, "SOME_CODE", "it failed", hint="fix it")

    assert error.category is category
    assert (error.code, error.message, error.hint) == ("SOME_CODE", "it failed", "fix it")
    assert HandlerError(category, "SOME_CODE", "it failed").hint is None


@pytest.mark.parametrize("category", ["NOT_FOUND", "BROKEN", None])
def test_a_category_that_is_not_an_error_category_is_refused(category):
    with pytest.raises(TypeError, match="ErrorCategory"):
        HandlerError(category, "SOME_CODE", "it failed")


@pytest.mark.parametrize("code", ["", "not_found", "Not_Found", "_X", "X-Y", "1X", "X Y"])
def test_a_code_that_is_not_upper_case_is_refused(code):
    with pytest.raises(ValueError, match="code"):
        HandlerError(ErrorCategory.NOT_FOUND, code, "gone")


def test_str_repr_pickle_and_copy_keep_every_part():
    err = HandlerError(ErrorCategory.NOT_FOUND, "NOPE", "gone", hint="try x", at=Place(2, 7, 5))
    err.param = "name"

    assert str(err) == "NOPE: gone"
    assert repr(err) == "HandlerError(NOT_FOUND, 'NOPE', 'gone')"
    for clone in (pickle.loads(pickle.dumps(err)), copy.copy(err)):
        assert (clone.category, clone.code, clone.message, clone.hint) == (
            ErrorCategory.NOT_FOUND,
            "NOPE",
            "gone",
            "try x",
        )
        assert (clone.at, clone.param) == (Place(2, 7, 5), "name")


def test_what_is_refused_about_a_param_says_which():
    def refuse(param: str | None = None) -> None:
        with about("due"):
            raise HandlerError(ErrorCategory.INVALID_INPUT, "NO", "no", param=param)

    for given, said in ((None, "due"), ("end", "end")):  # the one within knows better
        with pytest.raises(HandlerError) as caught:
            refuse(given)
        assert caught.value.param == said
    with pytest.raises(KeyError), about("due"):
        raise KeyError("no refusal")


def test_did_you_mean_names_the_closest_name():
    assert did_you_mean("tabel", ["table", "tables"]) == "Did you mean `table`?"
    assert did_you_mean("tabel", iter(["tables", "table"])) == "Did you mean `table`?"


def test_did_you_mean_looks_past_the_case_of_a_name():
    assert did_you_mean("N", ["li", "n"]) == "Did you mean `n`?"
    assert did_you_mean("ids", ["IDS", "late"]) == "Did you mean `IDS`?"
    assert close_names("LAT", ["Late", "lat", "LATE", "x"]) == ["lat", "Late", "LATE"]


def test_did_you_mean_is_empty_when_nothing_is_close():
    assert did_you_mean("zzz", ["table", "tables"]) == ""
    assert did_you_mean("table", []) == ""


def test_with_names_gives_the_closest_name_and_every_one():
    said = with_names("s has no 'dmeo'.", "dmeo", ["sessions", "demo"], "Command groups")
    assert said == "s has no 'dmeo'. Did you mean `demo`? Command groups: demo, sessions."
    assert with_names("No 'zz'.", "zz", ["b", "a"]) == "No 'zz'. Names: a, b."
    assert with_names("x has no operation 'zz'.", "zz", []) == "x has no operation 'zz'."


def test_more_is_added_to_the_hint_an_error_has_and_only_to_a_handler_error():
    error = HandlerError(ErrorCategory.INTERNAL, "X", "it failed", "Try again.")
    add_hint(error, "A file is left: a.csv.")
    assert error.hint == "Try again. A file is left: a.csv."
    bare = HandlerError(ErrorCategory.INTERNAL, "X", "it failed")
    add_hint(bare, "A file is left: a.csv.")
    assert bare.hint == "A file is left: a.csv."
    add_hint(KeyboardInterrupt(), "it has no hint to add to")


KEPT = """
import importlib, json, pathlib, pkgutil

def of_one(name):
    try:
        module = importlib.import_module(name)
    except ImportError:  # it is for another system
        return []
    its = [m for m in vars(module).values() if isinstance(m, type) and m.__module__ == name]
    return [(name, key) for one in (module, *its) for key, value in vars(one).items()
            if any(isinstance(v, BaseException) for v in in_it(value))]

def in_it(value):
    if isinstance(value, dict):
        return list(value.values())
    return list(value) if isinstance(value, (tuple, list, set, frozenset)) else [value]

plugins = sorted(p.name for p in pathlib.Path("plugins").glob("*/src/toft_*"))
names = [
    module.name
    for package in ("toft", *plugins)
    for module in pkgutil.walk_packages(importlib.import_module(package).__path__, package + ".")
    if not module.name.endswith("__main__")
]
print(json.dumps([names, [found for name in names for found in of_one(name)]]))
"""


def test_no_module_and_no_class_keeps_an_error_to_raise():
    """One that is raised again gets the frames of each time on top, and holds what they held: the
    console once kept every request that way. Make it anew: a function, or a `partial`."""
    root = Path(__file__).parents[3]
    ran = subprocess.run(
        [sys.executable, "-P", "-c", KEPT], cwd=root, capture_output=True, timeout=120, check=True
    )
    names, kept = json.loads(ran.stdout.splitlines()[-1])
    assert "toft.console.server" in names and "toft_docs.handlers" in names
    assert kept == []
