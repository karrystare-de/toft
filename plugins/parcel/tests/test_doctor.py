"""`parcel.doctor`: what a process that died left of a parcel, found and cleared. `test_killed` has
what a real kill leaves at each step."""

from __future__ import annotations

from toft.core.ids import new_id
from toft.core.locks import LockFolder, unlock
from toft.testing import failed, ok, tenant_command
from toft_parcel import exporting, taking
from toft_parcel.catalog import ParcelCatalog, TakenRow

from .conftest import note, warned


def half_export(s, out) -> tuple[str, str]:
    run = new_id()
    part = exporting.PART.format(run)
    (out / part).write_bytes(b"half")
    with ParcelCatalog.for_tenant(s.context) as catalog:
        catalog.begin_export(run, str(out), part)
    return run, part


def test_nothing_is_wrong_with_a_level_that_never_had_one(s):
    done = s.dispatch("parcel.doctor")
    assert warned(done) == [] and done.report["found"] == 0
    assert not s.context.catalog_path("parcel").exists()


def test_a_half_parcel_is_named_with_its_fix_and_cleared(s, out):
    _, part = half_export(s, out)
    (out / "mine.txt").write_text("x", encoding="utf-8")

    found = s.dispatch("parcel.doctor")

    assert warned(found) == ["PARCEL_HALF_WRITTEN"]
    assert "toft parcel doctor --repair" in found.warnings[0].hint
    assert str(out) not in found.warnings[0].message and (out / part).exists()
    done = ok(s.dispatch("parcel.doctor", repair=True))
    assert [one["outcome"] for one in done.report["repaired"]] == ["fixed"]
    assert [one.name for one in out.iterdir()] == ["mine.txt"]
    assert warned(s.dispatch("parcel.doctor")) == []


def test_one_that_is_being_written_is_left(s, out):
    run, part = half_export(s, out)
    held = LockFolder.of(s.context, *exporting.LOCKS).take_use(run.lower())
    assert held is not None
    try:
        assert warned(s.dispatch("parcel.doctor", repair=True)) == [] and (out / part).exists()
    finally:
        unlock(held[0])


def test_one_whose_file_is_gone_is_no_finding_and_is_forgotten(s, out):
    _, part = half_export(s, out)
    (out / part).unlink()
    assert warned(s.dispatch("parcel.doctor")) == []
    ok(s.dispatch("parcel.doctor", repair=True))
    with ParcelCatalog.for_tenant(s.context) as catalog:
        assert catalog.exports() == []


def test_one_whose_folder_is_gone_is_noted_for_a_month(s, out, clock):
    """A drive that isn't plugged in, say: what lies there is found once it is."""
    _, part = half_export(s, out)
    (out / part).unlink()
    out.rmdir()
    for repair in (False, True):
        said = s.dispatch("parcel.doctor", repair=repair)
        assert warned(said) == []
        (noted,) = said.report["notes"]
        assert noted["code"] == "HALF_FILE_NOT_SEEN" and "drive" in noted["hint"]
    clock.move(days=31)
    assert "notes" not in ok(s.dispatch("parcel.doctor", repair=True)).report
    with ParcelCatalog.for_tenant(s.context) as catalog:
        assert catalog.exports() == []


def test_a_half_take_is_named_and_taken_back(s):
    doc, run = note(s, "A"), new_id()
    with ParcelCatalog.for_tenant(s.context) as catalog:
        catalog.begin_take(
            run, new_id(), [TakenRow(type="document", id=doc, comes="new", digest="x")]
        )
    assert warned(s.dispatch("parcel.doctor")) == ["PARCEL_HALF_TAKEN"]
    done = ok(s.dispatch("parcel.doctor", repair=True))
    assert [one["outcome"] for one in done.report["repaired"]] == ["fixed"]
    # its digest is not the one that it came with, so somebody changed it: it is in the trash
    assert ok(s.dispatch("docs.list", status="trashed")).report["documents"][0]["title"] == "A"
    assert warned(s.dispatch("parcel.doctor")) == []


def test_a_take_that_goes_on_is_left(s):
    with ParcelCatalog.for_tenant(s.context) as catalog:
        catalog.begin_take(new_id(), new_id(), [])
    gate = LockFolder.of(s.context, *taking.LOCKS).take_gate()
    assert gate is not None
    try:
        assert warned(s.dispatch("parcel.doctor")) == []
        assert warned(s.dispatch("parcel.doctor", repair=True)) == []
    finally:
        unlock(gate)
    assert warned(s.dispatch("parcel.doctor")) == ["PARCEL_HALF_TAKEN"]


def test_an_archived_tenant_is_looked_at_and_not_mended(work, out):
    with work.level() as s:
        half_export(s, out)
    tenant_command("tenant.archive", name="crm")
    with work.level() as s:
        assert warned(s.dispatch("parcel.doctor")) == ["PARCEL_HALF_WRITTEN"]
        failed(s.dispatch("parcel.doctor", repair=True), "TENANT_ARCHIVED")
