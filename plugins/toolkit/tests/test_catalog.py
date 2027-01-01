"""The toolkit's own operations: which kits there are, what one is made of, its bundles, their
cache and the doctor. They run in main, and none loads a kit's script.

Ported from debox dc3289409f21: tests/unit/test_toolkit_handlers.py (`toolkit.fetch` is
`toolkit.bundle` here)."""

from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

import pytest

import toft_toolkit
from toft.contracts import Status
from toft.core.checkout import checkout
from toft.session import operations
from toft.testing import inline_session

from .test_params import MANY
from .toolkit_helpers import error, folder, history, left_nothing, make_kit, ok, put, temp_scopes

NAMES = {"list", "show", "bundle", "verify", "cache", "doctor", "connector_schema"}
WITH_INTERFACE = {
    file.parent.name
    for file in (checkout() / "toolkit").glob("*/*/pyproject.toml")
    if "\n[tool.kit.interface]\n" in file.read_text(encoding="utf-8")
}


@pytest.fixture
def s(monkeypatch):
    """A session with the checkout's own kits, and the scope `work`; no download."""
    monkeypatch.setattr("toft_kit.downloads.http_fetch", lambda url, dest: pytest.fail(url))
    with inline_session() as session:
        ok(session.dispatch("storage.create", scope="work"))
        yield session


def test_they_run_in_main_and_only_bundle_and_cache_write():
    ops = {o.name: o for o in operations([toft_toolkit.MODULE])}
    mine = {f"toolkit.{n}": ops[f"toolkit.{n}"] for n in NAMES}
    assert {o.runs_in for o in mine.values()} == {"main"}
    wrote = {n for n, o in mine.items() if o.safety_tier != "S0"}
    assert wrote == {"toolkit.bundle", "toolkit.cache"}


def test_list_says_where_each_kit_runs_and_whether_it_can(s):
    kits = {k["name"]: k for k in ok(s.dispatch("toolkit.list")).report["kits"]}
    assert len(kits) > 180
    assert kits["fixedwidth"] == {
        "name": "fixedwidth", "kind": "utility", "title": kits["fixedwidth"]["title"],
        "summary": kits["fixedwidth"]["summary"], "engine": kits["fixedwidth"]["engine"],
        "tags": kits["fixedwidth"]["tags"], "operation": "toolkit.fixedwidth",
        "ready": True, "runs_in": "main", "feature": "toolkit[fixedwidth]", "platform": None,
        "standalone": kits["fixedwidth"]["standalone"],
    }  # fmt: skip
    script = (checkout() / "toolkit/utils/fixedwidth/fixedwidth.py").as_posix()
    assert script in kits["fixedwidth"]["standalone"]
    assert kits["oracle"]["runs_in"] == "runtime" and kits["csvdoctor"]["platform"] == "csvdoctor"
    # a kit is ready when it has the interface, whichever have it now
    assert {n for n, k in kits.items() if k["ready"]} == WITH_INTERFACE


def test_list_filters(s):
    def names(**given):
        return {k["name"] for k in ok(s.dispatch("toolkit.list", **given)).report["kits"]}

    assert "kafka" in names(tag="Messaging") and "oracle" not in names(tag="messaging")
    assert "oracle" in names(kind="tool") and "fixedwidth" not in names(kind="tool")
    assert names(ready=True) == WITH_INTERFACE == names() - names(ready=False)
    assert names(engine="no such engine") == set()


def test_a_broken_kit_is_said_and_the_others_listed(kits, start):
    make_kit(kits, "fine", MANY, interface="writes = true")
    make_kit(kits, "torn", text="[project\n")
    make_kit(kits, "list")
    s = start()
    res = ok(s.dispatch("toolkit.list"))
    assert [(k["name"], k["ready"]) for k in res.report["kits"]] == [
        ("fine", True),
        ("torn", False),
    ]
    assert sorted(w.code for w in res.warnings) == ["BAD_PROCESSOR", "KIT_LEFT_OUT"]
    assert all(w.hint for w in res.warnings)
    doctor = ok(s.dispatch("toolkit.doctor"))
    assert {"BAD_PROCESSOR", "KIT_LEFT_OUT"} <= {w.code for w in doctor.warnings}


