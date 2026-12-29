"""`runtimes doctor` with no name (ticket 28): what is wrong with the tenant's runtimes, each
finding with the command that fixes it. It changes nothing. Storage is the fake one
(`conftest.fake_storage`). `doctor NAME` is in test_maintenance.

Ported from debox 1291f13: tests/unit/runtimes/test_doctor.py."""

from __future__ import annotations

import re
import shlex

from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import describe
from toft.runtimes import locks
from toft.session import operations

from .conftest import STORE, acme, ago, ok, rows, set_row


def commands(text: str) -> list[str]:
    """The `toft runtimes OPERATION` commands a fix names."""
    return re.findall(r"toft runtimes (\w+)", text)


def test_doctor_reports_with_fixes(d, storage):
    names = ("default", "dev", "old", "auto-1a2b", "auto-fresh", "half", "bad", "loose", "fine")
    for name in names:
        ok(d.dispatch("runtimes.create", name=name))
    ok(d.dispatch("runtimes.install", name="loose", package=["requests>=2.31", "idna==3.7"]))
    storage.stale["runtimes/dev"] = {"plugins/echo/pyproject.toml": {"runtime": "a", "main": "b"}}
    set_row("default", status="expired", expires_at=ago(1))  # rebuilt, never removed
    set_row("old", status="expired", expires_at=ago(2))
    set_row("auto-1a2b", made_by="auto", last_used_at=ago(40))
    set_row("auto-fresh", made_by="auto", last_used_at=ago(1))
    set_row("half", status="broken", last_error_code="REMOVING")
    set_row("bad", status="broken", last_error_code="ENV_BUILD_FAILED")
    storage.sizes[STORE] = 3 * 1024**3
    before, start = rows(), len(storage.calls)
    res = d.dispatch("runtimes.doctor")
    assert res.status is Status.SUCCESS
    got = res.report
    found = {(f["code"], f["runtime"] or ""): f for f in got["findings"]}
    assert sorted(found) == [
        ("RUNTIME_BROKEN", "bad"),
        ("RUNTIME_EXPIRED", "default"),
        ("RUNTIME_EXPIRED", "old"),
        ("RUNTIME_HALF_REMOVED", "half"),
        ("RUNTIME_STALE", "dev"),
        ("RUNTIME_UNPINNED", "loose"),
        ("RUNTIME_UNUSED", "auto-1a2b"),
        ("STORE_LARGE", ""),  # the store's, in findings like the others (--json readers)
    ]
    assert found["STORE_LARGE", ""]["runtime"] is None
    fix = {key: f["fix"] for key, f in found.items()}
    assert "toft runtimes reset dev" in fix["RUNTIME_STALE", "dev"]
    assert "plugins/echo/pyproject.toml changed" in found["RUNTIME_STALE", "dev"]["why"]
    assert "syncs it" in fix["RUNTIME_STALE", "dev"]  # what the next call does itself
    assert "toft runtimes reset bad" in fix["RUNTIME_BROKEN", "bad"]
    assert "ENV_BUILD_FAILED" in found["RUNTIME_BROKEN", "bad"]["why"]
    assert "toft runtimes reset default" in fix["RUNTIME_EXPIRED", "default"]
    assert "toft runtimes gc" in fix["RUNTIME_EXPIRED", "old"]
    assert "toft runtimes gc" in fix["RUNTIME_UNUSED", "auto-1a2b"]
    assert "unused for 40 days" in found["RUNTIME_UNUSED", "auto-1a2b"]["why"]
    half = fix["RUNTIME_HALF_REMOVED", "half"]
    assert "toft runtimes remove half" in half and "toft runtimes gc" in half
    # the exact pin of what is installed now; one exact version is pinned already
    loose = fix["RUNTIME_UNPINNED", "loose"]
    assert 'toft runtimes install loose --package "requests==1.0"' in loose
    assert "idna" not in loose and "requests>=2.31" in found["RUNTIME_UNPINNED", "loose"]["why"]
    # the store's size, always; past the limit a finding with the commands that free it
    assert got["store_bytes"] == 3 * 1024**3 and got["store_size"] == "3.0 GiB"
    assert got["runtimes"] == len(names)
    store = found["STORE_LARGE", ""]
    assert "toft runtimes gc --dry-run" in store["fix"] and "3.0 GiB" in store["why"]
    # one warning per finding, its hint the fix; each fix runs operations that exist
    assert got["found"] == len(got["findings"]) == len(res.warnings)
    assert [(w.code, w.hint) for w in res.warnings] == [
        (f["code"], f["fix"]) for f in got["findings"]
    ]
    known = {o.name for o in operations()}
    for w in res.warnings:
        assert w.hint and commands(w.hint)
        assert all(f"runtimes.{op}" in known for op in commands(w.hint)), w.hint
    # it changed nothing: storage was only read, and the catalog is as it was
    assert rows() == before
    assert {op for op, _, _ in storage.calls[start:]} <= {"storage.show", "storage.env_status"}


