"""What a runtime takes from the checkout's uv.lock (`toft.storage.lockpins`): toft, its plugins and
all that these need, at the versions of the lock. An update that changes any of it brings the
runtime up to date, and one that changes another package's leaves it alone."""

from __future__ import annotations

import dataclasses
import sys
import time
import tomllib
from pathlib import Path

import pytest

from toft.core.checkout import checkout
from toft.storage import envdef, lockpins
from toft.storage.lockpins import digest, taken

LOCK = """version = 1
revision = 5

[[package]]
name = "toft"
version = "0.1.0"
source = { editable = "." }
dependencies = [
    { name = "pyarrow" },
    { name = "tzdata", marker = "sys_platform == 'win32'" },
]

[package.optional-dependencies]
main = [
    { name = "requests" },
]

[[package]]
name = "toft-db"
version = "0.1.0"
source = { editable = "plugins/db" }
dependencies = [
    { name = "toft" },
]

[package.optional-dependencies]
postgres = [
    { name = "psycopg", extra = ["binary"] },
]
run = [
    { name = "sqlglot" },
]

[[package]]
name = "psycopg"
version = "3.2.0"

[package.optional-dependencies]
binary = [
    { name = "psycopg-binary" },
]

[[package]]
name = "psycopg-binary"
version = "3.2.1"

[[package]]
name = "pyarrow"
version = "24.0.0"

[[package]]
name = "requests"
version = "2.32.0"

[[package]]
name = "sqlglot"
version = "28.0.0"

[[package]]
name = "tzdata"
version = "2026.1"
"""
BASE = {"pyarrow": ("24.0.0",), "tzdata": ("2026.1",)}


def test_a_runtime_takes_toft_its_features_and_what_these_need():
    assert taken(LOCK, []) == BASE  # not main's own
    assert taken(LOCK, ["db"]) == BASE | {"sqlglot": ("28.0.0",)}
    postgres = {"psycopg": ("3.2.0",), "psycopg-binary": ("3.2.1",)}
    assert taken(LOCK, ["db[postgres]"]) == BASE | {"sqlglot": ("28.0.0",)} | postgres


@pytest.mark.parametrize(
    ("old", "new", "features", "same"),
    [
        ('"3.2.1"', '"3.2.2"', ["db[postgres]"], False),  # a driver was mended
        ('"3.2.1"', '"3.2.2"', ["db"], True),  # it has none
        ('"2.32.0"', '"2.33.0"', ["db"], True),  # main's alone
        ('{ name = "pyarrow" }', '{ name = "pyarrow" },\n    { name = "requests" }', [], False),
        ("revision = 5", "revision = 6", ["db"], True),
    ],
    ids=["its driver", "another's driver", "main's own", "toft needs one more", "the file"],
)
def test_only_a_change_of_what_it_takes_changes_its_digest(old, new, features, same):
    assert LOCK.count(old) == 1
    changed = LOCK.replace(old, new)
    assert (digest(changed, features) == digest(LOCK, features)) is same


def test_it_reads_the_real_lock_as_tomllib_does():
    root = checkout()
    assert root is not None
    text = (root / "uv.lock").read_text(encoding="utf-8")
    whole = {p["name"]: (p["version"],) for p in tomllib.loads(text)["package"]}
    every = [p.name for p in (root / "plugins").iterdir() if (p / "pyproject.toml").is_file()]
    found = taken(text, [*every, "db[oracle,postgres]"])
    assert {"duckdb", "deltalake", "oracledb", "psycopg-binary"} <= found.keys()
    assert found.items() <= whole.items() and "ruff" not in found and "toft-db" not in found


def test_a_lock_that_can_t_be_read_says_nothing_of_a_runtime():
    """A pull that stopped on a conflict: every call would sync over it, and fail."""
    assert digest(LOCK.replace('name = "toft"\n', "<<<<<<< HEAD\n"), []) is None
    assert digest(LOCK.replace('[\n    { name = "pyarrow" }', "<<<<<<< HEAD\n[\n    {"), []) is None


@pytest.mark.parametrize("mark", ["<<<<<<< HEAD", "=======", ">>>>>>> theirs"])
def test_a_conflict_anywhere_in_the_lock_is_one(ck, mark):
    """Also in a package that the runtime doesn't use, and after the last."""
    d = envdef.RuntimeDef(source=str(ck), **lockpins.kept(ck, []))
    lines = LOCK.replace('"24.0.0"', '"24.0.1"').splitlines(keepends=True)
    for end in ("\n", "\r\n"):
        for n in range(len(lines) + 1):
            text = "".join([*lines[:n], f"{mark}\n", *lines[n:]]).replace("\n", end)
            assert digest(text, []) is None, n
    (ck / "uv.lock").write_bytes(text.encode())
    assert envdef.drift(d, ck, None) == {}


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('{ name = "pyarrow" }', "1"),
        ('{ name = "pyarrow" }', "{ name = [] }"),
        ('{ name = "pyarrow" }', '{ name = "pyarrow", extra = 1 }'),
        ('{ name = "pyarrow" }', "[" * 100_000),
        ('version = "24.0.0"', "version = {}"),
        ('version = "24.0.0"', 'source = 1\nversion = "24.0.0"'),
        ("\"sys_platform == 'win32'\"", "5"),
    ],
    ids=["a number", "no name", "extras", "deep", "no version", "source", "a marker"],
)
def test_no_lock_ends_a_call(ck, old, new):
    """Whatever the file holds, uv says what is wrong with it, once it is needed."""
    assert LOCK.count(old) == 1
    (ck / "uv.lock").write_text(LOCK.replace(old, new), encoding="utf-8")
    assert envdef.drift(envdef.RuntimeDef(source=str(ck)), ck, OWN) == {}


