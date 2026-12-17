"""The import-boundary checker, scripts/architecture.py (AGENTS.md, "Import boundary").

Each test writes a small checkout (`src/toft/...` and `plugins/<name>/src/toft_<name>/...`)
under `tmp_path` and checks it.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
SCRIPT = ROOT / "scripts" / "architecture.py"
_spec = importlib.util.spec_from_file_location("architecture", SCRIPT)
arch = importlib.util.module_from_spec(_spec)
sys.modules["architecture"] = arch  # its dataclasses look their module up there
_spec.loader.exec_module(arch)

DRIVERS = ("oracledb", "psycopg", "paramiko", "exchangelib", "keyring", "deltalake", "duckdb")
ROOTS = ("cli", "api", "session", "console", "modules")


def _write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _main(repo: Path, rel: str, text: str) -> None:
    """A file of main: `src/toft/<rel>`."""
    _write(repo, f"src/toft/{rel}", text)


def _plugin(repo: Path, name: str, rel: str, text: str) -> None:
    """A file of plugin `name`: `plugins/<name>/src/toft_<name>/<rel>`."""
    _write(repo, f"plugins/{name}/src/toft_{name}/{rel}", text)


def _check(repo: Path) -> list[str]:
    (repo / "src" / "toft").mkdir(parents=True, exist_ok=True)
    return arch.check(repo)


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


# -- the script ------------------------------------------------------------------------------


def test_the_real_tree_has_no_violation():
    assert arch.check(ROOT) == []
    result = _run()
    assert (result.returncode, result.stdout) == (0, ""), result.stdout + result.stderr
    assert "no import-boundary violations" in result.stderr


def test_a_tree_with_violations_fails_with_one_line_per_violation(tmp_path):
    _main(tmp_path, "a/x.py", "import oracledb\nfrom toft.b.y import z\n")
    _plugin(tmp_path, "p", "handlers.py", "from toft_q import MODULE\n")

    result = _run(str(tmp_path))

    assert result.returncode == 1
    assert result.stdout.splitlines() == [
        "src/toft/a/x.py:1: imports oracledb "
        "(fix: import it lazily under src/toft/a/types/<engine>/)",
        "src/toft/a/x.py:2: imports toft.b.y "
        "(fix: module a reaches b with context.dispatch(...), never by import)",
        "plugins/p/src/toft_p/handlers.py:1: imports toft_q "
        "(fix: module p reaches q with context.dispatch(...), never by import)",
    ]
    assert "3 import-boundary violations" in result.stderr


def test_a_folder_that_is_not_a_checkout_is_refused_with_a_hint(tmp_path):
    result = _run(str(tmp_path))
    assert result.returncode == 2
    assert result.stdout == ""
    assert "has no src/toft/" in result.stderr and "fix:" in result.stderr


def test_a_file_that_does_not_parse_is_a_violation(tmp_path):
    _main(tmp_path, "a/x.py", "x = 1\ndef broken(:\n")
    (v,) = _check(tmp_path)
    assert v.startswith("src/toft/a/x.py:2: does not parse")


def test_a_file_with_a_byte_order_mark_is_read_as_python_reads_it(tmp_path):
    path = tmp_path / "src" / "toft" / "a" / "x.py"
    path.parent.mkdir(parents=True)
    path.write_bytes("\ufefffrom toft.b import c\n".encode())
    (v,) = _check(tmp_path)
    assert v.startswith("src/toft/a/x.py:1: imports toft.b")


# -- cross-module imports --------------------------------------------------------------------


def test_a_module_importing_another_module_is_one_violation_naming_both(tmp_path):
    _main(tmp_path, "a/x.py", "from toft.b.y import z\n")
    _main(tmp_path, "b/y.py", "z = 1\n")
    (v,) = _check(tmp_path)
    assert v.startswith("src/toft/a/x.py:1: imports toft.b.y")
    assert "module a reaches b with context.dispatch" in v


def test_a_plugin_importing_another_plugin_is_one_violation_naming_both(tmp_path):
    _plugin(tmp_path, "a", "x.py", "from toft_b import MODULE\n")
    _plugin(tmp_path, "b", "__init__.py", "MODULE = 1\n")
    (v,) = _check(tmp_path)
    assert v.startswith("plugins/a/src/toft_a/x.py:1: imports toft_b")
    assert "module a reaches b with context.dispatch" in v


@pytest.mark.parametrize(
    "source",
    [
        "from toft.storage import x\n",  # a managing module
        "import toft.cli\n",  # a root
        "from toft import storage\n",
    ],
)
def test_a_plugin_importing_main_beyond_the_core_packages_is_a_violation(tmp_path, source):
    _main(tmp_path, "storage/__init__.py", "")
    _main(tmp_path, "cli/__init__.py", "")
    _plugin(tmp_path, "a", "x.py", source)
    (v,) = _check(tmp_path)
    assert v.startswith("plugins/a/src/toft_a/x.py:1: imports toft.")


def test_a_module_of_main_importing_a_plugin_is_a_violation(tmp_path):
    _main(tmp_path, "storage/s.py", "import toft_a\n")
    (v,) = _check(tmp_path)
    assert v.startswith("src/toft/storage/s.py:1: imports toft_a")


def test_the_core_packages_and_itself_pass(tmp_path):
    allowed = (
        "import toft\n"
        "import toft.core.ids\n"
        "from toft.core import errors\n"
        "from toft import core, dispatch, contracts\n"
        "from toft.dispatch import Handler\n"
        "import toft.contracts.result\n"
    )
    _main(
        tmp_path, "a/x.py", allowed + "from toft.a.y import z\nfrom . import y\nfrom .y import z\n"
    )
    _main(tmp_path, "a/sub/w.py", "from .. import x\nfrom ..y import z\n")
    _plugin(tmp_path, "p", "x.py", allowed + "from toft_p.y import z\nfrom .y import z\n")
    _plugin(tmp_path, "p", "__init__.py", "from . import x\nfrom .x import y\n")
    assert _check(tmp_path) == []


def test_a_relative_import_into_another_module_is_a_violation(tmp_path):
    _main(tmp_path, "a/x.py", "from ..b import q\n")
    (v,) = _check(tmp_path)
    assert v.startswith("src/toft/a/x.py:1: imports toft.b")


def test_a_relative_import_beyond_the_package_is_a_violation(tmp_path):
    _main(tmp_path, "a/x.py", "from ... import q\n")
    _plugin(tmp_path, "p", "x.py", "from .. import q\n")
    vs = _check(tmp_path)
    assert len(vs) == 2
    assert vs[0].startswith("src/toft/a/x.py:1: imports ...")
    assert vs[1].startswith("plugins/p/src/toft_p/x.py:1: imports ..")
    assert all("climbs out of" in v for v in vs)


def test_a_lazy_import_inside_a_function_is_checked_too(tmp_path):
    _main(tmp_path, "a/x.py", "def f():\n    from toft.b import y\n    return y\n")
    (v,) = _check(tmp_path)
    assert v.startswith("src/toft/a/x.py:2: imports toft.b")


def test_core_imports_only_core(tmp_path):
    _main(tmp_path, "core/x.py", "import toft.core.ids\nfrom toft.core import errors\n")
    _main(tmp_path, "core/y.py", "from toft.contracts import Thing\nimport toft.dispatch\n")
    _main(tmp_path, "core/z.py", "from toft import contracts\nfrom toft.a.b import c\n")
    vs = _check(tmp_path)
    assert [v.split(" (fix")[0] for v in vs] == [
        "src/toft/core/y.py:1: imports toft.contracts",
        "src/toft/core/y.py:2: imports toft.dispatch",
        "src/toft/core/z.py:1: imports toft.contracts",
        "src/toft/core/z.py:2: imports toft.a.b",
    ]
    assert all("toft.core imports only toft.core" in v for v in vs)


def test_dispatch_and_contracts_import_only_the_core_packages(tmp_path):
    _main(tmp_path, "dispatch/x.py", "from toft.contracts import R\nfrom toft.core import ids\n")
    _main(tmp_path, "contracts/x.py", "from toft.core.errors import E\nimport toft.dispatch\n")
    assert _check(tmp_path) == []
    _main(tmp_path, "dispatch/y.py", "from toft.storage import x\nimport toft.modules\n")
    _main(tmp_path, "contracts/y.py", "import toft_echo\n")
    vs = _check(tmp_path)
    assert [v.split(" (fix")[0] for v in vs] == [
        "src/toft/contracts/y.py:1: imports toft_echo",
        "src/toft/dispatch/y.py:1: imports toft.storage",
        "src/toft/dispatch/y.py:2: imports toft.modules",
    ]
    assert all("a core package imports only toft.core, toft.dispatch and" in v for v in vs)


# -- drivers ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("driver", "place"),
    [
        ("oracledb", "main:db"),
        ("psycopg", "plugin:db"),
        ("paramiko", "plugin:transfer"),
        ("exchangelib", "plugin:mail"),
        ("keyring", "main:vault"),
        ("deltalake", "plugin:dataset"),
        ("duckdb", "plugin:pipeline"),
    ],
)
def test_a_driver_outside_its_engine_is_a_violation(tmp_path, driver, place):
    side, name = place.split(":")

    def write(rel: str, text: str) -> None:
        if side == "main":
            _main(tmp_path, f"{name}/{rel}", text)
        else:
            _plugin(tmp_path, name, rel, text)

    write(f"types/{driver}/engine.py", f"import {driver}\nfrom {driver} import thing\n")
    write("types/engine/lazy.py", f"def connect():\n    import {driver}.sub\n")
    assert _check(tmp_path) == []

    write("handlers.py", f"def on_init():\n    import {driver}\n")  # lazy, still outside
    write("types/flat.py", f"import {driver}\n")  # types/ itself is not an engine
    vs = _check(tmp_path)
    assert len(vs) == 2
    assert all(f"imports {driver} " in v and "/types/<engine>/" in v for v in vs)


def test_keyring_belongs_to_the_vault_of_main(tmp_path):
    _main(tmp_path, "vault/types/keyring/store.py", "import keyring\n")
    _main(tmp_path, "files/types/keyring/store.py", "import keyring\n")
    _plugin(tmp_path, "vault", "types/keyring/store.py", "import keyring\n")
    _plugin(tmp_path, "a", "types/x/store.py", "import keyring.backends\n")
    vs = _check(tmp_path)
    assert [v.split(" (fix")[0] for v in vs] == [
        "src/toft/files/types/keyring/store.py:1: imports keyring",
        "plugins/a/src/toft_a/types/x/store.py:1: imports keyring.backends",
        "plugins/vault/src/toft_vault/types/keyring/store.py:1: imports keyring",
    ]
    assert all("only main's vault imports keyring" in v for v in vs)
    assert all("a plugin gets secrets from the vault" in v for v in vs[1:])


def test_deltalake_and_duckdb_belong_to_dataset_and_pipeline(tmp_path):
    for driver in ("deltalake", "duckdb"):
        _plugin(tmp_path, "dataset", f"types/{driver}/e.py", f"import {driver}\n")
        _plugin(tmp_path, "pipeline", f"types/{driver}/e.py", f"import {driver}\n")
        _plugin(tmp_path, "files", f"types/{driver}/e.py", f"import {driver}\n")
        _main(tmp_path, f"storage/types/{driver}/e.py", f"import {driver}\n")
    vs = _check(tmp_path)
    assert [v.split(" (fix")[0] for v in vs] == [
        "src/toft/storage/types/deltalake/e.py:1: imports deltalake",
        "src/toft/storage/types/duckdb/e.py:1: imports duckdb",
        "plugins/files/src/toft_files/types/deltalake/e.py:1: imports deltalake",
        "plugins/files/src/toft_files/types/duckdb/e.py:1: imports duckdb",
    ]
    assert all("only dataset and pipeline import" in v for v in vs)


@pytest.mark.parametrize("place", ["core/x.py", "dispatch/x.py", "cli/x.py", "modules.py"])
def test_a_core_package_or_a_root_imports_no_driver(tmp_path, place):
    _main(tmp_path, place, "import oracledb\n")
    (v,) = _check(tmp_path)
    assert v.startswith(f"src/toft/{place}:1: imports oracledb")
    assert "drivers belong to a module's engine" in v


# -- the roots: cli, api, session, console, modules ------------------------------------------


def _root(repo: Path, root: str, text: str) -> str:
    """Write `text` as a file of root `root` (a package for cli, a file for the others);
    return the file's path as the checker prints it."""
    rel = f"{root}/__init__.py" if root == "cli" else f"{root}.py"
    _main(repo, rel, text)
    return f"src/toft/{rel}"