def test_doctor_names_a_runtime_whose_change_was_killed_and_not_one_that_is_changed(d, storage):
    """Its row says `building` in both: the change lock went with the process."""
    ok(d.dispatch("runtimes.create", name="dev"))
    set_row("dev", status="building")
    before = rows()
    with locks.for_change(locks.folder(acme(), "dev"), wait_s=1):
        assert ok(d.dispatch("runtimes.doctor"))["findings"] == []
    (killed,) = ok(d.dispatch("runtimes.doctor"))["findings"]
    assert (killed["code"], killed["runtime"]) == ("RUNTIME_BROKEN", "dev")
    assert "stopped part-way" in killed["why"] and commands(killed["fix"]) == ["reset"]
    assert rows() == before
    ok(d.dispatch("runtimes.reset", name="dev"))
    assert ok(d.dispatch("runtimes.doctor"))["findings"] == []


def test_doctor_on_a_clean_tenant_reports_nothing(d, storage):
    got = ok(res := d.dispatch("runtimes.doctor"))
    assert res.warnings == () and got["findings"] == [] and got["runtimes"] == 0
    assert got["store_bytes"] is None  # no runtime yet, so no store
    ok(d.dispatch("runtimes.create", name="default"))
    ok(d.dispatch("runtimes.create", name="auto-1a2b"))
    set_row("auto-1a2b", made_by="auto", last_used_at=ago(1))
    ok(d.dispatch("runtimes.install", name="default", package=["idna==3.7"]))
    got = ok(res := d.dispatch("runtimes.doctor"))
    assert res.warnings == () and got["findings"] == [] and got["runtimes"] == 2
    assert got["store_bytes"] == 0 and got["store_size"] == "0 B"


