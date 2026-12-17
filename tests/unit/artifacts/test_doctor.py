"""`artifacts.doctor`: broken links, and scopes out of step with their artifacts, each with
its fix; `--repair` fixes them, never in an archived tenant (ticket 13, criterion 8)."""

from __future__ import annotations

from pathlib import Path

from toft.cli import main
from toft.core.tenant import TenantContext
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
    assert fixed.report["repaired"]["removed_links"] == 1
    assert ok(s.dispatch("artifacts.related", id=a))["links"] == []
    assert doctor(s).warnings == ()


def test_scopes_out_of_step_with_their_artifacts_are_listed_and_repaired(s, home):
    for name in ("missing", "stale", "inactive", "orphaned"):
        ok(s.dispatch("storage.create", scope=name, classification="internal"))
    ids = {r["name"]: r["id"] for r in ok(s.dispatch("storage.list"))["scopes"]}
    with storage(home) as cat:
        cat.changed("stale", {"classification": "restricted"})  # its artifact says internal
        cat.removed("orphaned")  # gone, while its artifact stays active
    art = home / "tenants/acme/catalogs/artifacts.sqlite"
    _sql(art, "DELETE FROM artifacts WHERE id = ?", ids["missing"])
    ok(s.dispatch("artifacts.set_status", id=ids["inactive"], status="archived"))
    result = doctor(s)
    assert sorted(codes(result)) == sorted(
        ["ARTIFACT_MISSING", "ARTIFACT_STALE", "ARTIFACT_INACTIVE", "ARTIFACT_ORPHANED"]
    )
    found = {f["code"]: f for f in result.report["findings"]}
    assert found["ARTIFACT_MISSING"]["name"] == "missing"
    assert (
        found["ARTIFACT_INACTIVE"]["fix"] == f"toft artifacts set_status {ids['inactive']} active"
    )
    assert found["ARTIFACT_ORPHANED"]["fix"] == (
        f"toft artifacts set_status {ids['orphaned']} archived"
    )
    assert all(f["fix"] for f in result.report["findings"])
    fixed = doctor(s, repair=True).report["repaired"]
    assert fixed == {
        "removed_links": 0, "registered": 1, "updated": 1, "reactivated": 1, "archived": 1,
    }  # fmt: skip
    assert doctor(s).warnings == ()
    got = ok(s.dispatch("artifacts.get", id=ids["missing"]))
    assert (got["type"], got["name"], got["module"]) == ("scope", "missing", "storage")
    assert ok(s.dispatch("artifacts.get", id=ids["stale"]))["classification"] == "restricted"
    assert ok(s.dispatch("artifacts.get", id=ids["orphaned"]))["status"] == "archived"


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
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(path)) as con, con:
        con.execute(sql, args)