def test_show_gives_a_kits_files_and_how_it_runs(s):
    report = ok(s.dispatch("toolkit.show", name="csvdoctor", file="pyproject.toml")).report
    assert "[tool.kit]" in report["content"] and "csvdoctor.py" in report["files"]
    assert (report["operation"], report["runs_in"]) == ("toolkit.csvdoctor", "main")
    said = {k: v for k, v in report.items() if k not in ("content", "standalone")}
    assert str(checkout()) not in str(said) and checkout().as_posix() not in str(said)


@pytest.mark.parametrize(
    ("operation", "given", "code", "hint"),
    [
        ("show", {"name": "csvdoctr"}, "UNKNOWN_KIT", "`csvdoctor`"),
        ("show", {"name": "../csvdoctor"}, "UNKNOWN_KIT", "toft toolkit list"),
        ("show", {"name": "csvdoctor", "file": "../x"}, "UNKNOWN_FILE", "pyproject.toml"),
        ("bundle", {"names": ["csvdoctr"]}, "UNKNOWN_KIT", "`csvdoctor`"),
        ("bundle", {}, "INVALID_PARAMS", "--all"),
        ("bundle", {"names": ["csvdoctor"], "all": True}, "INVALID_PARAMS", "not both"),
        ("bundle", {"names": ["csvdoctor"], "to_dir": "x"}, "INVALID_PARAMS", "to_scope"),
        ("bundle", {"names": ["csvdoctor"], "mode": "fat"}, "INVALID_PARAMS", "slim"),
        ("bundle", {"names": ["csvdoctor"], "target": "linux"}, "INVALID_PARAMS", "--mode box"),
        ("bundle", {"names": ["csvdoctor"], "to_scope": "gone"}, "SCOPE_NOT_FOUND", ""),
        ("cache", {"clean": "whels"}, "INVALID_PARAMS", "wheels"),
    ],
)
def test_what_is_wrong_is_said_with_its_fix(s, operation, given, code, hint):
    e = error(s.dispatch(f"toolkit.{operation}", **given), code)
    assert hint in e.hint, e.hint
    assert "csvdoctr" not in e.message and "`kit " not in e.hint


def test_a_bundle_goes_to_the_toolkits_own_scope(s):
    res = ok(s.dispatch("toolkit.bundle", names=["csvdoctor", "sqlite"]))
    rows = [(r["to_scope"], r["to_dir"], r["to_name"]) for r in res.report["files"]]
    assert ("toolkit", "dist", "csvdoctor-slim.zip") in rows and len(rows) == 4
    dist = folder(s, "toolkit") / "dist"
    with zipfile.ZipFile(dist / "csvdoctor-slim.zip") as archive:
        assert "csvdoctor/csvdoctor.py" in archive.namelist()
    assert [b["kit"] for b in res.report["bundles"]] == ["csvdoctor", "sqlite"]
    left_nothing(s)

    error(s.dispatch("toolkit.bundle", names=["sqlite"]), "FILE_EXISTS")
    ok(s.dispatch("toolkit.bundle", names=["sqlite"], if_exists="overwrite"))

    good = s.dispatch("toolkit.verify", zip="toolkit:dist/csvdoctor-slim.zip")
    assert ok(good).report["checksum_ok"] is True and good.report["kit"] == "csvdoctor"


def test_a_bundle_goes_to_a_scope_of_the_users(s, tmp_path):
    asked = {"names": ["sqlite"], "to_scope": "work", "to_dir": "zips"}
    dry = ok(s.dispatch("toolkit.bundle", dry_run=True, **asked)).report
    assert [r["to_name"] for r in dry["would_write"]] == [
        "sqlite-slim.zip", "sqlite-slim.zip.sha256",
    ]  # fmt: skip
    assert not (folder(s, "work") / "zips").exists()
    ok(s.dispatch("toolkit.bundle", **asked))
    made = folder(s, "work") / "zips" / "sqlite-slim.zip"
    assert made.is_file()

    outside = tmp_path / "copy.zip"  # as `kit bundle` leaves one, outside toft
    shutil.copy(made, outside)
    report = ok(s.dispatch("toolkit.verify", zip=str(outside))).report
    assert report["checksum_ok"] is None and str(tmp_path) not in str(report)


