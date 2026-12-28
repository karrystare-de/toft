"""`artifacts.doctor`: broken links, and scopes out of step with their artifacts, each with
its fix; `--repair` fixes them, never in an archived tenant (ticket 13, criterion 8)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from toft.artifacts import MODULE as ARTIFACTS
from toft.artifacts.doctor import Doctor
from toft.cli import main
from toft.core.tenant import TenantContext
from toft.dispatch import is_doctor
from toft.dispatch.doctor import refuse_unrunnable_doctor
from toft.session import Session
from toft.storage.catalog import StorageCatalog

from .conftest import as_, err, ok, reg


def doctor(s, **kw):
    result = s.dispatch("artifacts.doctor", **kw)
    assert result.ok, result.errors
    return result


def codes(result) -> list[str]:
    return [w.code for w in result.warnings]


def storage(home: Path, tenant: str = "acme") -> StorageCatalog:
    return StorageCatalog.for_tenant(TenantContext.at(home, tenant))


def test_a_clean_tenant_has_nothing_to_report(s):
    ok(s.dispatch("storage.create", scope="work"))
    reg(s, "a")
    result = doctor(s)
    assert result.warnings == () and result.report["findings"] == []


def test_broken_links_are_listed_with_their_fix_and_repair_drops_them(s):
    a, b = reg(s, "a"), reg(s, "b")
    link = ok(s.dispatch("artifacts.link", source=a, type="depends_on", target=b))["link_id"]
    ok(as_(s, "maker", "artifacts.remove", id=b))
    result = doctor(s)
    assert codes(result) == ["ARTIFACT_LINKS_BROKEN"]
    assert "--repair" in result.warnings[0].hint
    (finding,) = result.report["findings"]
    assert finding["code"] == "ARTIFACT_LINKS_BROKEN" and finding["id"] == link
    assert "a" in finding["what"] and "depends_on" in finding["what"]
    assert finding["fix"] == f"toft artifacts unlink {link}"
    fixed = doctor(s, repair=True)
    assert [(o["code"], o["outcome"]) for o in fixed.report["repaired"]] == [
        ("ARTIFACT_LINKS_BROKEN", "fixed")
    ]
    assert ok(s.dispatch("artifacts.related", id=a))["links"] == []
    assert doctor(s).warnings == ()


def test_a_damaged_index_is_made_again_before_what_writes_through_it(s, home):
    ok(s.dispatch("storage.create", scope="work"))
    _sql(_art(home), "DELETE FROM artifacts WHERE name = 'work'")
    _sql(_art(home), "DELETE FROM artifacts_words_data")
    assert codes(doctor(s)) == ["SEARCH_INDEX_STALE", "ARTIFACT_MISSING"]
    assert [(o["code"], o["outcome"]) for o in doctor(s, repair=True).report["repaired"]] == [
        ("SEARCH_INDEX_STALE", "fixed"),
        ("ARTIFACT_MISSING", "fixed"),
    ]
    assert doctor(s).warnings == ()


def test_scopes_out_of_step_with_their_artifacts_are_listed_and_repaired(s, home):
    for name in ("missing", "stale", "inactive", "orphaned"):
        ok(s.dispatch("storage.create", scope=name, classification="internal"))
    ids = {r["name"]: r["id"] for r in ok(s.dispatch("storage.list"))["scopes"]}
    with storage(home) as cat:
        back = cat.scope("inactive")
    ok(s.dispatch("storage.trash", scope="inactive"))  # its artifact archived: its scope went
    with storage(home) as cat:
        cat.changed("stale", {"classification": "restricted"})  # its artifact says internal
        cat.removed("orphaned")  # gone, while its artifact stays active
        cat.add(back)  # back from the trash, while its artifact stayed archived
    _sql(_art(home), "DELETE FROM artifacts WHERE id = ?", ids["missing"])
    result = doctor(s)
    assert sorted(codes(result)) == sorted(
        ["ARTIFACT_MISSING", "ARTIFACT_STALE", "ARTIFACT_INACTIVE", "ARTIFACT_ORPHANED"]
    )
    found = {f["code"]: f for f in result.report["findings"]}
    assert found["ARTIFACT_MISSING"]["name"] == "missing"
    assert found["ARTIFACT_INACTIVE"]["fix"] == "toft artifacts doctor --repair"
    assert found["ARTIFACT_ORPHANED"]["fix"] == (
        f"toft artifacts set_status {ids['orphaned']} archived"
    )
    assert all(f["fix"] for f in result.report["findings"])
    fixed = doctor(s, repair=True).report["repaired"]
    assert sorted((o["code"], o["outcome"]) for o in fixed) == [
        ("ARTIFACT_INACTIVE", "fixed"), ("ARTIFACT_MISSING", "fixed"),
        ("ARTIFACT_ORPHANED", "fixed"), ("ARTIFACT_STALE", "fixed"),
    ]  # fmt: skip
    assert doctor(s).warnings == ()
    got = ok(s.dispatch("artifacts.get", id=ids["missing"]))
    assert (got["type"], got["name"], got["module"]) == ("scope", "missing", "storage")
    assert ok(s.dispatch("artifacts.get", id=ids["stale"]))["classification"] == "restricted"
    assert ok(s.dispatch("artifacts.get", id=ids["orphaned"]))["status"] == "archived"
    assert ok(s.dispatch("artifacts.get", id=ids["inactive"]))["status"] == "active"


def test_the_plain_run_changes_nothing(s, home):
    a, b = reg(s, "a"), reg(s, "b")
    ok(s.dispatch("artifacts.link", source=a, type="depends_on", target=b))
    ok(as_(s, "maker", "artifacts.remove", id=b))
    before = (home / "tenants/acme/catalogs/artifacts.sqlite").read_bytes()
    doctor(s)
    doctor(s)
    assert len(doctor(s).report["findings"]) == 1  # still there: only --repair fixes
    assert (home / "tenants/acme/catalogs/artifacts.sqlite").read_bytes() == before


def test_repair_is_refused_in_an_archived_tenant(home):
    with Session("acme") as s:
        a, b = reg(s, "a"), reg(s, "b")
        ok(s.dispatch("artifacts.link", source=a, type="depends_on", target=b))
        ok(as_(s, "maker", "artifacts.remove", id=b))
    assert main(["tenant", "archive", "acme"]) == 0
    with Session("acme") as s:
        assert codes(doctor(s)) == ["ARTIFACT_LINKS_BROKEN"]  # the plain run still runs
        e = err(s.dispatch("artifacts.doctor", repair=True), "TENANT_ARCHIVED")
        assert "toft tenant unarchive acme" in e.hint


def test_repair_is_refused_on_personal_read_from_a_tenant(home):
    with Session("acme") as s:
        err(s.personal.dispatch("artifacts.doctor", repair=True), "PERSONAL_READ_ONLY")
        assert s.personal.dispatch("artifacts.doctor").ok


def test_doctor_skips_scopes_toft_makes_itself(s, home):
    with storage(home) as cat:
        for kind, name in (("runtime", "runtimes/dev"), ("store", "runtimes/store"),
                           ("temp", "temp/scopes/t1")):  # fmt: skip
            cat.execute(
                "INSERT INTO scopes (id, name, kind, owner, created_at, updated_at) "
                "VALUES (?, ?, ?, 'runtimes', 'now', 'now')",
                (kind.upper(), name, kind),
            )
    assert doctor(s).warnings == ()


def _sql(path: Path, sql: str, *args: object) -> None:
    with closing(sqlite3.connect(path)) as con, con:
        con.execute(sql, args)


# -- from ticket 13's review -------------------------------------------------------------------


def _art(home: Path) -> Path:
    return home / "tenants/acme/catalogs/artifacts.sqlite"


def test_repair_keeps_a_link_to_a_scope_whose_artifact_went_missing(s, home):
    """A live scope's id is alive: the link to it is no broken link, and repair registers the
    scope's artifact again under the same id, so the link holds again."""
    ok(s.dispatch("storage.create", scope="g1"))
    ok(s.dispatch("storage.create", scope="g2"))
    ids = {r["name"]: r["id"] for r in ok(s.dispatch("storage.list"))["scopes"]}
    link = ok(s.dispatch("artifacts.link", source="g1", type="explains", target="g2"))["link_id"]
    _sql(_art(home), "DELETE FROM artifacts WHERE id = ?", ids["g2"])
    assert codes(doctor(s)) == ["ARTIFACT_MISSING"]
    doctor(s, repair=True)
    assert ok(s.dispatch("artifacts.get", id=ids["g2"]))["name"] == "g2"
    (row,) = ok(s.dispatch("artifacts.related", id="g1"))["links"]
    assert (row["link_id"], row["id"], row["status"]) == (link, ids["g2"], "active")
    assert doctor(s).warnings == ()


