"""Who makes a CLI call, the tenant commands or a console gives the modules it has, as one gives
them to a `Session` (`specs`), and patches nothing. The word of a module that is not in the list is
as unknown there as one that toft never had. With no list given it is toft's own
(`toft.modules.MODULES`). That `toft console` hands on the list of its command is in
`console/test_command.py`.

`stock` and `shelf` are no modules of toft's own list, and that list's `dataset` is not in the one
given here."""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest

from toft import modules
from toft.artifacts.screens import Screen
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.session import Session, TenantCommands
from toft.testing import make_tenants, run_cli, tenant_cli

from .console.conftest import Browser, over_own_sessions, until
from .console.test_commands import begin, ended
from .stock import ORDERED, SHELF, STOCK, STOCKED

CONSOLE = Path(__file__).parents[2] / "src" / "toft" / "console"


@pytest.fixture(autouse=True)
def acme() -> None:
    make_tenants("acme")
    ORDERED.clear()


@pytest.fixture
def toft(capsys, monkeypatch) -> Callable[..., tuple[int, str, str]]:
    def run(*argv: str, specs: tuple[ModuleSpec, ...] | None = STOCKED) -> tuple[int, str, str]:
        return run_cli(argv, capsys, monkeypatch, specs=specs)

    return run


def test_a_command_knows_the_modules_it_is_given(toft):
    code, out, err = toft("--tenant", "acme", "stock", "order", "pens")
    assert (code, err) == (0, "") and "pens" in out
    assert ORDERED == ["pens"]
    code, out, err = toft("--tenant", "acme", "dataset", "tables")
    assert (code, out) == (2, "") and "invalid choice: 'dataset'" in err

    assert toft("--tenant", "acme", "dataset", "tables", specs=None)[0] == 0  # toft's own list
    code, _, err = toft("--tenant", "acme", "stock", "order", "pens", specs=None)
    assert code == 2 and "invalid choice: 'stock'" in err


def test_tab_offers_the_modules_it_is_given(toft):
    def offered(*words: str, specs: tuple[ModuleSpec, ...] | None = STOCKED) -> list[str]:
        code, out, err = toft("_complete", *words, specs=specs)
        assert (code, err) == (0, "")
        return out.split()

    assert "stock" in offered("") and "dataset" not in offered("")
    assert "order" in offered("stock", "") and offered("dataset", "") == []
    assert "stock" not in offered("", specs=None) and "dataset" in offered("", specs=None)


def test_the_names_that_tab_offers_come_from_a_module_it_is_given(toft):
    """They are read in a session, or by the tenant commands, of the same list."""
    for words, names in ((("",), ["pens"]), (("pens", "--shelf", ""), ["upper"])):
        code, out, err = toft("_complete", "--tenant", "acme", "stock", "order", *words)
        assert (code, err) == (0, "") and [w for w in out.split() if w[0] != "-"] == names


def test_the_tenant_commands_have_the_modules_they_are_given():
    with TenantCommands(specs=STOCKED) as commands:
        assert _refused(commands, "stock.order", good="pens") == "TENANT_REQUIRED"  # it is there
        assert _refused(commands, "dataset.tables") == "UNKNOWN_OPERATION"
    with TenantCommands() as commands:
        assert _refused(commands, "stock.order", good="pens") == "UNKNOWN_OPERATION"
        assert _refused(commands, "dataset.tables") == "TENANT_REQUIRED"


@pytest.mark.parametrize("words", [["shelf", "all"], ["doctor"]])
def test_a_list_without_the_tenant_commands_is_an_error_with_words(toft, words):
    """Only a test can give one."""
    with pytest.raises(ValueError, match="specs has no module 'tenant'"):
        toft(*words, specs=(STOCK, SHELF))


def test_a_plugin_s_commands_have_their_list_as_their_tenant_is_made(capsys, monkeypatch):
    with pytest.raises(AssertionError, match="invalid choice: 'tenant'"):
        tenant_cli(capsys, monkeypatch, specs=(STOCK, SHELF))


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
    """Its forms, its names and its doctors are in `console/test_command.py`."""
    with over_own_sessions(specs=STOCKED) as browser:
        tools = browser.get("/api/levels/acme/tools").json()["operations"]
        assert {"stock.order"} == {"stock.order", "dataset.tables"} & {one["name"] for one in tools}
        # what it did is a change, or is none, by what its module says of it
        counted = ended(browser, begin(browser, "stock.count").json()["started"])
        assert counted["status"] == "success" and "runs_made" not in counted


def test_the_look_of_a_console_s_pages_is_read_by_the_modules_it_is_given():
    """It is read beside the sessions, before anyone opens Personal."""
    artifacts = next(spec for spec in modules.MANAGING if spec.name == "artifacts")
    handlers = tuple(Dark if h.name == Dark.name else h for h in artifacts.handlers)
    dark = replace(artifacts, handlers=handlers)
    specs = tuple(dark if spec is artifacts else spec for spec in modules.MANAGING)
    with Session("personal", specs=specs):
        pass
    with over_own_sessions(specs=specs) as browser:
        # None: it could not be told in time
        look = until(lambda: {"is": said} if (said := _look(browser)) is not None else None)
        assert look == {"is": "dark"}


def _look(browser: Browser) -> str | None:
    return browser.get("/api/start").json()["look"]


class Dark(Screen):
    """Every screen was left dark."""

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"screen": request.params.screen, "kept": {"look": "dark"}})


# what reads toft's own list with none given, and how many arguments it has before the list (None:
# the list is given by its name alone)
LISTED = {"operations": 0, "as_it_stands": 1, "Session": None, "TenantCommands": None}


def test_no_part_of_the_console_reads_a_list_of_its_own():
    """A screen with another list than its sessions would offer a form that none of them knows. So
    none of it imports `toft.modules`, and whatever reads that by default is given a list."""
    own = {
        f"{path.name}:{node.lineno}: {ast.unparse(node)}"
        for path in CONSOLE.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if _reads_its_own(node)
    }
    assert own == set()


def _reads_its_own(node: ast.AST) -> bool:
    match node:
        case ast.Import(names=names):
            return any(one.name == "toft.modules" for one in names)
        case ast.ImportFrom(module="toft", names=names):
            return any(one.name == "modules" for one in names)
        case ast.ImportFrom(module="toft.modules"):
            return True
        case ast.Call(func=ast.Name(id=name), args=args, keywords=named) if name in LISTED:
            before = LISTED[name]
            by_place = before is not None and len(args) > before
            return not by_place and all(one.arg != "specs" for one in named)
    return False


@pytest.mark.parametrize(
    ("code", "own"),
    [
        ("from toft import modules", True),
        ("from toft.modules import MODULES", True),
        ("import toft.modules", True),
        ("operations()", True),
        ("operations(asked.modules)", False),
        ("self._session.operations()", False),  # a session's own
        ("as_it_stands(PERSONAL)", True),
        ("as_it_stands(PERSONAL, specs)", False),
        ("Session(level, opened_by='console')", True),
        ("Session(level, specs=specs)", False),
        ("TenantCommands(opened_by='console')", True),
        ("TenantCommands(specs=specs)", False),
    ],
)
def test_what_reads_a_list_of_its_own(code, own):
    assert any(_reads_its_own(node) for node in ast.walk(ast.parse(code))) is own
