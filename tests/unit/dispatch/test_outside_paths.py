"""An outside path is checked by the Dispatcher before the handler runs: one in another
tenant's folder is OTHER_TENANT_PATH, refused like bad params, so nothing runs or is
recorded. The handler gets exactly what its field declares: a file, or a folder and what is
inside it, written only where the field says so."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft.core.tenant import TenantCatalog, TenantContext, toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, Outcome, Request

RAN: list[str] = []


@dataclass(frozen=True, kw_only=True)
class TakeParams(Params):
    source: OutsidePath = field(metadata={"help": "A file outside toft."})
    more: tuple[OutsidePath, ...] = ()


@dataclass(frozen=True, kw_only=True)
class ReachParams(Params):
    source: OutsidePath = field(metadata={"help": "A file outside toft, to read."})
    drop: OutsidePath = field(
        metadata={"help": "A folder to write into.", "outside": Outside(folder=True, write=True)}
    )


class Reach(Handler):
    """Try to reach past what each field gives: the review's probe_outside.py."""

    name = "a.reach"
    module = "a"
    params_cls = ReachParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        tries = {
            "source's folder": lambda: p.source.parent,
            "beside the source": lambda: p.source.parent.parent / "victim.txt",
            "delete the source": p.source.unlink,
            "write the source": lambda: p.source.write_text("changed"),
            "above the drop": lambda: p.drop.parent,
            "into the drop": lambda: (p.drop / "made.txt").write_text("made"),
        }
        codes = {}
        for what, attempt in tries.items():
            try:
                attempt()
                codes[what] = "DONE"
            except HandlerError as e:
                codes[what] = e.code
        return Outcome(report=codes)


class Take(Handler):
    """Read a file from outside toft."""

    name = "a.take"
    module = "a"
    params_cls = TakeParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        RAN.append(request.run_id)
        p = request.params
        texts = [x.read_text() for x in (p.source, *p.more)]
        return Outcome(report={"texts": texts})


@pytest.fixture
def home() -> Path:
    home = toft_home()
    with TenantCatalog.at(home) as catalog:
        for name in ("acme", "beta"):
            for folder in TenantContext.at(home, name).folders.values():
                folder.mkdir(parents=True)
            catalog.add(name, None)
    (home / "tenants/beta/files/theirs.txt").write_text("beta's", encoding="utf-8")
    return home


@pytest.fixture
def d(home, tenant, store):
    RAN.clear()
    with Dispatcher(tenant, {}, store) as d:
        d.register(ModuleSpec("a", ModuleConfig, (Take, Reach)))
        yield d


def test_the_handler_gets_an_outside_path_checked_for_its_tenant(d, tmp_path):
    (tmp_path / "in.txt").write_text("outside", encoding="utf-8")
    result = d.dispatch("a.take", source=str(tmp_path / "in.txt"), more=[tmp_path / "in.txt"])
    assert result.ok, result.errors
    assert result.report == {"texts": ["outside", "outside"]}


@pytest.mark.parametrize("where", ["source", "more"])
def test_an_outside_path_in_another_tenants_folder_is_refused_before_it_runs(
    d, home, store, tmp_path, where
):
    theirs = str(home / "tenants/beta/files/theirs.txt")
    (tmp_path / "in.txt").write_text("outside", encoding="utf-8")
    given = {"source": str(tmp_path / "in.txt"), where: theirs if where == "source" else [theirs]}
    (e,) = d.dispatch("a.take", **given).errors
    assert e.code == "OTHER_TENANT_PATH" and f"`{where}`" in e.message
    assert theirs not in e.message + e.hint
    assert RAN == [] and store.events == []  # nothing ran, nothing recorded


def test_an_outside_path_in_toft_home_is_refused_before_it_runs(d, home, store):
    (e,) = d.dispatch("a.take", source=str(home / "tenants/acme/catalogs")).errors
    assert e.code == "INSIDE_TOFT_HOME" and RAN == [] and store.events == []


def test_each_field_reaches_exactly_what_it_declares(d, tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in/data.csv").write_text("a,b", encoding="utf-8")
    (tmp_path / "out").mkdir()
    result = d.dispatch("a.reach", source=str(tmp_path / "in/data.csv"), drop=tmp_path / "out")
    assert result.ok, result.errors
    assert result.report == {
        "source's folder": "PATH_OUTSIDE_GIVEN",
        "beside the source": "PATH_OUTSIDE_GIVEN",
        "delete the source": "PATH_READ_ONLY",
        "write the source": "PATH_READ_ONLY",
        "above the drop": "PATH_OUTSIDE_GIVEN",
        "into the drop": "DONE",
    }
    assert (tmp_path / "in/data.csv").read_text(encoding="utf-8") == "a,b"
    assert [p.name for p in (tmp_path / "in").iterdir()] == ["data.csv"]
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["made.txt"]
    assert not (tmp_path / "victim.txt").exists()