def test_repair_fixes_each_finding_on_its_own_and_says_how_each_went(s, home):
    """Two scope artifacts whose names were swapped can't be renamed one into the other's
    name: those two fail, each with a hint that says what to rename, and the rest is fixed."""
    for name in ("x", "y", "z"):
        ok(s.dispatch("storage.create", scope=name))
    ids = {r["name"]: r["id"] for r in ok(s.dispatch("storage.list"))["scopes"]}
    a, b = reg(s, "a"), reg(s, "b")
    ok(s.dispatch("artifacts.link", source=a, type="depends_on", target=b))
    ok(as_(s, "maker", "artifacts.remove", id=b))
    swap = "UPDATE artifacts SET name = ?, name_key = ? WHERE id = ?"
    _sql_all(_art(home), [(swap, "t", "t", ids["x"]), (swap, "x", "x", ids["y"]),
                          (swap, "y", "y", ids["x"])])  # fmt: skip
    result = s.dispatch("artifacts.doctor", repair=True)
    outcomes = {(o["code"], o["name"]): o for o in result.report["repaired"]}
    assert outcomes[("ARTIFACT_LINKS_BROKEN", "a")]["outcome"] == "fixed"
    for name in ("x", "y"):
        failed = outcomes[("ARTIFACT_STALE", name)]
        assert failed["outcome"] == "failed" and failed["error"] == "ARTIFACT_EXISTS"
        assert "toft storage rename" in failed["hint"]
    assert [e.code for e in result.errors] == ["ARTIFACT_EXISTS", "ARTIFACT_EXISTS"]
    assert ok(s.dispatch("artifacts.related", id=a))["links"] == []  # fixed all the same


