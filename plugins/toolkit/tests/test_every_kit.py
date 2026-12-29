"""Every kit of the checkout as toft has it: an operation each, where its packages say it runs,
an extra a runtime can install, and none loaded by a list, a help text or a completion.

The Toolkit workflow runs this file alone for a change of the kits only, so it needs main's
packages and no more."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest
from packaging.requirements import Requirement

import toft_toolkit
from toft.contracts import Status
from toft.core.checkout import checkout
from toft.core.errors import HandlerError
from toft.core.packages import normal
from toft.core.params import Params
from toft.runtimes.processors import kit_feature, processors_in
from toft.session import operations
from toft.storage.envdef import features_of
from toft_toolkit.kits import kits_of
from toft_toolkit.params import shape_of

from .toolkit_helpers import make_kit

ROOT = checkout()
TOMLS = {
    file.parent.name: tomllib.loads(file.read_text(encoding="utf-8"))
    for where in ("tools", "utils")
    for file in sorted((ROOT / "toolkit" / where).glob("*/pyproject.toml"))
}
# the packages the ticket says main has: a kit that needs one more runs as a job
MAIN_HAS = {"requests", "cryptography", "defusedxml", "duckdb", "pyarrow"}
KITS = kits_of(ROOT)


def _needs(name: str) -> list[Requirement]:
    return [Requirement(d) for d in TOMLS[name]["project"].get("dependencies", [])]


def test_every_kit_has_an_operation_and_runs_where_its_packages_are():
    ops = {o.name: o for o in operations([toft_toolkit.MODULE])}
    assert len(TOMLS) > 180 and KITS.problems() == ()
    wrong = []
    for name, data in TOMLS.items():
        needs = {normal(r.name) for r in _needs(name)}
        expected = "main" if needs <= MAIN_HAS else "runtime"
        writes = data["tool"]["kit"].get("interface", {}).get("writes", False)
        found = ops[f"toolkit.{name}"]
        if (found.runs_in, found.safety_tier) != (expected, "S1" if writes else "S0"):
            wrong.append((name, found.runs_in, found.safety_tier, needs))
    assert wrong == []


def test_main_has_what_the_kits_that_run_in_it_need():
    """Its own bounds allow only versions each of those kits takes: here, the one it has."""
    root = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    held = [*root["dependencies"], *root["optional-dependencies"]["main"]]
    assert {normal(Requirement(r).name) for r in held} >= MAIN_HAS
    wrong = [
        f"{kit.name}: {need}, and main has {version(need.name)}"
        for kit in KITS
        if kit.runs_in == "main"
        for need in _needs(kit.name)
        if not need.specifier.contains(version(need.name))
    ]
    assert wrong == []


def test_a_ready_kits_params_are_read_and_any_other_says_how_to_run_it():
    wrong: list[Any] = []
    for kit in KITS:
        try:
            params_cls = shape_of(kit).params_cls
            fields = dataclasses.fields(params_cls)
        except HandlerError as exc:
            said = kit.standalone in str(exc.hint)
            if kit.ready or exc.code != "KIT_NOT_READY" or not said:
                wrong.append((kit.name, exc.code, exc.hint))
            continue
        assert params_cls.__repr__ is Params.__repr__, kit.name  # it hides a secret field
        if not kit.ready or not all(f.metadata.get("help") for f in fields):
            wrong.append((kit.name, [f.name for f in fields if not f.metadata.get("help")]))
    assert wrong == []


@pytest.mark.parametrize("needs", [[], ["segno>=1.6,<2"]], ids=["main", "job"])
def test_a_kit_that_is_not_ready_says_so_through_toft(kits, start, needs):
    """In main, and while a job is planned."""
    make_kit(kits, "later", dependencies=needs, interface=None)
    res = start().dispatch("toolkit.later")
    assert (res.status, res.errors[0].code) == (Status.FAILED, "KIT_NOT_READY")


def test_storage_accepts_the_feature_of_every_kit_runtimes_lists():
    listed = [kit_feature(p.name) for p in processors_in(ROOT) if p.kind == "kit"]
    assert sorted(listed) == sorted(k.feature for k in KITS)
    (found,) = features_of(ROOT, listed).values()  # one plugin, with all their extras
    assert set(found.extras) == set(TOMLS)


COMMANDS = [
    ["--help"],
    ["toolkit", "--help"],
    ["toolkit", "list"],
    ["toolkit", "list", "--kind", "utility", "--json"],
    ["toolkit", "show", "csvdoctor"],
    ["toolkit", "doctor"],
    ["doctor"],
    ["runtimes", "plugins"],
    ["_complete", ""],
    ["_complete", "toolkit", ""],
    ["_complete", "toolkit", "csv"],
    ["_complete", "toolkit", "show", "f"],
    ["_complete", "runtimes", "install", "dev", "--kit", "f"],
]
DOCTORS = {"toolkit doctor", "doctor"}
# runs each command in one process that notes every kit's script it opens (reading its text
# included), or runs from a compiled copy, and apart from those the ones it ran
WATCHED = """
import json, sys