def test_one_kit_that_fails_keeps_the_others(kits, start, monkeypatch):
    """Which one failed is in the report; what a program said of it is not kept."""
    from toft_kit import api
    from toft_kit.errors import ExecutionFailed

    real = api.bundle_kit

    def bundle_kit(name, **options):
        if name == "mysql":
            raise ExecutionFailed("COMMAND_FAILED", "uv pip failed: hunter2", hint="`kit doctor`.")
        return real(name, **options)

    monkeypatch.setattr(api, "bundle_kit", bundle_kit)
    with inline_session() as s:
        res = s.dispatch("toolkit.bundle", names=["sqlite", "mysql"])
        assert res.status is Status.PARTIAL
        (e,) = res.errors
        assert e.code == "COMMAND_FAILED" and "mysql" in e.message and "hunter2" not in e.message
        assert "toft toolkit doctor" in e.hint
        assert [b["kit"] for b in res.report["bundles"]] == ["sqlite"]
        assert res.report["failed"] == [{"kit": "mysql", "said": "uv pip failed: hunter2"}]
        assert "hunter2" not in history(s)
        res = s.dispatch("toolkit.bundle", names=["mysql"])
        assert res.status is Status.FAILED and temp_scopes(s) == []


@pytest.mark.parametrize("page", ["utf-8", "cp437"])
def test_what_a_program_said_of_a_bundle_is_in_the_report_alone(kits, start, monkeypatch, page):
    """`toft_kit` runs uv in toft's own process and quotes its last lines. They may hold anything,
    in any page, and the call knows no secret to look for: so no error and no run quotes them."""
    from toft_kit import api, downloads

    said = "print it: Krähe-4711".encode(page)
    program = f"import os; os.write(2, {said!r}); raise SystemExit(3)"

    def bundle_kit(name, **options):
        downloads.run_checked([sys.executable, "-c", program])

    monkeypatch.setattr(api, "bundle_kit", bundle_kit)
    with inline_session() as s:
        res = s.dispatch("toolkit.bundle", names=["mysql"])
        assert "he-4711" in res.report["failed"][0]["said"]
        (e,) = res.errors
        assert e.code == "COMMAND_FAILED" and "4711" not in f"{e.message}{e.hint}"
        assert "4711" not in history(s)


def test_what_verify_finds_is_a_partial_result(s, tmp_path):
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr("sqlite/.env", "HUNTER2=real\n")
        archive.comment = b"kit:sqlite mode=slim target=- commit=- dirty=false kit=0.1.0"
    res = s.dispatch("toolkit.verify", zip=str(bad))
    assert res.status is Status.PARTIAL and res.report["ok"] is False
    (e,) = res.errors
    assert e.code == "BUNDLE_PROBLEM" and "HUNTER2" not in f"{e.message}{e.hint}"
    assert any("HUNTER2" in p for p in res.report["problems"])

    put(s, "x.zip", "no zip", scope="work")
    assert "x.zip" in error(s.dispatch("toolkit.verify", zip="work:x.zip"), "BAD_ZIP").message
    error(s.dispatch("toolkit.verify", zip="work:none.zip"), "FILE_NOT_FOUND")


def test_the_cache_is_in_the_toolkits_scope(s, monkeypatch, tmp_path):
    monkeypatch.setenv("TOFT_KIT_CACHE", str(tmp_path / "kits-own"))  # `kit`'s, not toft's
    assert ok(s.dispatch("toolkit.cache")).report["bytes"] == 0
    ok(s.dispatch("toolkit.bundle", names=["sqlite"]))  # its first write makes the scope
    put(s, "cache/wheels/a.whl", b"12345", scope="toolkit")
    put(s, "cache/uv/uv", b"123", scope="toolkit")

    report = ok(s.dispatch("toolkit.cache")).report
    assert (report["bytes"], report["folder"]) == (8, "toolkit:cache")
    dry = ok(s.dispatch("toolkit.cache", clean="wheels", dry_run=True)).report
    assert dry["would_remove_bytes"] == 5
    assert ok(s.dispatch("toolkit.cache", clean="wheels")).report["removed_bytes"] == 5
    assert ok(s.dispatch("toolkit.cache")).report["bytes"] == 3
    assert not (tmp_path / "kits-own").exists()


