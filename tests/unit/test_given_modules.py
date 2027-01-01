"""Who makes a CLI call, the tenant commands or a console gives the modules it has, as one gives
them to a `Session` (`specs`), and patches nothing. The word of a module that is not in the list is
as unknown there as one that toft never had. With no list given it is toft's own
(`toft.modules.MODULES`). That `toft console` hands on the list of its command is in
`console/test_command.py`.

`shop` is no module of toft's own list, and that list's `dataset` is not in the one given here."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from toft import modules
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.session import Session, TenantCommands
from toft.testing import make_tenants, run_cli

from .console.conftest import over_own_sessions
from .console.test_commands import begin, ended
from .runs.shop import SEEN, WITH_SHOP

CONSOLE = Path(__file__).parents[2] / "src" / "toft" / "console"


@pytest.fixture(autouse=True)
def acme() -> None:
    make_tenants("acme")
    SEEN.clear()


@pytest.fixture
def toft(capsys, monkeypatch) -> Callable[..., tuple[int, str, str]]:
    def run(*argv: str, specs: tuple[ModuleSpec, ...] | None = WITH_SHOP) -> tuple[int, str, str]:
        return run_cli(argv, capsys, monkeypatch, specs=specs)

    return run


def test_a_command_knows_the_modules_it_is_given(toft):
    code, out, err = toft("--tenant", "acme", "shop", "order", "pens")
    assert (code, err) == (0, "") and "pens" in out
    assert [operation for operation, _ in SEEN] == ["shop.order"]
    code, out, err = toft("--tenant", "acme", "dataset", "tables")
    assert (code, out) == (2, "") and "invalid choice: 'dataset'" in err

    assert toft("--tenant", "acme", "dataset", "tables", specs=None)[0] == 0  # toft's own list
    code, _, err = toft("--tenant", "acme", "shop", "order", "pens", specs=None)
    assert code == 2 and "invalid choice: 'shop'" in err


def test_tab_offers_the_modules_it_is_given(toft):
    def offered(*words: str, specs: tuple[ModuleSpec, ...] | None = WITH_SHOP) -> list[str]:
        code, out, err = toft("_complete", *words, specs=specs)
        assert (code, err) == (0, "")
        return out.split()

    assert "shop" in offered("") and "dataset" not in offered("")
    assert "order" in offered("shop", "") and offered("dataset", "") == []
    assert "shop" not in offered("", specs=None) and "dataset" in offered("", specs=None)


def test_the_names_that_tab_offers_come_from_a_module_it_is_given(toft):
    """They are read in a session, or by the tenant commands, of the same list."""
    with Session("acme", specs=WITH_SHOP) as s:
        kept = {"name": "pens", "operation": "shop.order", "params": {"name": "pens"}}
        s.dispatch("runs.preset_save", **kept).raise_for_error()
    code, out, _ = toft("_complete", "--tenant", "acme", "runs", "preset_run", "")
    assert code == 0 and "pens" in out.split()
    code, out, _ = toft("_complete", "tenant", "show", "")
    assert code == 0 and "acme" in out.split()


def test_the_tenant_commands_have_the_modules_they_are_given():
    with TenantCommands(specs=WITH_SHOP) as commands:
        assert _refused(commands, "shop.order", name="pens") == "TENANT_REQUIRED"  # it is there
        assert _refused(commands, "dataset.tables") == "UNKNOWN_OPERATION"
    with TenantCommands() as commands:
        assert _refused(commands, "shop.order", name="pens") == "UNKNOWN_OPERATION"
        assert _refused(commands, "dataset.tables") == "TENANT_REQUIRED"


def _refused(commands: TenantCommands, operation: str, **params: object) -> str:
    (error,) = commands.dispatch(operation, **params).errors
    return error.code


def test_an_archive_asks_the_modules_given_what_goes_on():
    """What still runs in the tenant is read by the same list (`runs.counts`)."""
    runs = ModuleSpec("runs", ModuleConfig, (ThreeRun,))
    specs = (*(spec for spec in modules.MANAGING if spec.name != "runs"), runs)
    with TenantCommands(specs=specs) as commands:
        report = commands.dispatch("tenant.archive", name="acme").raise_for_error().report
    assert (report["running"], report["waiting"]) == (3, 0)


@dataclass(frozen=True, kw_only=True)
class StatusParams(Params):
    status: str = field(metadata={"help": "How they stand."})


class ThreeRun(Handler):
    """Say that three runs go on."""

    name, module, safety_tier = "runs.counts", "runs", "S0"
    params_cls = StatusParams
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"counts": [{"filter": "total", "value": None, "runs": 3}]})


def test_a_console_has_the_modules_it_is_given():
    with over_own_sessions(specs=WITH_SHOP) as browser:
        tools = browser.get("/api/levels/acme/tools").json()["operations"]
        assert {"shop.order"} == {"shop.order", "dataset.tables"} & {one["name"] for one in tools}
        form = browser.get("/api/levels/acme/commands/shop.order")
        assert form.status == 200 and form.json()["about"] == ""
        unknown = browser.get("/api/levels/acme/commands/dataset.tables")
        assert unknown.error["code"] == "UNKNOWN_OPERATION"

        begun = begin(browser, "shop.order", name="pens")
        made = ended(browser, begun.json()["started"])
        assert made["status"] == "success" and len(made["runs_made"]) == 1  # it is a change
    assert [operation for operation, _ in SEEN] == ["shop.order"]


def test_no_part_of_the_console_reads_a_list_of_its_own():
    """A screen with another list than its sessions would offer a form that none of them knows."""
    own = re.compile(r"\bMODULES\b|(?<![.\w])operations\(\)")
    found = {
        f"{path.name}: {line.strip()}"
        for path in CONSOLE.rglob("*.py")
        for line in path.read_text(encoding="utf-8").splitlines()
        if own.search(line) and not line.lstrip().startswith("def ")
    }
    assert found == set()