@pytest.mark.parametrize("root", ROOTS)
def test_a_root_may_import_a_modules_cli_facade_and_module(tmp_path, root):
    _main(tmp_path, "a/__init__.py", "MODULE = 1\n")
    _root(
        tmp_path,
        root,
        "from toft.a import MODULE, cli, facade\n"
        "from toft.a.cli import app\n"
        "import toft.a.facade\n"
        "from toft_p import MODULE as P\n"
        "from toft_p.cli import app as p_app\n"
        "import toft_p.facade\n"
        "from toft import core, dispatch, contracts, modules, session\n"
        "from toft import __version__\n"
        "import toft.core.ids\n"
        "from . import modules\n",
    )
    assert _check(tmp_path) == []


@pytest.mark.parametrize("root", ROOTS)
def test_a_root_reaching_into_a_modules_internals_is_a_violation(tmp_path, root):
    _main(tmp_path, "a/__init__.py", "MODULE = 1\n")
    shown = _root(
        tmp_path,
        root,
        "from toft.a.handlers import H\n"
        "from toft.a import handlers\n"
        "import toft.a\n"
        "from toft import a\n"
        "from toft.a import MODULE, Thing\n"
        "import toft_p.handlers\n"
        "from toft_p import X\n"
        "import toft_p\n",
    )
    vs = _check(tmp_path)
    assert [v.split(" (fix")[0] for v in vs] == [
        f"{shown}:1: imports toft.a.handlers",
        f"{shown}:2: imports toft.a.handlers",
        f"{shown}:3: imports toft.a",
        f"{shown}:4: imports toft.a",
        f"{shown}:5: imports toft.a.Thing",
        f"{shown}:6: imports toft_p.handlers",
        f"{shown}:7: imports toft_p.X",
        f"{shown}:8: imports toft_p",
    ]
    assert all("only through its cli, its facade or MODULE" in v for v in vs)


def test_the_toft_package_itself_is_checked_as_a_root(tmp_path):
    _main(tmp_path, "__init__.py", "from toft.session import init\nfrom toft.a import handlers\n")
    _main(tmp_path, "a/__init__.py", "")
    (v,) = _check(tmp_path)
    assert v.startswith("src/toft/__init__.py:2: imports toft.a.handlers")


def test_a_module_may_not_import_a_root_or_the_toft_package(tmp_path):
    _main(tmp_path, "a/x.py", "from toft import init\nimport toft.modules\nfrom toft import cli\n")
    _main(tmp_path, "cli/__init__.py", "")
    vs = _check(tmp_path)
    assert [v.split(" (fix")[0] for v in vs] == [
        "src/toft/a/x.py:1: imports toft.init",
        "src/toft/a/x.py:2: imports toft.modules",
        "src/toft/a/x.py:3: imports toft.cli",
    ]