def test_a_box_downloads_into_the_toolkits_cache(monkeypatch, capsys):
    from toft_kit.downloads import hashes

    seen = {}

    class Downloads:
        def __init__(self, cache_dir, **more):
            seen["cache"] = Path(cache_dir)

        def uv_binary(self, target):
            seen["cache"].joinpath("uv").write_bytes(b"uv")
            return seen["cache"] / "uv"

        def compared(self, part):
            return hashes(part)

    monkeypatch.setattr("toft_kit.downloads.CachedDownloads", Downloads)
    with inline_session() as s:
        res = ok(s.dispatch("toolkit.bundle", names=["sqlite"], mode="box", target="linux"))
        assert "sqlite-box-linux.zip" in [r["to_name"] for r in res.report["files"]]
        assert seen["cache"] == folder(s, "toolkit") / "cache"
    assert "toolkit: getting uv for linux" in capsys.readouterr().err


def test_doctor_is_offline_and_writes_nothing(s, monkeypatch):
    from toft_kit import api

    monkeypatch.setattr(api, "_reach", lambda url, timeout: "error (URLError)")
    res = ok(s.dispatch("toolkit.doctor"))
    assert res.warnings == () and res.report["kits"] > 180
    assert "toolkit" not in [
        r["name"] for r in ok(s.dispatch("storage.list")).report["scopes"]
    ]  # its scope is made when a bundle needs it
    asked = ok(s.dispatch("toolkit.doctor", network=True))
    assert {w.code for w in asked.warnings} == {"NOT_REACHED"} and len(asked.warnings) == 3


def test_without_git_the_doctor_notes_it_and_finds_nothing(s, monkeypatch):
    monkeypatch.setattr("toft_toolkit.catalog.find_program", lambda name: None)
    res = ok(s.dispatch("toolkit.doctor"))
    (note,) = res.report["notes"]
    assert note["code"] == "GIT_MISSING" and "PATH" in note["message"] and res.warnings == ()


def test_doctor_names_a_kit_no_runtime_can_install(kits, start):
    make_kit(kits, "added", MANY, dependencies=["segno>=1.6"], interface="writes = true")
    plugin = kits / "plugins" / "toolkit"
    plugin.mkdir(parents=True)
    (plugin / "pyproject.toml").write_text(
        '[project]\nname = "toft-toolkit"\nversion = "0.1.0"\n'
        "[project.optional-dependencies]\nrun = []\n[tool.toft]\ntitle = 'Toolkit'\n",
        encoding="utf-8",
    )
    (w,) = ok(start().dispatch("toolkit.doctor")).warnings
    assert w.code == "KIT_EXTRAS_STALE" and "added" in w.message
    assert "scripts/gen_kit_extras.py" in w.hint


def test_without_the_toolkits_package_a_bundle_says_so(monkeypatch, s):
    for name in ("toft_kit", *(n for n in sys.modules if n.startswith("toft_kit."))):
        monkeypatch.setitem(sys.modules, name, None)
    for operation, given in (
        ("toolkit.bundle", {"names": ["sqlite"]}),
        ("toolkit.zip", {"name": "sqlite", "size": "slim"}),
        ("toolkit.zip", {"name": "sqlite"}),
        ("toolkit.zip_sizes", {"name": "sqlite"}),
    ):
        e = error(s.dispatch(operation, **given), "TOOLKIT_MISSING")
        assert "uv sync" in e.hint
    for operation in ("toolkit.list", "toolkit.zips", "toolkit.gc"):  # they need none of it
        ok(s.dispatch(operation))
    assert "TOOLKIT_MISSING" in {w.code for w in ok(s.dispatch("toolkit.doctor")).warnings}


def test_the_cli_bundles_and_verifies(monkeypatch, capsys, cli):
    code, _, err = cli("toolkit", "bundle", "sqlite", "--json")
    assert code == 0, err
    code, _, err = cli("toolkit", "verify", "toolkit:dist/sqlite-slim.zip")
    assert code == 0, err
    code, out, _ = cli("toolkit", "list", "--kind", "utility", "--ready")
    assert code == 0 and "fixedwidth" in out and "oracle" not in out
