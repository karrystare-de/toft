"""toft.core.paths.locate: where a path lies under TOFT_HOME, decided by file identity."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from toft.core.paths import case_insensitive, locate
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.tenants import MODULE as TENANTS


@pytest.fixture
def home() -> Path:
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(TENANTS)
        for name in ("acme", "bee"):
            d.dispatch("tenant.create", name=name)
    h = toft_home()
    (h / "tenants/acme/files/raw").mkdir()
    return h


def test_areas(home, tmp_path):
    t = home / "tenants"
    assert locate(home, "acme", tmp_path / "elsewhere.csv").area == "outside"
    assert locate(home, "acme", tmp_path).area == "above"
    assert locate(home, "acme", home).area == "home"
    assert locate(home, "acme", home / "tenants.sqlite").area == "home"
    assert locate(home, "acme", t).area == "tenants"
    p = locate(home, "acme", t / "bee/files/x.csv")
    assert (p.area, p.tenant, p.rest) == ("tenant", "bee", "files/x.csv")
    p = locate(home, "acme", t / "personal/files/x.csv")
    assert (p.area, p.tenant, p.rest) == ("tenant", "personal", "files/x.csv")
    assert locate(home, "acme", t / "acme").area == "own"
    assert locate(home, "acme", t / "acme/catalogs/storage.sqlite").area == "catalogs"
    assert locate(home, "acme", t / "acme/temp/trash/x").area == "temp"
    p = locate(home, "acme", t / "acme/files/raw/new.csv")
    assert (p.area, p.rest) == ("files", "raw/new.csv")


def test_before_home_exists_everything_is_outside(tmp_path):
    assert locate(tmp_path / "none", "acme", tmp_path / "none/tenants/bee").area == "outside"


def test_links_are_followed(home, tmp_path, link):
    link(tmp_path / "link", home / "tenants/bee/files")
    assert locate(home, "acme", tmp_path / "link" / "x.csv").area == "tenant"


def test_case_variants_above_and_below_home(home):
    if not case_insensitive(home.parent):  # a case-sensitive volume has no such variants
        assert not (home.parent.parent / home.parent.name.swapcase()).exists()
        return
    parent = home.parent
    swapped = parent.parent / parent.name.swapcase() / home.name
    assert locate(home, "acme", swapped / "tenants").area == "tenants"
    assert locate(home, "acme", swapped / "TENANTS/BEE/files").area == "tenant"
    assert locate(home, "acme", swapped / "Tenants/Acme/CATALOGS").area == "catalogs"
    p = locate(home, "acme", swapped / "tenants/acme/FILES/RAW/New.csv")
    assert (p.area, p.rest) == ("files", "raw/New.csv")  # on-disk names; missing tail as given
    assert locate(home, "acme", parent.parent / parent.name.swapcase()).area == "above"


def test_listdir_is_cached_and_skipped_when_names_match(home, monkeypatch):
    raw = home / "tenants/acme/files/raw"
    for i in range(30):
        (raw / f"f{i}.csv").write_bytes(b"x")
    calls = []
    real = os.listdir
    monkeypatch.setattr(os, "listdir", lambda p=".": calls.append(p) or real(p))
    cache: dict = {}
    for i in range(30):
        assert locate(home, "acme", raw / f"f{i}.csv", cache).area == "files"
    assert len(calls) <= 6  # one per parent folder at most, not one per file
    calls.clear()
    if case_insensitive(home / "tenants"):
        for i in range(30):
            p = locate(home, "acme", home / f"TENANTS/acme/files/RAW/f{i}.csv", cache)
            assert p.rest == f"raw/f{i}.csv"
        assert len(calls) <= 6


def test_the_case_probe_says_when_it_works():
    assert "letters" in case_insensitive.__doc__
