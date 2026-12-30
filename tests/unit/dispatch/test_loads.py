"""What a module imports only as its calls work (`ModuleSpec.loads`): a job has imported all of it
before its call begins, so an update of toft that comes in between takes nothing from the job."""

from __future__ import annotations

import ast
import errno
import importlib.util
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

import toft
import toft_echo
from toft import modules
from toft.contracts import ErrorCategory
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.dispatch import Dispatcher, Handler, Outcome, loaded
from toft.dispatch.dispatcher import unexpected_error
from toft.dispatch.loaded import load_ahead
from toft.dispatch.module import ModuleSpec

SPECS = {spec.name: spec for spec in (*modules.MODULES, toft_echo.MODULE)}
# what a call imports by a name it puts together: the file that does -> all it may be
BY_NAME: dict[str, set[str]] = {
    "dispatch/loaded.py": set(),  # what it is given: the lists that are tried here
    "toft_db/engines.py": {f"toft_db.types.{p}" for p in ("oracle", "postgres", "sqlite")},
    "toft_files/handlers.py": {
        f"toft_files.types.{f}.reader" for f in ("csv", "excel", "json", "parquet", "xml")
    },
}
# what no runtime does: only main has a storage module's folders, a keyring or a clipboard, writes
# a command, shows a page or bundles a kit
MAIN_ONLY = {"storage", "vault", "toolkit"}
MAIN_FILES = {"toft_files/writing.py"}  # files.write


def package(spec: ModuleSpec) -> Path:
    name = spec.handlers[0].__module__.split(".")
    own = ".".join(name[:2] if name[0] == "toft" else name[:1])
    return Path(importlib.import_module(own).__file__ or "").parent


def late_imports(folder: Path) -> Iterator[tuple[str, str]]:
    """Each module of toft's that a function under `folder` imports, with the file it is in."""
    for path in sorted(folder.rglob("*.py")):
        file = f"{folder.name}/{path.relative_to(folder).as_posix()}"
        if file in MAIN_FILES:
            continue
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(function):
                for name in _imported(node, file):
                    yield file, name


def _imported(node: ast.AST, file: str) -> set[str]:
    if isinstance(node, ast.Import):
        return {a.name for a in node.names if a.name.startswith("toft")}
    if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("toft"):
        module = node.module or ""
        # `from package import module` names the module, `from module import name` does not
        found = {f"{module}.{a.name}" for a in node.names}
        return {name for name in found if _is_module(name)} or {module}
    if isinstance(node, ast.Call) and ast.unparse(node.func).endswith("import_module"):
        return BY_NAME[file]  # a new one has to say here what it may import
    return set()


def _is_module(name: str) -> bool:
    try:
        importlib.import_module(name)
    except ModuleNotFoundError:
        return False
    return True


@pytest.mark.parametrize("name", sorted(SPECS.keys() - MAIN_ONLY))
def test_a_module_names_all_that_its_calls_import_as_they_work(name):
    spec = SPECS[name]
    late = {what: file for file, what in late_imports(package(spec))}
    missing = {what: file for what, file in late.items() if what not in spec.loads}
    assert not missing, f"name these in the `loads` of {name}'s MODULE"
    assert sorted(set(spec.loads) - set(late)) == []  # nor any that no call imports late


def test_core_and_dispatch_import_nothing_of_toft_s_late():
    """Every runtime has these, whatever it runs."""
    here = Path(toft.__file__).parent
    late = [found for part in ("core", "dispatch") for found in late_imports(here / part)]
    assert late == [("core/personal.py", "toft.core.tenant")]  # it is there: both import each other


def test_what_is_not_there_is_left_for_the_call_to_say():
    """A runtime has what its calls need, not all that a module may import."""
    load_ahead(["toft_no_such.engine", "toft_echo.no_such", "toft_echo.handlers"])


@pytest.fixture
def newer(monkeypatch) -> None:
    """An update of toft came after this process began: it began before its files were written."""
    monkeypatch.setattr(loaded, "BEGAN", 0.0)


class Late(Handler):
    """Fails as code does that an update changed under it."""

    name = "late.write"
    module = "late"
    safety_tier = "S0"

    def on_handle(self, request):
        raise ImportError("cannot import name 'is_done'")


class LateToStart(Late):
    name = "late.list"

    def on_init(self, context):
        self.on_handle(None)


LATE = ModuleSpec("late", ModuleConfig, (Late, LateToStart))


@pytest.mark.parametrize("operation", ["late.write", "late.list"])
def test_an_import_that_fails_over_an_update_says_to_start_again(tenant, store, newer, operation):
    d = Dispatcher(tenant, {}, store)
    d.register(LATE)
    (error,) = d.dispatch(operation).errors
    assert error.code == "TOFT_UPDATED" and error.message.startswith(
        f"ImportError in {operation}: "
    )
    assert "kernel" in error.hint and "is_done" not in str(error)


def test_one_that_fails_with_toft_s_code_as_it_was_loaded_is_a_bug(tenant, store):
    d = Dispatcher(tenant, {}, store)
    d.register(LATE)
    codes = [d.dispatch(operation).errors[0].code for operation in ("late.write", "late.list")]
    assert codes == ["UNEXPECTED_ERROR", "HANDLER_INIT_FAILED"]


def test_what_the_computer_refuses_is_said_as_ever(newer):
    full = OSError(errno.ENOSPC, "No space left on device")
    assert unexpected_error("R", "late.write", full).code != "TOFT_UPDATED"


def test_a_file_that_an_update_took_away_counts_as_changed(monkeypatch, tmp_path):
    assert not loaded.is_newer_on_disk()
    for name, file in {"toft_gone": "__init__.py", "toft_gone.steps": "steps.py"}.items():
        gone = ModuleType(name)
        gone.__file__ = str(tmp_path / file)
        monkeypatch.setitem(sys.modules, name, gone)
    sys.modules["toft_gone"].__path__ = [str(tmp_path)]
    assert loaded.is_newer_on_disk()


def test_a_kit_that_its_owner_changes_is_no_update(monkeypatch, tmp_path):
    """The toolkit loads a kit's one file under such a name (`toft_toolkit.script`), and a kernel
    goes on while its owner works on it: a bug it meets then is no update of toft's."""
    kit = tmp_path / "halves.py"
    kit.write_text("x = 1", encoding="utf-8")
    os.utime(kit, (loaded.BEGAN + 60, loaded.BEGAN + 60))
    spec = importlib.util.spec_from_file_location("toft_kit_halves", kit)
    monkeypatch.setitem(sys.modules, "toft_kit_halves", importlib.util.module_from_spec(spec))
    assert not loaded.is_newer_on_disk()


def test_a_run_history_that_a_newer_toft_made_says_that(tenant, store):
    """Another session's toft was updated: no disk space helps."""
    said = "A newer toft migrated it: start this console or kernel again."

    def too_new(*_args, **_kept):
        raise HandlerError(ErrorCategory.UNSUPPORTED, "CATALOG_TOO_NEW", "runs.sqlite", said)

    store.finished = too_new
    d = Dispatcher(tenant, {}, store)
    d.register(ModuleSpec("fine", ModuleConfig, (Fine,)))
    (note,) = d.dispatch("fine.look").warnings
    assert (note.code, note.hint) == ("RUN_NOT_RECORDED", said)


class Fine(Handler):
    name = "fine.look"
    module = "fine"
    safety_tier = "S0"

    def on_handle(self, request):
        return Outcome()
