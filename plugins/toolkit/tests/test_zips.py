"""A kit as a zip for another computer, which toft keeps for seven days (`toolkit.zip`)."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest
from toft_kit import api, bundle, downloads

from toft.core import paths
from toft.core.ids import new_id
from toft.core.scoped_paths import ScopedPath
from toft.core.sizes import watched
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import (
    LINK_KINDS,
    FakeRun,
    clock_at,
    fill_disk,
    folder_link,
    inline_session,
    read_all,
    remove_folder_link,
)
from toft_toolkit.package import SIZES, SYSTEMS

from .toolkit_helpers import error, folder, left_nothing, make_kit, ok, temp_scopes, with_kits
from .zip_helpers import LOCK, MONDAY, kept, on_its_way, uv_makes

MARK = "a-value-of-the-owners"


@pytest.fixture
def s(demo, uv, start) -> Session:
    return start()


def names_in(path: str) -> list[str]:
    with zipfile.ZipFile(path) as z:
        return sorted(name.removeprefix("demo/") for name in z.namelist())


SLIM = [".env", "demo.py", "pyproject.toml"]
IN = {
    ("slim", None): SLIM,
    ("box", "windows"): [*SLIM, "run.cmd", "uv.exe"],
    ("box", "linux"): [*SLIM, "run.sh", "uv"],
    ("package", "windows"): [
        *SLIM, "python/cpython-3.12.13-demo/python.exe", "run.cmd", "uv.exe", "wheels/",
        "wheels/demo_dep-1.0-cp312-none-any.whl",
    ],
}  # fmt: skip


@pytest.mark.parametrize(("size", "system"), IN)
def test_a_zip_is_made_where_only_toft_keeps_it(s, size, system):
    with clock_at(MONDAY):
        made = ok(s.dispatch("toolkit.zip", name="demo", size=size, system=system)).report
    where = Path(made["path"])
    assert names_in(made["path"]) == IN[size, system]
    data = where.read_bytes()
    assert made["sha256"] == hashlib.sha256(data).hexdigest() and made["bytes"] == len(data)
    said = where.with_name(where.name + ".sha256").read_text(encoding="utf-8")
    assert said == f"{made['sha256']}  {where.name}\n"
    assert where.name == made["file"] == ("-".join(x for x in ("demo", size, system) if x) + ".zip")
    assert made["last_day"] == "2027-01-11" and made["already"] is False
    assert folder(s, "toolkit") in where.parents
    for scope in ("raw", "work"):
        assert list(folder(s, scope).iterdir()) == []
    assert temp_scopes(s) == []


def test_the_same_zip_is_had_again_and_it_says_since_when(s, demo, releases):
    with clock_at(MONDAY) as clock:
        first = ok(s.dispatch("toolkit.zip", name="demo", system="windows")).report
        clock.move(days=5)
        again = ok(s.dispatch("toolkit.zip", name="demo", system="windows")).report
        assert again == {**first, "already": True}  # its `made_at` and `last_day` too
        assert releases.asked == ["windows"]
        other = ok(s.dispatch("toolkit.zip", name="demo", system="linux")).report
        slim = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
        assert len({first["id"], other["id"], slim["id"]}) == 3
        (demo / "demo.py").write_bytes((demo / "demo.py").read_bytes() + b"# a new version\n")
        newer = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    assert newer["id"] != slim["id"] and newer["already"] is False
    assert len(ok(s.dispatch("toolkit.zips")).report["zips"]) == 4  # the one before stays too


def test_the_sizes_and_systems_are_the_toolkits_own():
    """They are named twice, as main may lack `toft_kit`."""
    assert (SIZES, {*SYSTEMS}) == (bundle.MODES, {*bundle.TARGETS})


def test_slim_is_one_file_for_both_systems(s):
    first = ok(s.dispatch("toolkit.zip", name="demo", size="slim", system="linux")).report
    again = ok(s.dispatch("toolkit.zip", name="demo", size="slim", system="windows")).report
    assert again["already"] is True and again["id"] == first["id"] and first["system"] is None


def test_a_computer_that_is_neither_windows_nor_linux_has_to_say_which(s, monkeypatch):
    monkeypatch.setattr(bundle, "default_target", lambda: None)
    refused = error(s.dispatch("toolkit.zip", name="demo"), "INVALID_PARAMS")
    assert "--system windows" in refused.hint
    assert ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report["already"] is False


def test_a_kit_that_is_not_there_is_refused_with_the_closest_name(s):
    for operation in ("toolkit.zip", "toolkit.zip_sizes"):
        assert "demo" in error(s.dispatch(operation, name="demos"), "UNKNOWN_KIT").hint


def test_in_a_terminal_it_says_where_the_zip_is(cli):
    code, out, _ = cli("toolkit", "zip", "sqlite", "--size", "slim")
    said = dict(line.split(": ", 1) for line in out.splitlines())
    assert code == 0 and Path(said["path"]).is_file() and said["run"] == "uv run sqlite.py"
    code, out, _ = cli("toolkit", "zips")
    assert code == 0 and "sqlite-slim.zip" in out and "weighs" in out and said["last_day"] in out
    code, out, _ = cli("toolkit", "zip-sizes", "sqlite")
    assert code == 0 and "uv (" in out and "{" not in out  # words, and no JSON
    code, out, _ = cli("toolkit", "zip-delete", "sqlite-slim.zip")
    assert code == 0 and not Path(said["path"]).exists()
    code, _, err = cli("toolkit", "zips")
    assert code == 0 and "toolkit zip NAME" in err


# -- seven days ----------------------------------------------------------------------------------


def test_after_its_last_day_it_goes_with_its_sha256_and_one_in_a_scope_stays(s):
    with clock_at(MONDAY) as clock:
        made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
        ok(s.dispatch("toolkit.bundle", names=["demo"], to_scope="raw"))
        clock.move(days=7)  # its last day, to the end of it
        assert ok(s.dispatch("toolkit.gc")).report["deleted"] == 0
        assert ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report["already"] is True
        clock.move(days=1)
        assert ok(s.dispatch("toolkit.zips")).report["zips"] == []  # nobody cleaned up yet
        error(s.dispatch("toolkit.zip_open", zip=made["id"]), "ZIP_NOT_FOUND")
        assert ok(s.dispatch("toolkit.gc", dry_run=True)).report["deleted"] == 1
        assert len(kept(s)) == 3
        gone = ok(s.dispatch("toolkit.gc")).report
        assert gone == {"deleted": 1, "anew": 0, "halves": False, "dry_run": False}
    assert kept(s) == [] and temp_scopes(s) == []
    left = {p.name for p in folder(s, "raw").rglob("*") if p.is_file()}
    assert left == {"demo-slim.zip", "demo-slim.zip.sha256"}


def test_the_next_zip_cleans_up_after_the_ones_before(s, demo):
    with clock_at(MONDAY) as clock:
        ok(s.dispatch("toolkit.zip", name="demo", size="slim"))
        clock.move(days=8)
        made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    assert made["already"] is False and made["last_day"] == "2027-01-19"
    assert len(kept(s)) == 3


def test_the_cleaning_up_of_runs_takes_the_old_ones_too(s):
    with clock_at(MONDAY) as clock:
        ok(s.dispatch("toolkit.zip", name="demo", size="slim"))
        assert "zips" not in ok(s.dispatch("runs.gc")).report
        clock.move(days=8)
        would = ok(s.dispatch("runs.gc", dry_run=True)).report
        assert would["zips"] == 1 and len(kept(s)) == 3
        done = ok(s.dispatch("runs.gc")).report
        assert done["zips"] == 1 and kept(s) == []
        for said in (would["hint"], done["hint"]):
            assert said.startswith("Nothing to delete but 1 old zip: no run is older")


def test_a_clock_that_was_put_back_keeps_none_for_longer(s):
    with clock_at(MONDAY.replace(year=2031)):
        made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    with clock_at(MONDAY) as clock:
        seen = ok(s.dispatch("toolkit.zips")).report["zips"]
        assert [(z["id"], z["last_day"]) for z in seen] == [(made["id"], "2027-01-11")]
        assert ok(s.dispatch("toolkit.gc")).report["deleted"] == 0  # its seven days begin now
        clock.move(days=7)
        assert [z["last_day"] for z in ok(s.dispatch("toolkit.zips")).report["zips"]] == [
            "2027-01-11"
        ]
        clock.move(days=1)
        assert ok(s.dispatch("toolkit.gc")).report["deleted"] == 1
    assert kept(s) == []


def test_who_downloads_one_reads_it_to_its_end_though_it_goes_meanwhile(s):
    with clock_at(MONDAY) as clock:
        made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
        opened = ok(s.dispatch("toolkit.zip_open", zip=made["id"]))
        assert opened.report == {
            "id": made["id"], "name": "demo-slim.zip", "media": "application/zip",
            "bytes": made["bytes"],
        }  # fmt: skip
        clock.move(days=8)
        with opened.value.open("rb", shared=True) as reads:
            head = reads.read(10)
            done = ok(s.dispatch("toolkit.gc"))
            whole = head + reads.read()
        assert hashlib.sha256(whole).hexdigest() == made["sha256"]
        assert done.report["deleted"] == 1 and done.warnings == ()
    assert kept(s) == [] and temp_scopes(s) == []


def test_only_what_toft_put_there_is_looked_at(s):
    made = [
        ok(s.dispatch("toolkit.zip", name="demo", size="slim", **{})).report,
        ok(s.dispatch("toolkit.zip", name="demo", system="linux")).report,
        ok(s.dispatch("toolkit.zip", name="demo", system="windows")).report,
    ]
    zips = folder(s, "toolkit") / "zips"
    (zips / "mine").mkdir()
    (zips / "mine" / "notes.txt").write_text("the owner's", encoding="utf-8")
    (zips / made[0]["id"] / "zip.json").write_text("{", encoding="utf-8")
    other = zips / made[1]["id"] / "zip.json"
    said = json.loads(other.read_text(encoding="utf-8"))
    other.write_text(json.dumps({**said, "schema_version": 9}), encoding="utf-8")
    (zips / made[2]["id"] / "zip.json").unlink()
    assert ok(s.dispatch("toolkit.zips")).report["zips"] == []
    assert ok(s.dispatch("toolkit.gc")).report["deleted"] == 3
    assert kept(s) == ["mine/notes.txt"]


def test_a_record_that_names_another_file_gives_none_and_loses_none(s):
    made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    its = Path(made["path"]).parent
    notes = its / "notes.txt"
    notes.write_text("the owner's", encoding="utf-8")
    said = json.loads((its / "zip.json").read_text(encoding="utf-8"))
    hash_ = hashlib.sha256(notes.read_bytes()).hexdigest()
    other = {**said, "file": notes.name, "bytes": notes.stat().st_size, "sha256": hash_}
    (its / "zip.json").write_text(json.dumps(other), encoding="utf-8")
    assert ok(s.dispatch("toolkit.zips")).report["zips"] == []
    error(s.read("toolkit.zip_open", zip=made["id"]), "ZIP_NOT_FOUND")
    ok(s.dispatch("toolkit.gc"))
    assert kept(s) == [f"{made['id']}/notes.txt"]


def test_a_folder_that_somebody_copied_is_no_second_zip(s):
    made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    its = Path(made["path"]).parent
    shutil.copytree(its, its.with_name(new_id()))
    assert [z["id"] for z in ok(s.dispatch("toolkit.zips")).report["zips"]] == [made["id"]]
    assert ok(s.dispatch("toolkit.gc")).report["deleted"] == 1
    assert {path.split("/")[0] for path in kept(s)} == {made["id"]}


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_a_link_to_a_folder_elsewhere_is_refused_and_loses_nothing(s, tmp_path, kind):
    made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    its = Path(made["path"]).parent
    elsewhere = tmp_path / its.name
    its.rename(elsewhere)
    folder_link(its, elsewhere, kind)
    there = sorted(elsewhere.iterdir())
    with clock_at(MONDAY) as clock:
        clock.move(days=30)
        for operation in ("toolkit.zips", "toolkit.gc"):
            why = error(s.dispatch(operation), "PATH_OUTSIDE_SCOPE")
            assert "Remove the link" in why.hint
    remove_folder_link(its)
    assert sorted(elsewhere.iterdir()) == there
    assert ok(s.dispatch("toolkit.zips")).report["zips"] == []


def test_one_that_is_not_what_its_hash_says_is_made_again(s):
    made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    whole = Path(made["path"]).read_bytes()
    Path(made["path"]).write_bytes(whole[:-1] + bytes([whole[-1] ^ 1]))
    again = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    assert again["already"] is False and again["id"] != made["id"]
    assert hashlib.sha256(Path(again["path"]).read_bytes()).hexdigest() == again["sha256"]
    Path(again["path"]).write_bytes(b"cut short")  # as a full disk leaves one
    assert ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report["already"] is False
    assert len(kept(s)) == 3 and temp_scopes(s) == []


def test_one_that_is_not_what_its_hash_says_is_given_to_nobody(s):
    made = ok(s.dispatch("toolkit.zip", name="demo", size="box", system="linux")).report
    given = s.read("toolkit.zip_open", zip=made["id"])
    assert ok(given).report["name"] == "demo-box-linux.zip"
    data = Path(made["path"]).read_bytes()
    Path(made["path"]).write_bytes(b"x" + data[1:])
    refused = s.read("toolkit.zip_open", zip=made["id"])
    assert refused.value is None
    why = error(refused, "ZIP_NOT_WHOLE")
    assert "toft toolkit zip demo --size box --system linux" in why.hint
    slim = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    Path(slim["path"]).write_bytes(b"x" * slim["bytes"])
    why = error(s.read("toolkit.zip_open", zip=slim["id"]), "ZIP_NOT_WHOLE")
    assert why.hint.endswith("toft toolkit zip demo --size slim")


def test_one_that_can_not_be_read_just_now_is_not_taken_for_a_damaged_one(s, monkeypatch):
    made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    with monkeypatch.context() as held:
        real = ScopedPath.read_bytes

        def read_bytes(self: ScopedPath) -> bytes:
            if self.name == "zip.json":
                raise PermissionError(13, "Permission denied")
            return real(self)

        held.setattr(ScopedPath, "read_bytes", read_bytes)
        assert ok(s.dispatch("toolkit.zips")).report["zips"] == []
        assert ok(s.dispatch("toolkit.gc")).report["deleted"] == 0
    assert [z["id"] for z in ok(s.dispatch("toolkit.zips")).report["zips"]] == [made["id"]]


def test_a_name_typed_almost_right_gets_the_one_that_is_meant(s):
    made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    for near in (made["file"] + "s", made["id"] + "0"):
        found = error(s.dispatch("toolkit.zip_delete", zip=near), "ZIP_NOT_FOUND")
        assert f"Did you mean `{near[:-1]}`?" in found.hint


# -- looking and deleting --------------------------------------------------------------------------


def test_they_are_listed_with_their_last_day_and_none_is_no_error(s, demo):
    assert ok(s.dispatch("toolkit.zips")).report == {"zips": []}
    assert ok(s.dispatch("toolkit.gc")).report["deleted"] == 0  # and it makes nothing
    with clock_at(MONDAY) as clock:
        slim = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
        clock.move(days=1)
        box = ok(s.dispatch("toolkit.zip", name="demo", system="linux")).report
        rows = ok(s.dispatch("toolkit.zips", kit="demo")).report["zips"]
    keys = ["run", "id", "kit", "size", "system", "file", "bytes", "weighs", "made_at", "last_day"]
    assert rows == [{key: made[key] for key in keys} for made in (box, slim)]


def test_the_zips_of_one_kit_are_listed_also_when_the_kit_is_gone(kits, demo, start):
    make_kit(kits, "other", "print('other')\n", where="tools")
    with start() as s:
        ok(s.dispatch("toolkit.zip", name="demo", size="slim"))
        assert ok(s.dispatch("toolkit.zips", kit="other")).report["zips"] == []
        near = error(s.dispatch("toolkit.zips", kit="demoo"), "UNKNOWN_KIT")
        assert "Did you mean `demo`?" in near.hint
    shutil.rmtree(demo)
    with inline_session(specs=with_kits(kits)) as later:
        (kept_one,) = ok(later.dispatch("toolkit.zips", kit="demo")).report["zips"]
    assert kept_one["file"] == "demo-slim.zip"


def test_one_is_deleted_early_by_its_id_or_its_files_name(s, demo):
    first = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    (demo / "demo.py").write_bytes((demo / "demo.py").read_bytes() + b"# new\n")
    second = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    two = error(s.dispatch("toolkit.zip_delete", zip="demo-slim.zip"), "INVALID_PARAMS")
    assert first["id"] in two.hint and second["id"] in two.hint
    gone = ok(s.dispatch("toolkit.zip_delete", zip=first["id"])).report
    assert gone == {key: first[key] for key in ("id", "kit", "file", "bytes")}
    ok(s.dispatch("toolkit.zip_delete", zip="demo-slim.zip"))
    assert kept(s) == [] and temp_scopes(s) == []
    for given in (first["id"], "demo-slim.zip", "../toolkit"):
        error(s.dispatch("toolkit.zip_delete", zip=given), "ZIP_NOT_FOUND")


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere a file that is open can go")
def test_one_that_is_downloaded_can_not_be_deleted(s, monkeypatch):
    monkeypatch.setattr(paths, "DENIED_S", 0.05)
    made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    with open(made["path"], "rb"):
        error(s.dispatch("toolkit.zip_delete", zip=made["id"]), "ZIP_IN_USE")
    assert len(kept(s)) == 3
    ok(s.dispatch("toolkit.zip_delete", zip=made["id"]))


# -- what it is made from ------------------------------------------------------------------------


def parts(s: Session, **of: object) -> dict[str, object]:
    """One size of the demo kit, as `toolkit.zip_sizes` says it."""
    rows = ok(s.dispatch("toolkit.zip_sizes", name="demo")).report["sizes"]
    return next(r for r in rows if all(r[key] == value for key, value in of.items()))


def test_before_one_is_made_it_says_what_it_weighs_and_what_is_downloaded(s, releases):
    rows = ok(s.dispatch("toolkit.zip_sizes", name="demo")).report["sizes"]
    assert [(r["size"], r["system"]) for r in rows] == [
        ("slim", None), ("box", "windows"), ("box", "linux"),
        ("package", "windows"), ("package", "linux"),
    ]  # fmt: skip
    uv = {system: len(releases.archives[system]) for system in SYSTEMS}
    python, slim, box = downloads.PYTHON_BYTES, rows[0], rows[1]
    assert slim["download_bytes"] == 0 and slim["parts"] == [] and 0 < slim["bytes"] < 2000
    assert box["download_bytes"] == uv["windows"] == box["bytes"] - slim["bytes"]
    # what it needs on Windows, and not what it needs elsewhere or on another Python
    windows = parts(s, size="package", system="windows")
    assert [p["bytes"] for p in windows["parts"] if p["part"] == "wheels"] == [3000 + 200 + 40]
    linux = parts(s, size="package", system="linux")
    assert [p["bytes"] for p in linux["parts"] if p["part"] == "wheels"] == [5000 + 200]
    for system, row, wheels in (("windows", windows, 3240), ("linux", linux, 5200)):
        assert row["download_bytes"] == uv[system] + python[system] + wheels
        assert row["at_least"] is False
        assert row["bytes"] > python[system] + wheels + uv[system]
    assert releases.asked == [] and list(folder(s, "raw").parent.glob("toolkit/*")) == []


def test_who_watches_the_call_hears_how_far_it_is(s, releases):
    told: list[tuple[int, int]] = []
    with watched(lambda done, total: told.append((done, total))):
        ok(s.dispatch("toolkit.zip", name="demo", system="windows"))
    size = len(releases.archives["windows"])
    assert told[-1] == (size, size) and told == sorted(told)


def test_what_is_there_is_not_counted_and_a_zip_that_is_kept_needs_nothing(s, releases):
    with clock_at(MONDAY):
        made = ok(s.dispatch("toolkit.zip", name="demo", system="windows")).report
        box = parts(s, size="box", system="windows")
        assert (box["id"], box["last_day"]) == (made["id"], "2027-01-11")
        assert (box["bytes"], box["download_bytes"]) == (made["bytes"], 0)
        package = parts(s, size="package", system="windows")
    there = {(p["part"], p["system"]): p["there"] for p in package["parts"]}
    assert there["uv", "windows"] is True and there["python", "windows"] is False
    assert box["downloads"] == "nothing" and "uv (" not in package["downloads"]
    assert package["downloads"].startswith("Python (20.9 MiB), the packages (")
    missing = [p["bytes"] for p in package["parts"] if not p["there"]]
    assert package["download_bytes"] == sum(missing) and package["id"] is None


@pytest.mark.parametrize("lock", [LOCK.replace("-none-any", "-none-other"), "not = [toml", None])
def test_a_size_that_nobody_knows_is_said_to_be_at_least_that(s, kits, lock):
    (kits / "uv.lock").unlink()
    if lock is not None:
        (kits / "uv.lock").write_text(lock, encoding="utf-8", newline="\n")
    row = parts(s, size="package", system="linux")
    assert row["at_least"] is True
    assert [p["bytes"] for p in row["parts"] if p["part"] == "wheels"] == [None]
    assert row["weighs"].startswith("at least ") and "size not known" in row["downloads"]
    assert parts(s, size="box", system="linux")["at_least"] is False


def test_a_part_that_is_damaged_is_downloaded_again(s, releases, capsys):
    made = ok(s.dispatch("toolkit.zip", name="demo", system="windows")).report
    ok(s.dispatch("toolkit.zip_delete", zip=made["id"]))
    cached = next((folder(s, "toolkit") / "cache").rglob("uv.exe"))
    cached.write_bytes(cached.read_bytes()[:-9] + b"something")
    again = ok(s.dispatch("toolkit.zip", name="demo", system="windows")).report
    assert again["sha256"] == made["sha256"] and releases.asked == ["windows", "windows"]
    assert "is damaged: downloading it again" in capsys.readouterr().err


def test_a_part_whose_hash_alone_is_left_is_said_to_be_downloaded(s, releases):
    ok(s.dispatch("toolkit.zip", name="demo", size="package", system="windows"))
    cache = folder(s, "toolkit") / "cache"
    next(cache.rglob("uv.exe")).unlink()
    for gone in (cache / "python", cache / "wheels"):
        shutil.rmtree(next(p for p in gone.rglob("windows") if p.is_dir()))
    row = parts(s, size="package", system="windows")
    assert [p["there"] for p in parts(s, size="box", system="windows")["parts"]] == [False]
    assert row["id"] is not None
    ok(s.dispatch("toolkit.zip_delete", zip=row["id"]))
    row = parts(s, size="package", system="windows")
    assert [p["there"] for p in row["parts"]] == [False] * 3 and "uv (" in row["downloads"]


def test_a_part_that_changes_while_the_others_come_is_in_no_zip(s, uv, releases):
    """uv is compared first, and the packages can take minutes."""

    def changes(run: FakeRun) -> int | list[str]:
        if "download" in run.argv:
            exe = next((folder(s, "toolkit") / "cache" / "uv").rglob("uv.exe"))
            exe.write_bytes(b"something else")
        return uv_makes(run)

    uv.runs = changes
    package = {"name": "demo", "size": "package", "system": "windows"}
    refused = error(s.dispatch("toolkit.zip", **package), "PART_CHANGED")
    assert "uv.exe" in refused.message and "again" in refused.hint
    assert kept(s) == [] and temp_scopes(s) == []
    uv.runs = uv_makes
    with zipfile.ZipFile(ok(s.dispatch("toolkit.zip", **package)).report["path"]) as z:
        assert z.read("demo/uv.exe") != b"something else"
    assert releases.asked == ["windows", "windows"]


@pytest.mark.parametrize(
    ("env", "code"),
    [
        (f"DEMO_VALUE=\n# DEMO_VALUE={MARK}\n".encode(), "ENV_NOT_PLACEHOLDER"),
        (f"DEMO_VALUE=<value>  # {MARK}\n".encode(), "ENV_NOT_PLACEHOLDER"),
        (f"DEMO_VALUE={MARK}\n".encode("utf-16"), "ENV_NOT_UTF8"),
    ],
)
def test_a_value_where_nobody_looks_for_one_gets_into_none(s, demo, env, code):
    (demo / ".env").write_bytes(env)
    for operation, given in (
        ("toolkit.zip", {"name": "demo", "size": "slim"}),
        ("toolkit.bundle", {"names": ["demo"]}),
    ):
        refused = error(s.dispatch(operation, **given), code)
        assert "demo/.env" in refused.message and MARK not in str(refused) and refused.hint
    left_nothing(s, MARK)
    assert kept(s) == []


def test_a_download_that_is_not_what_was_released_is_refused(s, releases):
    releases.archives["linux"] += b"!"
    error(s.dispatch("toolkit.zip", name="demo", system="linux"), "CHECKSUM_MISMATCH")
    releases.status = 503
    refused = error(s.dispatch("toolkit.zip", name="demo", system="windows"), "DOWNLOAD_FAILED")
    assert "HTTPError" in refused.message and "toft toolkit doctor" in refused.hint
    assert kept(s) == [] and temp_scopes(s) == [] and on_its_way(s) == []


@pytest.mark.parametrize("said", ["error: no room (os error 112)", "OSError: [Errno 28] No space"])
def test_a_full_disk_is_said_and_leaves_nothing_half(s, uv, said):
    def full(run: FakeRun) -> int | list[str]:
        if "compile" not in run.argv:
            return uv_makes(run)
        run.says(said)
        return 1

    uv.runs = full
    error(s.dispatch("toolkit.zip", name="demo", size="package", system="windows"), "DISK_FULL")
    assert kept(s) == [] and temp_scopes(s) == []


def test_a_disk_that_is_full_as_it_is_kept_leaves_none(s, monkeypatch):
    with monkeypatch.context() as full:
        fill_disk(full, "zip.json")
        error(s.dispatch("toolkit.zip", name="demo", size="slim"), "DISK_FULL")
    assert kept(s) == [] and temp_scopes(s) == []


def test_what_a_program_says_is_for_who_asked_alone(s, uv):
    def fails(run: FakeRun) -> int | list[str]:
        if "compile" not in run.argv:
            return uv_makes(run)
        run.says(f"error: no index knows {MARK}\n")
        return 2

    uv.runs = fails
    done = s.dispatch("toolkit.zip", name="demo", size="package", system="windows")
    assert MARK in done.report["said"] and MARK not in error(done, "COMMAND_FAILED").message
    left_nothing(s, MARK)


# -- the kit changes while it is zipped ------------------------------------------------------------


def test_a_kit_that_changes_while_it_is_zipped_is_zipped_as_it_then_is(s, demo, releases):
    def changes() -> None:
        (demo / "demo.py").write_bytes((demo / "demo.py").read_bytes() + b"# v2\n")

    releases.meanwhile = changes
    made = ok(s.dispatch("toolkit.zip", name="demo", system="windows")).report
    with zipfile.ZipFile(made["path"]) as z:
        assert z.read("demo/demo.py") == (demo / "demo.py").read_bytes()
    assert ok(s.dispatch("toolkit.zip", name="demo", system="windows")).report["already"] is True
    assert len(kept(s)) == 3


def test_a_kit_that_never_rests_gives_no_zip(s, demo, monkeypatch):
    real = api.verify_zip

    def changes(path: Path, **how: object) -> dict[str, object]:
        (demo / "demo.py").write_bytes((demo / "demo.py").read_bytes() + b"# more\n")
        return real(path, **how)

    monkeypatch.setattr(api, "verify_zip", changes)
    for of in ({"size": "slim"}, {"size": "box", "system": "windows"}):
        error(s.dispatch("toolkit.zip", name="demo", **of), "KIT_CHANGING")
    assert kept(s) == [] and temp_scopes(s) == []


def test_no_value_of_a_settings_file_gets_into_one(s, demo, releases):
    def filled() -> None:
        (demo / ".env").write_text(f"DEMO_VALUE={MARK}\n", encoding="utf-8")

    releases.meanwhile = filled  # while uv comes
    done = s.dispatch("toolkit.zip", name="demo", system="windows")
    assert "DEMO_VALUE" in error(done, "ENV_NOT_PLACEHOLDER").message
    for of in ({"size": "slim"}, {"size": "box", "system": "windows"}):
        done = s.dispatch("toolkit.zip", name="demo", **of)
        assert MARK not in str(error(done, "ENV_NOT_PLACEHOLDER"))
    ok(s.dispatch("toolkit.zip_sizes", name="demo"))
    left_nothing(s, MARK)
    assert not [file for file, data in read_all(toft_home()).items() if MARK.encode() in data]
    assert kept(s) == []
