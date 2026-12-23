"""The index of the kits (`toolkit/kits.json`): toft starts from it, and never runs a kit by
what an old one says of it."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from toft.core.checkout import KIT_INDEX, checkout
from toft_toolkit.kits import kits_of, usable

from .toolkit_helpers import error, make_kit, ok

FAR = ["segno>=1.6,<2"]
KIT = "@dataclass\nclass Params: pass\n\ndef process(c, p): return {'a': 1}"


@pytest.fixture(scope="module")
def generator() -> Any:
    """scripts/gen_kit_extras.py, which writes the index."""
    path = checkout() / "scripts" / "gen_kit_extras.py"
    spec = importlib.util.spec_from_file_location("gen_kit_extras_for_index", path)
    made = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = made
    spec.loader.exec_module(made)
    return made


@pytest.fixture
def index(kits, generator):
    """Write the index of the kits made so far, as the generator does."""

    def write() -> None:
        (kits / KIT_INDEX).write_text(
            generator._index_text(generator.kits(kits), generator._plugin_extras(kits)),
            encoding="utf-8",
            newline="\n",
        )

    return write


def change(folder: Path, old: str, new: str) -> None:
    file = folder / "pyproject.toml"
    text = file.read_text(encoding="utf-8")
    assert old in text
    file.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def test_the_index_of_this_checkout_says_what_the_kits_do():
    root = checkout()
    held = json.loads((root / KIT_INDEX).read_text(encoding="utf-8"))["kits"]
    assert len(held) > 180 and set(held) == set(kits_of(root).by_name)


def test_a_kit_made_from_the_index_is_the_kit_its_file_says(kits, index):
    make_kit(kits, "far", KIT, dependencies=FAR, interface='writes = "fix"\nplatform = "far"')
    make_kit(kits, "later", interface=None, where="tools")
    fresh = kits_of(kits)
    index()
    assert kits_of(kits) == fresh


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("dependencies = []", 'dependencies = ["segno>=1.6,<2"]'),  # it runs elsewhere now
        ("[tool.kit.interface]", '[tool.kit.interface]\nplatform = "near"'),
    ],
)
def test_a_kit_you_changed_is_not_run_by_the_old_index(kits, start, index, old, new):
    folder = make_kit(kits, "near", KIT)
    index()
    s = start()
    change(folder, old, new)
    e = error(s.dispatch("toolkit.near"), "KIT_INDEX_STALE")
    assert "toolkit/utils/near/pyproject.toml" in e.message
    script = (kits / "scripts/gen_kit_extras.py").as_posix()
    assert "uv run --no-project python" in e.hint and script in e.hint

    index()
    usable(kits_of(kits).by_name["near"])  # toft started again


def test_a_kit_that_just_got_its_interface_says_what_to_run(kits, start, index):
    folder = make_kit(kits, "later", KIT, interface=None)
    index()
    s = start()
    error(s.dispatch("toolkit.later"), "KIT_NOT_READY")
    change(folder, 'tags = ["utility"]\n', 'tags = ["utility"]\n[tool.kit.interface]\n')
    error(s.dispatch("toolkit.later"), "KIT_INDEX_STALE")


def test_a_change_that_calling_it_does_not_rest_on_stops_nothing(kits, start, index):
    folder = make_kit(kits, "near", KIT)
    index()
    s = start()
    change(folder, 'title = "Near"', 'title = "Mine"  # hunter2')
    assert ok(s.dispatch("toolkit.near")).report["a"] == 1
    listed = ok(s.dispatch("toolkit.list"))
    assert [k["title"] for k in listed.report["kits"]] == ["Mine"]  # as it is now
    (warning,) = listed.warnings
    assert warning.code == "KIT_INDEX_STALE" and "near" in warning.message
    assert "KIT_INDEX_STALE" in {w.code for w in s.dispatch("toolkit.doctor").warnings}


def test_a_kit_you_broke_says_what_to_fix(kits, start, index):
    folder = make_kit(kits, "near", KIT)
    index()
    s = start()
    change(folder, "[project]", "[project")
    for operation, given in (("near", {}), ("show", {"name": "near"})):
        e = error(s.dispatch(f"toolkit.{operation}", **given), "BAD_PROCESSOR")
        assert "toolkit/utils/near/pyproject.toml" in e.message
    assert [w.code for w in s.dispatch("toolkit.list").warnings] == ["BAD_PROCESSOR"]


def test_a_kit_the_index_does_not_have_yet_is_there(kits, start, index):
    make_kit(kits, "near", KIT)
    index()
    make_kit(kits, "new", KIT)
    assert ok(start().dispatch("toolkit.new")).report["a"] == 1
