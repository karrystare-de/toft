"""The runtimes catalog keeps one row per runtime (ticket 26, criterion 2)."""

from __future__ import annotations

import dataclasses
import sqlite3

import pytest

from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext
from toft.runtimes.catalog import MIGRATIONS, RuntimeCatalog, RuntimeRow

ROW = RuntimeRow(
    name="pipeline-orders",
    scope="runtimes/pipeline-orders",
    status="building",
    made_by="pipeline",
    made_for="orders",
    features=("db[oracle]", "dataset"),
    packages=("requests>=2",),
    toft_version="0.1.0",
    built_at="2026-12-18T10:00:00+00:00",
    expires_at="2027-01-17T10:00:00+00:00",
    created_at="2026-12-18T09:59:00+00:00",
    last_used_at="2026-12-18T11:00:00+00:00",
    last_error_code="UV_FAILED",
)


@pytest.fixture
def tenant(create) -> TenantContext:
    return TenantContext.at(create("acme"), "acme")


def test_a_row_keeps_every_column(tenant):
    with RuntimeCatalog.for_tenant(tenant) as cat:
        cat.add(ROW)
        assert cat.get("pipeline-orders") == ROW
        assert cat.get("nope") is None
    assert tenant.catalog_path("runtimes").name == "runtimes.sqlite"
    with sqlite3.connect(tenant.catalog_path("runtimes")) as con:
        (features,) = con.execute("SELECT features FROM runtimes").fetchone()
    assert features == '["db[oracle]", "dataset"]'  # JSON in the file


def test_a_row_is_one_per_runtime_and_changes_in_place(tenant):
    with RuntimeCatalog.for_tenant(tenant) as cat:
        cat.add(ROW)
        dev = RuntimeRow(name="dev", scope="runtimes/dev", status="ready", made_by="manual",
                         toft_version="0.1.0", created_at="2026-12-18T09:00:00+00:00")  # fmt: skip
        cat.add(dev)
        with pytest.raises(HandlerError) as caught:
            cat.add(ROW)
        assert caught.value.code == "CATALOG_DUPLICATE"
        cat.update("dev", status="broken", features=["echo"], last_error_code="UV_FAILED")
        dev = cat.get("dev")
        assert (dev.status, dev.features, dev.last_error_code) == ("broken", ("echo",), "UV_FAILED")
        assert [r.name for r in cat.all()] == ["dev", "pipeline-orders"]
        assert dev.to_dict()["features"] == ["echo"]  # plain lists in a report


@pytest.mark.parametrize(("column", "value"), [("status", "gone"), ("made_by", "hand")])
def test_status_and_how_it_was_made_take_only_their_words(tenant, column, value):
    with RuntimeCatalog.for_tenant(tenant) as cat, pytest.raises(HandlerError):
        cat.add(RuntimeRow(**{**ROW.to_dict(), "features": (), "packages": (), column: value}))


class Before(RuntimeCatalog):
    """The catalog of a toft that let a pipeline have two."""

    MIGRATIONS = MIGRATIONS[:1]


def named(name: str, **more) -> RuntimeRow:
    return dataclasses.replace(ROW, name=name, scope=f"runtimes/{name}", **more)


def test_a_pipeline_has_one_runtime_of_its_own(tenant):
    with RuntimeCatalog.for_tenant(tenant) as cat:
        cat.add(ROW)
        cat.add(named("pipeline-other", made_for="other"))
        cat.add(named("dev", made_by="manual", made_for=None))
        cat.add(named("auto-1", made_by="auto", made_for=None))
        for change in (
            lambda: cat.add(named("pipeline-orders-2")),
            lambda: cat.update("pipeline-other", made_for=ROW.made_for),
        ):
            with pytest.raises(HandlerError) as caught:
                change()
            assert caught.value.code == "CATALOG_DUPLICATE"


def test_of_two_that_a_pipeline_has_the_one_that_ran_last_stays_its_own(tenant):
    """Two runs of a pipeline that was renamed meanwhile made one each."""
    with Before.for_tenant(tenant) as cat:
        cat.add(named("pipeline-sales", last_used_at="2026-12-19T11:00:00+00:00"))
        cat.add(ROW)
        cat.add(named("pipeline-sales-2", last_used_at=None))
        cat.add(named("pipeline-other", made_for="other", last_used_at=None))
        cat.add(named("pipeline-other-2", made_for="other", last_used_at=None))
        cat.add(named("dev", made_by="manual", made_for=None))
    with RuntimeCatalog.for_tenant(tenant) as cat:
        assert {r.name: (r.made_by, r.made_for) for r in cat.all()} == {
            "pipeline-sales": ("pipeline", "orders"),
            "pipeline-orders": ("auto", None),
            "pipeline-sales-2": ("auto", None),
            "pipeline-other": ("auto", None),
            "pipeline-other-2": ("pipeline", "other"),
            "dev": ("manual", None),
        }


def test_an_unknown_column_is_a_bug(tenant):
    with RuntimeCatalog.for_tenant(tenant) as cat:
        cat.add(ROW)
        with pytest.raises(ValueError, match="no runtimes column"):
            cat.update("pipeline-orders", colour="red")


@pytest.mark.parametrize(
    ("made_by", "made_for"), [("pipeline", None), ("manual", "orders"), ("auto", "orders")]
)
def test_only_a_pipeline_s_runtime_names_what_it_was_made_for(tenant, made_by, made_for):
    with RuntimeCatalog.for_tenant(tenant) as cat, pytest.raises(HandlerError):
        cat.add(RuntimeRow(**{**ROW.to_dict(), "made_by": made_by, "made_for": made_for}))


def test_a_row_made_from_a_bare_tree_has_no_toft_version(tenant):
    with RuntimeCatalog.for_tenant(tenant) as cat:
        cat.add(RuntimeRow(**{**ROW.to_dict(), "toft_version": None}))
        assert cat.get(ROW.name).toft_version is None