def test_doctor_never_reactivates_what_was_archived_on_purpose(s, home):
    ok(s.dispatch("storage.create", scope="pj", kind="project"))
    ok(s.dispatch("storage.create", scope="kept"))
    ok(s.dispatch("artifacts.set_stage", id="pj", stage="archived"))
    newer = reg(s, "newer")
    ok(s.dispatch("artifacts.set_status", id="kept", status="superseded", superseded_by=newer))
    assert doctor(s).warnings == ()
    doctor(s, repair=True)
    assert ok(s.dispatch("artifacts.get", id="pj"))["status"] == "archived"
    assert ok(s.dispatch("artifacts.get", id="kept"))["status"] == "superseded"


def test_a_scope_back_from_the_trash_has_its_artifact_made_active_again(s, home):
    ok(s.dispatch("storage.create", scope="work", kind="project"))
    ok(s.dispatch("artifacts.set_stage", id="work", stage="building"))
    with storage(home) as cat:
        row = cat.scope("work")
    ok(s.dispatch("storage.trash", scope="work"))
    got = ok(s.dispatch("artifacts.get", id=row.id))
    assert (got["status"], got["stage"]) == ("archived", "archived")
    with storage(home) as cat:  # restored, as a restore will: the same row, the same id
        cat.add(row)
    (home / "tenants/acme/files/work").mkdir()
    assert codes(doctor(s)) == ["ARTIFACT_INACTIVE"]
    doctor(s, repair=True)
    got = ok(s.dispatch("artifacts.get", id=row.id))
    assert (got["status"], got["stage"]) == ("active", "building")