def test_doctor_says_what_it_could_not_check(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    storage.fail["storage.env_status"] = HandlerError(
        ErrorCategory.EXTERNAL, "LOCK_UNREADABLE", "runtimes/dev's uv.lock is unreadable", "fix it"
    )
    storage.fail["storage.show"] = HandlerError(
        ErrorCategory.EXTERNAL, "DISK_GONE", "the disk is gone", "plug it in"
    )
    res = d.dispatch("runtimes.doctor")
    got = ok(res)  # a runtime it could not look at is a finding, not a failed doctor
    assert got["store_bytes"] is None and got["found"] == 2
    lock, disk = got["findings"]
    assert (lock["code"], lock["runtime"]) == ("LOCK_UNREADABLE", "dev")
    assert lock["why"].startswith("could not be looked at: ") and lock["fix"].startswith("fix it")
    assert (disk["code"], disk["runtime"]) == ("DISK_GONE", None)
    assert "package store's size is unknown" in disk["why"]
    assert [w.code for w in res.warnings] == ["LOCK_UNREADABLE", "DISK_GONE"]
    assert res.warnings[0].message.startswith("runtime dev: could not be looked at: ")


def test_doctor_pin_fix_pastes_into_a_shell_with_a_marker_in_single_quotes(d):
    spec = "requests>=2.31; python_version >= '3.12'"
    ok(d.dispatch("runtimes.create", name="marked"))
    ok(d.dispatch("runtimes.install", name="marked", package=[spec]))
    (unpinned,) = ok(d.dispatch("runtimes.doctor"))["findings"]
    command = unpinned["fix"].split(": ", 1)[1]
    pin = "requests==1.0; python_version >= '3.12'"  # the marker kept, as storage's pin_at
    assert shlex.split(command) == ["toft", "runtimes", "install", "marked", "--package", pin]
    assert command.endswith(f'--package "{pin}"')  # double quotes: cmd.exe takes them too


def test_doctor_passes_on_what_storage_could_not_read(d, storage):
    for name in ("pins", "lock"):
        ok(d.dispatch("runtimes.create", name=name))
        ok(d.dispatch("runtimes.install", name=name, package=["requests>=2.31"]))
        storage.status_warnings[f"runtimes/{name}"] = [
            Issue(
                "LOCK_UNREADABLE",
                f"runtimes/{name}'s {name} file could not be read",
                f"Rebuild it: toft runtimes reset {name}",
            )
        ]
    storage.pins_unread.add("runtimes/pins")  # every package would look loose
    storage.lock_unread.add("runtimes/lock")  # the installed versions are unknown
    res = d.dispatch("runtimes.doctor")
    got = ok(res)
    found = {(f["code"], f["runtime"]): f for f in got["findings"]}
    # storage's own warning, with the runtime's name and storage's own fix
    for name in ("pins", "lock"):
        warned = found["LOCK_UNREADABLE", name]
        assert warned["fix"] == f"Rebuild it: toft runtimes reset {name}"
    # unread pins: no unpinned finding, whose fix would not fix the real problem
    assert ("RUNTIME_UNPINNED", "pins") not in found
    # unread lock: unpinned still, but no version to pin it at
    loose = found["RUNTIME_UNPINNED", "lock"]["fix"]
    assert "NAME==VERSION" in loose and "uv.lock" in loose
    assert sorted(found) == [
        ("LOCK_UNREADABLE", "lock"),
        ("LOCK_UNREADABLE", "pins"),
        ("RUNTIME_UNPINNED", "lock"),
    ]
    assert any(w.message.startswith("runtime pins: runtimes/pins's") for w in res.warnings)


def test_doctor_is_s0_takes_no_lock_and_runs_with_every_other_doctor(d, storage):
    """`toft doctor` runs it: a main, S0 doctor whose params all have defaults."""
    info = {o.name: o for o in operations()}["runtimes.doctor"]
    assert info.safety_tier == "S0" and info.runs_in == "main" and not info.hidden
    assert all(not f.required for f in describe(info.params_cls))


def test_the_doctor_and_the_plugin_tests_never_call_themselves_a_check():
    """The glossary keeps "check" for data rules (`dataset.check`): the doctor's help, its
    params' help and its methods say what they do another way."""
    from toft.runtimes import MODULE, doctor, maintenance

    infos = {h.name: h for h in MODULE.handlers}
    for name in ("runtimes.doctor", "runtimes.test"):
        h = infos[name]
        said = [h.__doc__ or "", *(f.help or "" for f in describe(h.params_cls))]
        assert not [t for t in said if re.search(r"\bcheck(s|ed|ing)?\b", t, re.I)], said
    assert not hasattr(maintenance.RuntimeUse, "check")
    assert not hasattr(doctor.Doctor, "checked")


def test_doctor_names_a_plugin_that_is_gone_and_the_reset_that_leaves_it_out(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db", "dataset"]))
    storage.stale["runtimes/dev"] = {
        "plugins/dataset/pyproject.toml": {"runtime": "1", "main": None},
        "plugins/db/pyproject.toml": {"runtime": "1", "main": "2"},
    }
    (told,) = [w for w in d.dispatch("runtimes.doctor").warnings if w.code == "RUNTIME_STALE"]
    assert "plugins/db/pyproject.toml changed" in told.message
    assert "dataset/pyproject.toml" not in told.message  # it is gone, not changed
    assert "plugins/dataset is gone from the checkout" in told.message
    assert "toft runtimes reset dev" in told.hint


def test_doctor_without_a_name_finds_a_package_that_is_gone_and_says_it_loaded_none(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    whole = ok(d.dispatch("runtimes.doctor"))
    assert whole["findings"] == []
    (note,) = whole["notes"]
    assert note["code"] == "RUNTIMES_NOT_STARTED" and "toft runtimes doctor NAME" in note["hint"]
    storage.damaged["runtimes/dev"] = ["duckdb", "pyarrow"]
    result = d.dispatch("runtimes.doctor")
    (found,) = ok(result)["findings"]
    assert found["code"] == "RUNTIME_DAMAGED" and "duckdb, pyarrow" in found["why"]
    assert "toft runtimes reset dev" in result.warnings[0].hint


def test_doctor_without_a_runtime_says_nothing_of_loading(d):
    assert "notes" not in ok(d.dispatch("runtimes.doctor"))