def test_a_lock_that_was_cut_ends_no_call(ck):
    for n in range(len(LOCK)):
        digest(LOCK[:n], ["db[postgres]"])
    cut = LOCK[: LOCK.index('"psycopg-binary"\nversion') + 5]  # within a package's name
    assert digest(cut, []) is None
    (ck / "uv.lock").write_bytes(LOCK.encode()[:-1] + b"\xff")
    assert envdef.drift(envdef.RuntimeDef(source=str(ck)), ck, None) == {}


def test_a_plugin_that_is_gone_from_the_lock_takes_nothing():
    """The runtime is behind by its plugin: `drift` has that from the plugin's own files."""
    assert taken(LOCK, ["db", "gone[driver]"]) == taken(LOCK, ["db"])
    assert digest(LOCK, ["db", "gone[driver]"]) == digest(LOCK, ["db"]) is not None


def test_a_package_with_a_version_for_each_system_has_both():
    """As uv locks one whose newest version is not there for each system."""
    other = LOCK + '\n[[package]]\nname = "pyarrow"\nversion = "23.0.0"\n'
    assert taken(other, []) == BASE | {"pyarrow": ("23.0.0", "24.0.0")}
    third = other.replace('"23.0.0"', '"22.0.0"')
    assert len({digest(text, []) for text in (LOCK, other, third)}) == 3
    swapped = (
        other.replace('"23.0.0"', "x").replace('"24.0.0"', '"23.0.0"').replace("x", '"24.0.0"')
    )
    assert digest(swapped, []) == digest(other, [])


@pytest.fixture
def ck(tmp_path) -> Path:
    (tmp_path / "uv.lock").write_text(LOCK, encoding="utf-8")
    return tmp_path


def test_a_runtime_differs_once_its_versions_do(ck):
    d = envdef.RuntimeDef(source=str(ck), **lockpins.kept(ck, []))
    assert envdef.drift(d, ck, None) == {}
    lock = ck / "uv.lock"
    lock.write_text(LOCK.replace('"2.32.0"', '"2.33.0"'), encoding="utf-8")
    assert envdef.drift(d, ck, None) == {}
    lock.write_text(LOCK.replace('"24.0.0"', '"24.0.1"'), encoding="utf-8")
    (changed,) = envdef.drift(d, ck, None).items()
    assert changed[0] == "uv.lock" and changed[1].runtime != changed[1].main
    assert changed[1].runtime == d.lock_pins[:12]


def its_own(lock: str, *gone: str) -> str:
    """A runtime's own lock, made from `lock`: its project, and no package named in `gone`."""
    head, *tables = lock.split("\n[[package]]\n")
    kept = [table for table in tables if table.split('"')[1] not in gone]
    mine = 'name = "toft-runtime-dev"\nversion = "0"\nsource = { virtual = "." }\n'
    return "\n[[package]]\n".join([head, mine, *kept])


OWN = its_own(LOCK, "requests", "toft-db", "sqlglot", "psycopg", "psycopg-binary")
OTHER = {"win32": "linux", "linux": "win32"}.get(sys.platform, "win32")


@pytest.mark.parametrize(
    ("own", "lock", "same"),
    [
        (OWN, LOCK, True),
        (OWN.replace('"24.0.0"', '"23.0.0"'), LOCK, False),
        (its_own(OWN, "pyarrow"), LOCK, False),  # toft needs it by now
        (None, LOCK, False),
        ("<<<<<<< HEAD", LOCK, False),
        (its_own(OWN, "tzdata"), LOCK.replace("'win32'", f"'{sys.platform}'"), False),
        (its_own(OWN, "tzdata"), LOCK.replace("'win32'", f"'{OTHER}'"), True),
        (its_own(OWN, "tzdata"), LOCK.replace("== 'win32'", f"!= '{sys.platform}'"), True),
        # what toft can't tell of here is needed: one sync more, and it is known
        (
            its_own(OWN, "tzdata"),
            LOCK.replace("sys_platform == 'win32'", "python_version < '3'"),
            False,
        ),
        (OWN, LOCK + '\n[[package]]\nname = "pyarrow"\nversion = "23.0.0"\n', False),
    ],
    ids=[
        "same",
        "another version",
        "one more",
        "no lock",
        "unreadable",
        "for this system",
        "for another",
        "not for this",
        "a marker it can't read",
        "two versions",
    ],
)
def test_one_built_before_toft_kept_them_goes_by_its_own_lock(ck, own, lock, same):
    """So an update of toft that changes none of its versions syncs nothing."""
    (ck / "uv.lock").write_text(lock, encoding="utf-8")
    old = envdef.RuntimeDef(source=str(ck))
    found = envdef.drift(old, ck, own)
    assert (found == {}) is same
    if not same:
        assert found["uv.lock"].runtime is None
    assert envdef.drift(dataclasses.replace(old, **lockpins.kept(ck, [])), ck, None) == {}


def test_the_look_of_each_call_reads_no_package(ck, monkeypatch):
    """The file as a whole is the first look: parsing it takes 50 ms."""
    d = envdef.RuntimeDef(source=str(ck), **lockpins.kept(ck, []))
    monkeypatch.setattr(lockpins, "digest", lambda *_: pytest.fail("it read the packages"))
    assert envdef.drift(d, ck, None) == {}


def test_a_lock_that_changed_elsewhere_is_looked_through_in_ms():
    root = checkout()
    assert root is not None
    text = (root / "uv.lock").read_text(encoding="utf-8")
    times = []
    for _ in range(5):
        began = time.perf_counter()
        digest(text, ["db[oracle]", "dataset"])
        times.append(time.perf_counter() - began)
    whole = time.perf_counter()
    tomllib.loads(text)
    assert min(times) < (time.perf_counter() - whole) / 2