def test_a_superseded_by_that_names_nothing_is_listed_and_cleared(s):
    old, new = reg(s, "old"), reg(s, "new")
    ok(s.dispatch("artifacts.set_status", id=old, status="superseded", superseded_by=new))
    ok(as_(s, "maker", "artifacts.remove", id=new))
    result = doctor(s)
    assert codes(result) == ["ARTIFACT_SUPERSEDER_GONE"]
    assert new in result.warnings[0].message
    (done,) = doctor(s, repair=True).report["repaired"]
    assert (done["code"], done["outcome"]) == ("ARTIFACT_SUPERSEDER_GONE", "fixed")
    assert "cleared" in done["what_was_done"]
    got = ok(s.dispatch("artifacts.get", id=old))
    assert (got["status"], got["superseded_by"]) == ("active", None)


def test_the_names_in_its_findings_are_said_and_not_kept_in_run_history(s, home):
    """Nobody typed them, and a document's name is its title."""
    old, linked, new = reg(s, "zqsecret old"), reg(s, "zqsecret linked"), reg(s, "new")
    ok(s.dispatch("artifacts.set_status", id=old, status="superseded", superseded_by=new))
    ok(s.dispatch("artifacts.link", source=linked, type="depends_on", target=new))
    ok(as_(s, "maker", "artifacts.remove", id=new))
    result = doctor(s)
    assert codes(result) == ["ARTIFACT_SUPERSEDER_GONE", "ARTIFACT_LINKS_BROKEN"]
    assert "zqsecret old is superseded by" in result.warnings[0].message
    assert result.warnings[1].message.startswith("zqsecret linked depends_on ")
    picked = "SELECT result_json FROM runs WHERE operation = 'artifacts.doctor'"
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con:
        ((kept,),) = con.execute(picked)
    assert "zqsecret" not in kept and new in kept


def _sql_all(path: Path, statements: list[tuple]) -> None:
    with closing(sqlite3.connect(path)) as con, con:
        for sql, *args in statements:
            con.execute(sql, args)


def test_a_scope_archived_on_purpose_stays_archived_when_it_comes_back(s, home):
    """Archived by a person first, then its scope trashed and restored: still theirs."""
    ok(s.dispatch("storage.create", scope="kept"))
    ok(s.dispatch("artifacts.set_status", id="kept", status="archived"))
    with storage(home) as cat:
        row = cat.scope("kept")
    ok(s.dispatch("storage.trash", scope="kept"))
    with storage(home) as cat:
        cat.add(row)
    (home / "tenants/acme/files/kept").mkdir()
    assert doctor(s).warnings == ()


def test_toft_doctor_runs_it_and_lists_its_findings(s, capsys):
    """Ticket 11's `toft doctor` finds `artifacts.doctor` by its name: S0, in main, shown,
    not child-only, every param with a default."""
    assert is_doctor(Doctor)
    refuse_unrunnable_doctor(ARTIFACTS)  # DOCTOR_INVALID when it breaks a rule
    assert (Doctor.safety_tier, Doctor.runs_in, Doctor.hidden, Doctor.child_only) == (
        "S0", "main", False, False,
    )  # fmt: skip
    a, b = reg(s, "a"), reg(s, "b")
    link = ok(s.dispatch("artifacts.link", source=a, type="depends_on", target=b))["link_id"]
    ok(as_(s, "maker", "artifacts.remove", id=b))
    capsys.readouterr()
    assert main(["--tenant", "acme", "--json", "doctor"]) == 5  # 5: a doctor found something
    doctors = {d["operation"]: d for d in json.loads(capsys.readouterr().out)["doctors"]}
    (warning,) = doctors["artifacts.doctor"]["warnings"]
    assert warning["code"] == "ARTIFACT_LINKS_BROKEN"
    assert f"toft --tenant acme artifacts unlink {link}" in warning["hint"]
    assert main(["--tenant", "acme", "doctor"]) == 5
    assert "artifacts.doctor: found" in capsys.readouterr().out.splitlines()