seen = []
ran = []

def watch(event, args):
    if event in ("open", "import", "exec"):
        text = str(args[0] if event != "exec" else getattr(args[0], "co_filename", ""))
        text = text.replace("\\\\", "/")
        script = text.endswith((".py", ".pyc")) and (
            "toolkit/tools/" in text or "toolkit/utils/" in text
        )
        described = text.endswith("/pyproject.toml") and "/toolkit/" in text
        if script or described and "/plugins/" not in text or text.startswith("toft_kit_"):
            seen.append(text)
        if script and event == "exec":
            ran.append(text)

sys.addaudithook(watch)
from toft.cli import main
from toft.session import operations

found = {}
for argv in json.loads(sys.argv[1]):
    seen.clear()
    ran.clear()
    try:
        code = main(argv)
    except SystemExit as exc:
        code = exc.code
    found[" ".join(argv)] = [code, sorted(set(seen)), sorted(set(ran))]
seen.clear()
ran.clear()
names = [o.name for o in operations()]
found["operations"] = [0, sorted(set(seen)), sorted(set(ran))]
found["names"] = names
print("RESULT " + json.dumps(found), file=sys.stderr)
"""


@pytest.fixture(scope="module")
def watched(tmp_path_factory) -> dict[str, Any]:
    home = tmp_path_factory.mktemp("home")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("TOFT_")}
    env |= {
        "TOFT_HOME": str(home),
        "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",  # never the owner's
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    last = ["toolkit", "splitfile", "--help"]  # it loads a script: for no command after it
    commands = json.dumps([["tenant", "create", "acme"], *COMMANDS, last])
    done = subprocess.run(
        [sys.executable, "-c", WATCHED, commands],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=home,
        timeout=180,
    )
    (line,) = [x for x in done.stderr.splitlines() if x.startswith("RESULT ")] or [done.stderr]
    return json.loads(line.removeprefix("RESULT ")) | {"stdout": done.stdout}


def test_no_kits_script_is_loaded_until_its_operation_is_used(watched):
    """And no file of a kit's own is read but by what is about the kits, whose hash it needs:
    a hundred kits cost every other command one file, the index. The doctor reads the scripts of the
    kits toft can run, to name one that is no Python, and runs none."""
    assert {f"toolkit.{n}" for n in TOMLS} <= set(watched["names"])  # it did list them
    assert "fixedwidth" in watched["stdout"] and "csvdoctor" in watched["stdout"]
    looks = {"toolkit list", "toolkit list --kind utility --json", "toolkit show csvdoctor",
             "toolkit doctor", "doctor", "runtimes plugins"}  # fmt: skip
    for command in [*map(" ".join, COMMANDS), "operations"]:
        code, read, ran = watched[command]
        assert code in (0, None) or (command == "doctor" and code == 5), command
        scripts = {Path(f).name.partition(".")[0] for f in read if not f.endswith(".toml")}
        # the settings of a kit's platform are in its script: `show` of that one kit loads it
        loaded = {"csvdoctor"} if command == "toolkit show csvdoctor" else set()
        assert {Path(f).stem for f in ran} == loaded, command
        looked = {k.name for k in KITS if k.ready} if command in DOCTORS else set()
        assert scripts == loaded | looked, command
        assert read == [] or command in looks, command


def test_the_watcher_sees_a_script_that_is_loaded(watched):
    """The test above would pass for one that watches nothing: a kit's own help loads its
    script, and compares its pyproject.toml's hash."""
    _, read, ran = watched["toolkit splitfile --help"]
    assert {Path(f).name.partition(".")[0] for f in read} == {"splitfile", "pyproject"}
    assert {Path(f).stem for f in ran} == {"splitfile"}


def test_a_kits_name_typed_wrong_says_the_close_one_and_not_all_of_them(cli):
    code, out, err = cli("toolkit", "csvdocter")
    assert code == 2 and "Did you mean `csvdoctor`?" in err
    assert "'csvdocter'" in err and "zookeeper" not in out + err and len(err) < 300
