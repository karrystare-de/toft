"""The import-boundary checker, scripts/architecture.py (AGENTS.md, "Import boundary").

Each test writes a small checkout (`src/toft/...` and `plugins/<name>/src/toft_<name>/...`)
under `tmp_path` and looks for violations in it.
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
Rule = arch.Rule

ROOTS = sorted(arch.ROOTS)


def test_the_checker_reads_toft_s_own_list_of_roots_and_core_packages():
    import toft

    assert frozenset(toft.ROOTS) == arch.ROOTS and "session" in arch.ROOTS
    assert frozenset(toft.CORE_PACKAGES) == arch.CORE == {"core", "dispatch", "contracts"}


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


def _find(repo: Path) -> list:
    (repo / "src" / "toft").mkdir(parents=True, exist_ok=True)
    return arch.find_violations(repo)


def _where(found: list) -> list[str]:
    """`<file>:<line>: <what>` of each violation, without its fix."""
    return [f"{v.file}:{v.line}: {v.what}" for v in found]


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
    result = _run()
    assert (result.returncode, result.stdout) == (0, ""), result.stdout + result.stderr
    assert "no violations" in result.stderr


def test_a_tree_with_violations_fails_with_one_line_per_violation(tmp_path):
    _main(tmp_path, "a/x.py", "import oracledb\nfrom toft.b.y import z\n")
    _plugin(tmp_path, "p", "handlers.py", "from toft_q import MODULE\n")

    result = _run(str(tmp_path))

    assert result.returncode == 1
    assert result.stdout.splitlines() == [
        "src/toft/a/x.py:1: imports oracledb (fix: main imports no driver but keyring; "
        "oracledb belongs in a plugin's types/<engine>/)",
        "src/toft/a/x.py:2: imports toft.b.y.z "
        "(fix: module a reaches b with context.dispatch(...), never by import)",
        "plugins/p/src/toft_p/handlers.py:1: imports toft_q.MODULE "
        "(fix: module p reaches q with context.dispatch(...), never by import)",
    ]
    assert (
        "3 violations: 1 driver, 2 cross-module import; the rules: AGENTS.md, Import boundary"
        in result.stderr
    )


def test_a_folder_that_is_not_a_checkout_is_refused_with_a_hint(tmp_path):
    result = _run(str(tmp_path))
    assert result.returncode == 2
    assert result.stdout == ""
    assert "has no src/toft/" in result.stderr and "fix:" in result.stderr


def test_a_file_that_does_not_parse_is_a_violation(tmp_path):
    _main(tmp_path, "a/x.py", "x = 1\ndef broken(:\n")
    (v,) = _find(tmp_path)
    assert (v.file, v.line, v.rule) == ("src/toft/a/x.py", 2, Rule.PARSE)
    assert v.what == "does not parse"


def test_a_file_with_a_byte_order_mark_is_read_as_python_reads_it(tmp_path):
    path = tmp_path / "src" / "toft" / "a" / "x.py"
    path.parent.mkdir(parents=True)
    path.write_bytes("\ufefffrom toft.b import c\n".encode())
    assert _where(_find(tmp_path)) == ["src/toft/a/x.py:1: imports toft.b.c"]


# -- cross-module imports --------------------------------------------------------------------


def test_a_module_importing_another_module_is_one_violation_naming_both(tmp_path):
    _main(tmp_path, "a/x.py", "from toft.b.y import z\n")
    _main(tmp_path, "b/y.py", "z = 1\n")
    (v,) = _find(tmp_path)
    assert (v.file, v.line, v.what, v.rule) == (
        "src/toft/a/x.py",
        1,
        "imports toft.b.y.z",
        Rule.CROSS_MODULE,
    )
    assert "module a reaches b with context.dispatch" in v.fix


def test_a_plugin_importing_another_plugin_is_one_violation_naming_both(tmp_path):
    _plugin(tmp_path, "a", "x.py", "from toft_b import MODULE\n")
    _plugin(tmp_path, "b", "__init__.py", "MODULE = 1\n")
    (v,) = _find(tmp_path)
    assert (v.file, v.what) == ("plugins/a/src/toft_a/x.py", "imports toft_b.MODULE")
    assert v.rule is Rule.CROSS_MODULE and "module a reaches b" in v.fix


@pytest.mark.parametrize(
    ("source", "what"),
    [
        ("from toft.storage import x\n", "imports toft.storage.x"),  # a managing module
        ("import toft.cli\n", "imports toft.cli"),  # a root
        ("from toft import storage\n", "imports toft.storage"),
        ("import toft\n", "imports toft"),  # the toft package: a root
        ("from toft import init\n", "imports toft.init"),
    ],
)
def test_a_plugin_importing_main_beyond_the_core_packages_is_a_violation(tmp_path, source, what):
    _main(tmp_path, "storage/__init__.py", "")
    _plugin(tmp_path, "a", "x.py", source)
    (v,) = _find(tmp_path)
    assert (v.file, v.what, v.rule) == ("plugins/a/src/toft_a/x.py", what, Rule.CROSS_MODULE)


def test_the_package_behind_kit_is_the_toolkit_plugins_to_import(tmp_path):
    """toft_kit is the toolkit project's own package, no plugin, whatever its name looks like."""
    _plugin(tmp_path, "toolkit", "x.py", "from toft_kit import api\n")
    assert _find(tmp_path) == []
    _plugin(tmp_path, "b", "x.py", "from toft_kit import api\n")
    _main(tmp_path, "vault/x.py", "import toft_kit\n")
    assert [v.rule for v in _find(tmp_path)] == [Rule.CROSS_MODULE] * 2


def test_a_module_of_main_importing_a_plugin_is_a_violation(tmp_path):
    _main(tmp_path, "storage/s.py", "import toft_a\n")
    assert _where(_find(tmp_path)) == ["src/toft/storage/s.py:1: imports toft_a"]


def test_the_core_packages_and_itself_pass(tmp_path):
    allowed = (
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
    assert _find(tmp_path) == []


def test_a_relative_import_into_another_module_is_a_violation(tmp_path):
    _main(tmp_path, "a/x.py", "from ..b import q\n")
    assert _where(_find(tmp_path)) == ["src/toft/a/x.py:1: imports toft.b.q"]


def test_a_relative_import_beyond_the_package_is_a_violation(tmp_path):
    _main(tmp_path, "a/x.py", "from ... import q\n")
    _plugin(tmp_path, "p", "x.py", "from .. import q\n")
    found = _find(tmp_path)
    assert _where(found) == [
        "src/toft/a/x.py:1: imports ...",
        "plugins/p/src/toft_p/x.py:1: imports ..",
    ]
    assert all(v.rule is Rule.RELATIVE and "climbs out of" in v.fix for v in found)


def test_a_lazy_import_inside_a_function_is_found_too(tmp_path):
    _main(tmp_path, "a/x.py", "def f():\n    from toft.b import y\n    return y\n")
    assert _where(_find(tmp_path)) == ["src/toft/a/x.py:2: imports toft.b.y"]


def test_an_import_by_a_constant_name_is_found_too(tmp_path):
    _main(
        tmp_path,
        "a/x.py",
        "import importlib\n"
        "from importlib import import_module\n"
        "def f(name):\n"
        "    importlib.import_module('toft.tenants')\n"
        "    import_module('toft_b.handlers')\n"
        "    __import__('toft.core.ids')\n"
        "    import_module('.handlers', 'toft.b')\n"
        "    import_module(name)\n"  # not a constant: nothing to read
        "    import_module('.y', package='toft.a')\n",
    )
    _plugin(tmp_path, "p", "x.py", "def f():\n    return __import__('oracledb')\n")
    found = _find(tmp_path)
    assert _where(found) == [
        "src/toft/a/x.py:4: imports toft.tenants",
        "src/toft/a/x.py:5: imports toft_b.handlers",
        "src/toft/a/x.py:7: imports toft.b.handlers",
        "plugins/p/src/toft_p/x.py:2: imports oracledb",
    ]
    assert [v.rule for v in found] == [Rule.CROSS_MODULE] * 3 + [Rule.DRIVER]


@pytest.mark.parametrize("place", ["a/x.py", "core/x.py", "dispatch/x.py"])
def test_import_toft_is_a_root_import(tmp_path, place):
    """`import toft` then `toft.tenants.handlers.H` would reach anything: only roots may."""
    _main(tmp_path, place, "import toft\n")
    assert _where(_find(tmp_path)) == [f"src/toft/{place}:1: imports toft"]


def test_core_imports_only_core(tmp_path):
    _main(tmp_path, "core/x.py", "import toft.core.ids\nfrom toft.core import errors\n")
    _main(tmp_path, "core/y.py", "from toft.contracts import Thing\nimport toft.dispatch\n")
    _main(tmp_path, "core/z.py", "from toft import contracts\nfrom toft.a.b import c\n")
    found = _find(tmp_path)
    assert _where(found) == [
        "src/toft/core/y.py:1: imports toft.contracts.Thing",
        "src/toft/core/y.py:2: imports toft.dispatch",
        "src/toft/core/z.py:1: imports toft.contracts",
        "src/toft/core/z.py:2: imports toft.a.b.c",
    ]
    assert all(v.rule is Rule.CORE and "toft.core imports only toft.core" in v.fix for v in found)


def test_dispatch_and_contracts_import_only_the_core_packages(tmp_path):
    _main(tmp_path, "dispatch/x.py", "from toft.contracts import R\nfrom toft.core import ids\n")
    _main(tmp_path, "contracts/x.py", "from toft.core.errors import E\nimport toft.dispatch\n")
    assert _find(tmp_path) == []
    _main(tmp_path, "dispatch/y.py", "from toft.storage import x\nimport toft.modules\n")
    _main(tmp_path, "contracts/y.py", "import toft_echo\n")
    found = _find(tmp_path)
    assert _where(found) == [
        "src/toft/contracts/y.py:1: imports toft_echo",
        "src/toft/dispatch/y.py:1: imports toft.storage.x",
        "src/toft/dispatch/y.py:2: imports toft.modules",
    ]
    assert all("a core package imports only toft.core, toft.dispatch and" in v.fix for v in found)


# -- drivers ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("driver", "plugin"),
    [
        ("oracledb", "db"),
        ("psycopg", "db"),
        ("paramiko", "transfer"),
        ("exchangelib", "mail"),
        ("deltalake", "dataset"),
        ("duckdb", "pipeline"),
    ],
)
def test_a_driver_outside_its_plugins_engine_is_a_violation(tmp_path, driver, plugin):
    _plugin(
        tmp_path, plugin, f"types/{driver}/engine.py", f"import {driver}\nfrom {driver} import t\n"
    )
    _plugin(tmp_path, plugin, "types/engine/lazy.py", f"def connect():\n    import {driver}.sub\n")
    assert _find(tmp_path) == []

    _plugin(tmp_path, plugin, "handlers.py", f"def on_init():\n    import {driver}\n")  # lazy
    _plugin(tmp_path, plugin, "types/flat.py", f"import {driver}\n")  # types/ is no engine
    found = _find(tmp_path)
    assert _where(found) == [
        f"plugins/{plugin}/src/toft_{plugin}/handlers.py:2: imports {driver}",
        f"plugins/{plugin}/src/toft_{plugin}/types/flat.py:1: imports {driver}",
    ]
    home = f"plugins/{plugin}/src/toft_{plugin}/types/<engine>/"
    assert all(v.rule is Rule.DRIVER and home in v.fix for v in found)


SHEETS = """[project]
name = "toft-sheets"

[project.optional-dependencies]
run = ["pyarrow>=17,<27"]  # every call's: main has it
excel = ["openpyxl>=3.1,<4", "toft-sheets[xml]"]
xml = ["defusedxml>=0.7,<0.8"]
oracle = ["oracledb>=3.0,<4"]  # a driver keeps the driver rule
"""


def test_a_kits_extra_is_no_feature_package(tmp_path):
    """The toolkit plugin's extras are the kits': only a kit's own script, outside every
    package of toft's, imports what one installs, and main has some of them itself."""
    plugin = tmp_path / "plugins" / "toolkit"
    plugin.mkdir(parents=True)
    (tmp_path / "toolkit" / "utils" / "qrcode").mkdir(parents=True)
    (tmp_path / "toolkit" / "tools" / "s3").mkdir(parents=True)
    (plugin / "pyproject.toml").write_text(
        '[project]\nname = "toft-toolkit"\n[project.optional-dependencies]\n'
        'qrcode = ["segno>=1.6,<2"]\ns3 = ["pyarrow>=17,<27"]\nown = ["mine>=1,<2"]\n',
        encoding="utf-8",
    )
    assert arch.feature_packages(tmp_path) == {"mine": (("toolkit", "own"),)}


def test_the_toolkit_plugins_own_code_imports_no_kits_package(tmp_path):
    """Its extra installs one for the kit's script, in a runtime made for that kit: no other
    call has it. What every install of toft has (pyarrow) is no kit's."""
    (tmp_path / "toolkit" / "utils" / "pdftools").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "toft"\ndependencies = ["pyarrow>=17,<27"]\n', encoding="utf-8"
    )
    lines = "import segno\nimport pyarrow\n\ndef f():\n    from pypdf import PdfReader\n"
    for name in ("toolkit", "other"):
        _plugin(tmp_path, name, "x.py", lines)
    (tmp_path / "plugins" / "toolkit" / "pyproject.toml").write_text(
        '[project]\nname = "toft-toolkit"\n[project.optional-dependencies]\n'
        'pdftools = ["pypdf>=6,<7", "pyarrow>=17,<27", "oracledb>=3,<4"]\nrun = ["segno>=1"]\n',
        encoding="utf-8",
    )
    (found,) = _find(tmp_path)
    assert _where([found]) == ["plugins/toolkit/src/toft_toolkit/x.py:5: imports pypdf"]
    assert found.rule is Rule.FEATURE and "kit's own script" in found.fix


def test_a_plugin_s_feature_packages_are_imported_only_in_its_engines(tmp_path):
    """What a plugin's extras beyond `run` install (its features), read from its
    pyproject.toml, is imported only in its own `types/<engine>/`, as a driver is: main and
    a runtime built for another feature lack it."""
    _write(tmp_path, "plugins/sheets/pyproject.toml", SHEETS)
    _plugin(tmp_path, "sheets", "types/excel/reader.py", "import openpyxl\nimport pyarrow\n")
    _plugin(tmp_path, "sheets", "types/xml/lazy.py", "def read():\n    import defusedxml.sax\n")
    assert _find(tmp_path) == []
    assert arch.feature_packages(tmp_path) == {
        "openpyxl": (("sheets", "excel"),),
        "defusedxml": (("sheets", "xml"),),
    }

    _plugin(tmp_path, "sheets", "handlers.py", "def on_init():\n    import openpyxl\n")  # lazy
    _plugin(tmp_path, "sheets", "types/flat.py", "from defusedxml import ElementTree\n")
    _plugin(tmp_path, "other", "types/x/reader.py", "import openpyxl.reader\n")
    _main(tmp_path, "a/types/x/reader.py", "import defusedxml\n")
    found = _find(tmp_path)
    assert _where(found) == [
        "src/toft/a/types/x/reader.py:1: imports defusedxml",
        "plugins/other/src/toft_other/types/x/reader.py:1: imports openpyxl.reader",
        "plugins/sheets/src/toft_sheets/handlers.py:2: imports openpyxl",
        "plugins/sheets/src/toft_sheets/types/flat.py:1: imports defusedxml",
    ]
    assert all(v.rule is Rule.FEATURE for v in found)
    assert "sheets's excel feature" in found[1].fix
    assert "plugins/sheets/src/toft_sheets/types/<engine>/" in found[1].fix


def test_a_plugin_whose_run_installs_another_s_feature_package_imports_it_too(tmp_path):
    """In its engines, as every one of its calls has it; what is in no feature stays free."""
    _write(tmp_path, "plugins/sheets/pyproject.toml", SHEETS)
    _write(
        tmp_path,
        "plugins/chains/pyproject.toml",
        '[project]\nname = "toft-chains"\n[project.optional-dependencies]\n'
        'run = ["defusedxml>=0.7", "pyarrow>=17", "duckdb>=2"]\n',
    )
    _plugin(tmp_path, "chains", "types/xml/reader.py", "import defusedxml.ElementTree\n")
    _plugin(tmp_path, "chains", "rows.py", "import pyarrow\n")
    _plugin(tmp_path, "sheets", "types/xml/reader.py", "import defusedxml\n")
    assert _find(tmp_path) == []
    assert arch.feature_packages(tmp_path) == {
        "openpyxl": (("sheets", "excel"),),
        "defusedxml": (("chains", "run"), ("sheets", "xml")),
    }
    _plugin(tmp_path, "chains", "steps.py", "def run():\n    import defusedxml\n")
    _plugin(tmp_path, "other", "types/x/reader.py", "import defusedxml\n")
    found = _find(tmp_path)
    assert _where(found) == [
        "plugins/chains/src/toft_chains/steps.py:2: imports defusedxml",
        "plugins/other/src/toft_other/types/x/reader.py:1: imports defusedxml",
    ]
    assert "chains's run feature or sheets's xml feature" in found[0].fix


@pytest.mark.parametrize(
    ("driver", "place"),
    [
        ("oracledb", "db/types/oracle/x.py"),
        ("paramiko", "storage/types/sftp/x.py"),
        ("psycopg", "a/x.py"),
        ("exchangelib", "mail/types/ews/x.py"),
        ("deltalake", "dataset/types/delta/x.py"),
        ("duckdb", "pipeline/types/duckdb/x.py"),
    ],
)
def test_main_imports_no_driver_but_keyring(tmp_path, driver, place):
    _main(tmp_path, place, f"import {driver}\n")
    (v,) = _find(tmp_path)
    assert (v.file, v.what, v.rule) == (f"src/toft/{place}", f"imports {driver}", Rule.DRIVER)
    assert f"main imports no driver but keyring; {driver} belongs in a plugin's" in v.fix


def test_keyring_belongs_to_the_engine_of_mains_vault(tmp_path):
    _main(tmp_path, "vault/types/keyring/store.py", "import keyring\n")
    assert _find(tmp_path) == []
    _main(tmp_path, "vault/store.py", "def f():\n    import keyring\n")
    _main(tmp_path, "files/types/keyring/store.py", "import keyring\n")
    _plugin(tmp_path, "vault", "types/keyring/store.py", "import keyring\n")
    _plugin(tmp_path, "a", "types/x/store.py", "import keyring.backends\n")
    found = _find(tmp_path)
    assert _where(found) == [
        "src/toft/files/types/keyring/store.py:1: imports keyring",
        "src/toft/vault/store.py:2: imports keyring",
        "plugins/a/src/toft_a/types/x/store.py:1: imports keyring.backends",
        "plugins/vault/src/toft_vault/types/keyring/store.py:1: imports keyring",
    ]
    assert "only main's vault imports keyring" in found[0].fix
    assert "import it lazily under src/toft/vault/types/<engine>/" in found[1].fix
    assert all("a plugin gets secrets from the vault" in v.fix for v in found[2:])


def test_deltalake_and_duckdb_belong_to_the_dataset_and_pipeline_plugins(tmp_path):
    for driver in ("deltalake", "duckdb"):
        _plugin(tmp_path, "dataset", f"types/{driver}/e.py", f"import {driver}\n")
        _plugin(tmp_path, "pipeline", f"types/{driver}/e.py", f"import {driver}\n")
        _plugin(tmp_path, "files", f"types/{driver}/e.py", f"import {driver}\n")
    found = _find(tmp_path)
    assert _where(found) == [
        "plugins/files/src/toft_files/types/deltalake/e.py:1: imports deltalake",
        "plugins/files/src/toft_files/types/duckdb/e.py:1: imports duckdb",
    ]
    assert all("only the dataset and pipeline plugins import" in v.fix for v in found)


@pytest.mark.parametrize("place", ["core/x.py", "dispatch/x.py", "cli/x.py", "modules.py"])
def test_a_core_package_or_a_root_imports_no_driver(tmp_path, place):
    _main(tmp_path, place, "import oracledb\n")
    assert _where(_find(tmp_path)) == [f"src/toft/{place}:1: imports oracledb"]


# -- the dispatcher: a module calls context.dispatch -----------------------------------------


BYPASSES = (
    "from toft.dispatch import Dispatcher\n"
    "import toft.dispatch\n"
    "class H:\n"
    "    def on_handle(self, request):\n"
    "        self.context.dispatcher.dispatch('b.op')\n"
    "        self.context.dispatcher.dispatch_child(self.context, 'b.op')\n"
    "        self.context.dispatcher._context('b')\n"
    "        Dispatcher(None, {}, None)\n"
    "        toft.dispatch.Dispatcher(None, {}, None)\n"
    "        run = self.context.dispatcher.dispatch\n"
    "        dispatcher = self.context.dispatcher\n"
    "        dispatcher.dispatch('b.op')\n"
    "        self.context.dispatcher.modules()\n"  # the design's: storage reads owns_scope
    "        self.context.dispatcher.session_id\n"
    "        return self.context.dispatch('b.op')\n"
)


def test_a_module_or_plugin_calling_the_dispatcher_itself_is_a_violation(tmp_path):
    _main(tmp_path, "a/handlers.py", BYPASSES)
    _plugin(tmp_path, "p", "handlers.py", BYPASSES)
    found = _find(tmp_path)
    expected = [
        "5: calls dispatcher.dispatch",
        "6: calls dispatcher.dispatch_child",
        "7: calls dispatcher._context",
        "8: builds a Dispatcher",
        "9: builds a Dispatcher",
        "10: calls dispatcher.dispatch",
        "12: calls dispatcher.dispatch",
    ]
    assert _where(found) == [
        *(f"src/toft/a/handlers.py:{line}" for line in expected),
        *(f"plugins/p/src/toft_p/handlers.py:{line}" for line in expected),
    ]
    assert all(v.rule is Rule.DISPATCH and "context.dispatch(" in v.fix for v in found)


@pytest.mark.parametrize("place", ["dispatch/planner.py", "session.py", "testing/__init__.py"])
def test_the_core_packages_and_the_roots_may_use_the_dispatcher(tmp_path, place):
    _main(
        tmp_path, place, BYPASSES.replace("import toft.dispatch\n", "from toft import dispatch\n")
    )
    assert _find(tmp_path) == []


@pytest.mark.parametrize("name", ["release_cursor", "interrupted"])
def test_only_the_runtimes_executor_may_read_these_of_the_dispatcher(tmp_path, name):
    """`release_cursor` is the runtimes module's executor's way to main's release queue (its
    idle watch), and `interrupted` how its waits end: any other module, the runtimes module's
    other files and a plugin using one bypass context.dispatch."""
    keeps = f"class E:\n    def __init__(self, context):\n        x = context.dispatcher.{name}\n"
    _main(tmp_path, "runtimes/executor.py", keeps)
    _main(tmp_path, "runtimes/handlers.py", keeps)
    _main(tmp_path, "a/executor.py", keeps)
    _plugin(tmp_path, "p", "executor.py", keeps)
    found = _find(tmp_path)
    assert sorted(_where(found)) == [
        f"plugins/p/src/toft_p/executor.py:3: calls dispatcher.{name}",
        f"src/toft/a/executor.py:3: calls dispatcher.{name}",
        f"src/toft/runtimes/handlers.py:3: calls dispatcher.{name}",
    ]
    assert all(v.rule is Rule.DISPATCH for v in found)


# what runs a ticket in this process: toft's own (the worker's, toft.testing's), never a module's
RUNNERS = (
    "import sys\n"
    "from toft.dispatch._ticketrun import TicketRun\n"
    "import toft.dispatch._inline\n"
    "from toft.dispatch import _ticketrun\n"
    "def on_handle(context, ticket):\n"
    "    TicketRun(ticket, context.dispatcher.modules()).result()\n"
    "    sys.modules['toft.dispatch._ticketrun'].TicketRun(ticket, ()).result()\n"
    "    toft.dispatch._inline.InlineExecutor(context)\n"
)


def test_a_module_or_plugin_running_a_ticket_itself_is_a_violation(tmp_path):
    _main(tmp_path, "a/handlers.py", RUNNERS)
    _plugin(tmp_path, "p", "handlers.py", RUNNERS)
    found = _find(tmp_path)
    expected = [
        "2: imports toft.dispatch._ticketrun.TicketRun",
        "3: imports toft.dispatch._inline",
        "4: imports toft.dispatch._ticketrun",
        "6: runs a ticket itself (TicketRun)",
        "7: runs a ticket itself (TicketRun)",
        "8: runs a ticket itself (InlineExecutor)",
    ]
    assert _where(found) == [
        *(f"src/toft/a/handlers.py:{line}" for line in expected),
        *(f"plugins/p/src/toft_p/handlers.py:{line}" for line in expected),
    ]
    assert all("context.dispatch(" in v.fix for v in found)


@pytest.mark.parametrize("place", ["dispatch/calls.py", "testing/__init__.py", "worker/run.py"])
def test_the_core_packages_and_the_roots_may_run_a_ticket(tmp_path, place):
    _main(tmp_path, place, RUNNERS)
    assert _find(tmp_path) == []


# -- the roots -------------------------------------------------------------------------------


def _root(repo: Path, root: str, text: str) -> str:
    """Write `text` as a file of root `root` (a package for cli, worker and testing, a file
    for the others); return the file's path as the checker prints it."""
    rel = {
        "cli": "cli/__init__.py",
        "worker": "worker/__main__.py",
        "testing": "testing/__init__.py",
    }.get(root, f"{root}.py")
    _main(repo, rel, text)
    return f"src/toft/{rel}"


@pytest.mark.parametrize("root", ROOTS)
def test_a_root_may_import_a_modules_cli_facade_and_module(tmp_path, root):
    _main(tmp_path, "a/__init__.py", "MODULE = 1\n")
    _root(
        tmp_path,
        root,
        "import toft\n"
        "from toft.a import MODULE, cli, facade\n"
        "from toft.a.cli import app\n"
        "import toft.a.facade\n"
        "from toft_p import MODULE as P\n"
        "from toft_p.cli import app as p_app\n"
        "import toft_p.facade\n"
        "from toft import core, dispatch, contracts, modules, session, worker, testing\n"
        "from toft import __version__\n"
        "import toft.core.ids\n"
        "from toft.modules import MANAGING\n"
        "import importlib\n"
        "importlib.import_module(f'toft_{name}')\n",  # by a name it reads, as the worker does
    )
    assert _find(tmp_path) == []


@pytest.mark.parametrize("root", ROOTS)
def test_a_root_reaching_into_a_modules_internals_is_a_violation(tmp_path, root):
    _main(tmp_path, "a/__init__.py", "MODULE = 1\n")
    file = _root(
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
    found = _find(tmp_path)
    assert _where(found) == [
        f"{file}:1: imports toft.a.handlers.H",
        f"{file}:2: imports toft.a.handlers",
        f"{file}:3: imports toft.a",
        f"{file}:4: imports toft.a",
        f"{file}:5: imports toft.a.Thing",
        f"{file}:6: imports toft_p.handlers",
        f"{file}:7: imports toft_p.X",
        f"{file}:8: imports toft_p",
    ]
    fix = "only through its cli, its facade or MODULE"
    assert all(v.rule is Rule.ROOT and fix in v.fix for v in found)


def test_the_toft_package_itself_is_a_root(tmp_path):
    _main(tmp_path, "__init__.py", "from toft.session import init\nfrom toft.a import handlers\n")
    _main(tmp_path, "a/__init__.py", "")
    assert _where(_find(tmp_path)) == ["src/toft/__init__.py:2: imports toft.a.handlers"]


def test_a_module_may_not_import_a_root_or_the_toft_package(tmp_path):
    _main(tmp_path, "a/x.py", "from toft import init\nimport toft.modules\nfrom toft import cli\n")
    _main(tmp_path, "cli/__init__.py", "")
    assert _where(_find(tmp_path)) == [
        "src/toft/a/x.py:1: imports toft.init",
        "src/toft/a/x.py:2: imports toft.modules",
        "src/toft/a/x.py:3: imports toft.cli",
    ]


# -- the plugins' layout ---------------------------------------------------------------------


def test_a_plugin_with_another_layout_fails_loudly(tmp_path):
    """A plugin's package is plugins/<name>/src/toft_<name>/; one elsewhere is not skipped."""
    _write(tmp_path, "plugins/flat/pyproject.toml", "")
    _write(tmp_path, "plugins/flat/toft_flat/handlers.py", "import oracledb\n")
    _plugin(tmp_path, "ok", "handlers.py", "")
    _write(tmp_path, "plugins/ok/tests/test_ok.py", "import oracledb\n")  # tests: any import
    _write(tmp_path, "plugins/ok/setup.py", "import oracledb\n")
    _write(tmp_path, "plugins/ok/src/toft_other/x.py", "")
    found = _find(tmp_path)
    assert _where(found) == [
        "plugins/flat:None: has no src/toft_flat/",
        "plugins/flat/toft_flat/handlers.py:None: is outside plugins/flat/src/toft_flat/",
        "plugins/ok/setup.py:None: is outside plugins/ok/src/toft_ok/",
        "plugins/ok/src/toft_other/x.py:None: is outside plugins/ok/src/toft_ok/",
    ]
    assert all(v.rule is Rule.LAYOUT and "plugins/README.md" in v.fix for v in found)
    assert str(found[0]) == (
        "plugins/flat: has no src/toft_flat/ (fix: a plugin's package is "
        "plugins/<name>/src/toft_<name>/; see plugins/README.md, Layout)"
    )


def test_the_plugin_folders_are_every_folder_under_plugins(tmp_path):
    for name in ("b", "a", "__pycache__", ".hidden"):
        (tmp_path / "plugins" / name).mkdir(parents=True)
    _write(tmp_path, "plugins/README.md", "")
    assert [f.name for f in arch.plugin_folders(tmp_path)] == ["a", "b"]
    assert arch.plugin_package(tmp_path / "plugins" / "a") == tmp_path / "plugins/a/src/toft_a"


# -- paths -----------------------------------------------------------------------------------

RAW_PATHS = (
    "import os\n"  # 1
    "import shutil\n"
    "from pathlib import Path\n"
    "from os import listdir as ls\n"
    "class H:\n"  # 5
    "    def on_handle(self, request):\n"
    "        p = request.params\n"
    "        open(p.file).read()\n"
    "        Path(p.folder).iterdir()\n"
    "        os.makedirs(p.folder)\n"  # 10
    "        shutil.rmtree(p.folder)\n"
    "        (self.context.tenant.files_root / 'x').write_text('y')\n"
    "        ls(self.context.tenant.temp)\n"
    "        here = self.context.tenant.root / 'sneaked.txt'\n"
    "        here.open('w')\n"  # 15
    "        os.remove(os.path.join(p.folder, 'a'))\n"
    "        p.name.replace('a', 'b')\n"
)
RAW_FOUND = [
    "8: opens a file or folder from a value it did not get as a ScopedPath (open)",
    "9: builds a path with Path(...)",
    "9: opens a file or folder from a value it did not get as a ScopedPath (.iterdir)",
    "10: opens a file or folder from a value it did not get as a ScopedPath (os.makedirs)",
    "11: opens a file or folder from a value it did not get as a ScopedPath (shutil.rmtree)",
    "12: opens a file or folder from a value it did not get as a ScopedPath (.write_text)",
    "12: reads the tenant's own folders (files_root)",
    "13: opens a file or folder from a value it did not get as a ScopedPath (os.listdir)",
    "13: reads the tenant's own folders (temp)",
    "14: reads the tenant's own folders (root)",
    "15: opens a file or folder from a value it did not get as a ScopedPath (.open)",
    "16: builds a path with os.path.join(...)",
    "16: opens a file or folder from a value it did not get as a ScopedPath (os.remove)",
]


def test_a_handler_using_a_path_it_did_not_get_as_a_scoped_path_is_a_violation(tmp_path):
    _main(tmp_path, "a/handlers.py", RAW_PATHS)
    _plugin(tmp_path, "p", "handlers.py", RAW_PATHS)
    found = _find(tmp_path)
    assert _where(found) == [
        *(f"src/toft/a/handlers.py:{line}" for line in RAW_FOUND),
        *(f"plugins/p/src/toft_p/handlers.py:{line}" for line in RAW_FOUND),
    ]
    assert all(v.rule is Rule.RAW_PATH and "storage.path" in v.fix for v in found)


@pytest.mark.parametrize("call", ["real_path", "resolved"])
def test_a_real_path_a_handler_asks_for_itself_is_one_it_built(tmp_path, call):
    """As `os.path.realpath` is, which these stand for."""
    _main(
        tmp_path,
        "a/handlers.py",
        f"from toft.core.paths import {call}\ndef handle(p):\n    open({call}(p.file))\n",
    )
    assert _where(_find(tmp_path)) == [
        f"src/toft/a/handlers.py:3: builds a path with toft.core.paths.{call}(...)",
        "src/toft/a/handlers.py:3: opens a file or folder from a value it did not get as a "
        "ScopedPath (open)",
    ]


SCOPED = (
    "import os\n"
    "from dataclasses import dataclass\n"
    "from toft.core.scoped_paths import ScopedPath\n"
    "class H:\n"
    "    def on_init(self, context):\n"
    "        self.home = context.dispatch('storage.path', scope='a').value\n"
    "    def on_handle(self, request):\n"
    "        result = self.context.dispatch('storage.path', scope='a', relative='x', write=True)\n"
    "        path = result.value\n"
    "        path.read_text()\n"
    "        (path / 'b').write_text('c')\n"
    "        path.joinpath('d', 'e').mkdir(parents=True)\n"
    "        for child in path.parent.iterdir():\n"
    "            child.unlink()\n"
    "        open(path.os_path_to_read(), 'rb').close()\n"
    "        os.listdir(self.home.os_path_to_read())\n"
    "        (self.home / 'f').touch()\n"
    "        tidy(path)\n"
    "        'a b'.replace(' ', '_')\n"
    "def tidy(target: ScopedPath) -> None:\n"
    "    target.rmdir()\n"
    "    kept = [p for p in target.iterdir()]\n"
    "    kept[0].unlink()\n"
)


def test_a_handler_using_only_scoped_paths_passes(tmp_path):
    _main(tmp_path, "a/handlers.py", SCOPED)
    _plugin(tmp_path, "p", "handlers.py", SCOPED)
    assert _where(_find(tmp_path)) == []


@pytest.mark.parametrize("owner", ["storage", "tenants"])
def test_storage_and_the_tenant_module_place_folders_themselves(tmp_path, owner):
    _main(tmp_path, f"{owner}/scopes.py", RAW_PATHS)
    assert _find(tmp_path) == []


@pytest.mark.parametrize("place", ["core/paths.py", "session.py", "cli/main.py"])
def test_the_core_packages_and_the_roots_are_not_handlers(tmp_path, place):
    _main(tmp_path, place, RAW_PATHS)
    assert _find(tmp_path) == []


MAKES_PATHS = (
    "from toft.core.scoped_paths import OutsidePath, ScopedPath\n"
    "def f(folder):\n"
    "    ScopedPath(scope='a', folder=folder, writable=True)\n"
    "    OutsidePath('C:/x')\n"
)


def test_only_storage_makes_a_scoped_path(tmp_path):
    _main(tmp_path, "a/x.py", MAKES_PATHS)
    _main(tmp_path, "storage/x.py", MAKES_PATHS.replace("    OutsidePath('C:/x')\n", ""))
    found = _find(tmp_path)
    assert _where(found) == [
        "src/toft/a/x.py:3: makes a ScopedPath",
        "src/toft/a/x.py:4: makes an OutsidePath",
    ]
    assert all(v.rule is Rule.RAW_PATH for v in found)


MAKES_SCOPED = (
    "from toft.core import scoped_paths\n"
    "from toft.core.scoped_paths import ScopedPath\n"
    "def temp_scope(folder):\n"
    "    return ScopedPath(scope='a', folder=folder, writable=True)\n"
    "def other(folder):\n"  # 5
    "    return scoped_paths.ScopedPath(scope='a', folder=folder, writable=True)\n"
)


def test_outside_storage_only_values_temp_scope_makes_a_scoped_path(tmp_path):
    """A runtime has no storage to ask, so it scopes the temp scope storage made for its call
    in `toft.dispatch.values.temp_scope` (for `ticket_temp` and `files.staged_file`): the
    one place outside storage that makes a ScopedPath, in a core package, a root or the
    tenant module alike."""
    places = ["dispatch/values.py", "dispatch/calls.py", "core/x.py", "worker/__main__.py"]
    for place in [*places, "tenants/x.py", "storage/x.py"]:
        _main(tmp_path, place, MAKES_SCOPED)
    found = _find(tmp_path)
    assert sorted(_where(found)) == [
        "src/toft/core/x.py:4: makes a ScopedPath",
        "src/toft/core/x.py:6: makes a ScopedPath",
        "src/toft/dispatch/calls.py:4: makes a ScopedPath",
        "src/toft/dispatch/calls.py:6: makes a ScopedPath",
        "src/toft/dispatch/values.py:6: makes a ScopedPath",  # outside temp_scope
        "src/toft/tenants/x.py:4: makes a ScopedPath",
        "src/toft/tenants/x.py:6: makes a ScopedPath",
        "src/toft/worker/__main__.py:4: makes a ScopedPath",
        "src/toft/worker/__main__.py:6: makes a ScopedPath",
    ]
    assert {v.rule for v in found} == {Rule.SCOPED_PATH}
    assert all("temp_scope" in v.fix and "storage.path" in v.fix for v in found)


def test_a_second_maker_in_the_runtime_machinery_is_flagged(tmp_path):
    """values.temp_scope is the one maker outside storage: a job's answered path is made by
    storage's own code (`Handler.answer_value`), never by the runtime machinery."""
    answered = MAKES_SCOPED.replace("def other(folder):", "def _answered_path(folder):")
    _main(tmp_path, "dispatch/_ticketrun.py", answered)
    assert sorted(_where(_find(tmp_path))) == [
        "src/toft/dispatch/_ticketrun.py:4: makes a ScopedPath",
        "src/toft/dispatch/_ticketrun.py:6: makes a ScopedPath",
    ]
    assert {("src/toft/dispatch/values.py", "temp_scope")} == arch.SCOPED_PATH_MAKERS


CHANGES_ACCESS = (
    "class H:\n"  # 1
    "    def on_handle(self, request):\n"
    "        path = self.context.dispatch('storage.path', scope='a').value\n"
    "        path.writable = True\n"
    "        path.read_only = False\n"  # 5
    "        path.writable |= True\n"
    "        setattr(path, 'writable', True)\n"
    "        object.__setattr__(path, 'writable', True)\n"
    "        object.__delattr__(path, 'read_only')\n"
    "        del path.read_only\n"  # 10
    "        self.writable = True\n"
    "        object.__setattr__(self, 'kind', 'x')\n"
    "        setattr(request, 'note', 1)\n"
)
ACCESS_FOUND = [
    "4: changes a path's access (.writable = ...)",
    "5: changes a path's access (.read_only = ...)",
    "6: changes a path's access (.writable = ...)",
    "7: changes a path's access (setattr(..., 'writable'))",
    "8: changes a path's access (object.__setattr__)",
    "9: changes a path's access (object.__delattr__)",
    "10: changes a path's access (del .read_only)",
]


@pytest.mark.parametrize("place", ["a/handlers.py", "storage/scopes.py"])
def test_changing_a_paths_access_is_a_violation_even_in_storage(tmp_path, place):
    """What storage gave a path to do is fixed (ScopedPath refuses it at run time too): a
    module, storage included, never sets it after."""
    _main(tmp_path, place, CHANGES_ACCESS)
    _plugin(tmp_path, "p", "handlers.py", CHANGES_ACCESS)
    found = _find(tmp_path)
    assert _where(found) == [
        *(f"src/toft/{place}:{line}" for line in ACCESS_FOUND),
        *(f"plugins/p/src/toft_p/handlers.py:{line}" for line in ACCESS_FOUND),
    ]
    assert all(v.rule is Rule.PATH_ACCESS and "write=True" in v.fix for v in found)


def _outside_params(field: str, cls: str = "P") -> str:
    return (
        "from dataclasses import dataclass\n"
        "from toft.core.params import Params\n"
        "from toft.core.scoped_paths import OutsidePath\n"
        "@dataclass(frozen=True, kw_only=True)\n"
        f"class {cls}(Params):\n"
        f"    {field}: OutsidePath | None = None\n"
    )


LISTED = [
    ("storage", "CopyInParams", "source"),
    ("files", "FileSource", "outside"),
    ("vault", "ExportParams", "path"),
    ("vault", "ImportParams", "path"),
    ("backup", "BackupConfig", "dir"),
    ("db", "FileParams", "database"),
    ("query", "SaveParams", "file"),
    ("docs", "AddParams", "file"),
    ("docs", "SaveParams", "file"),
    ("docs", "LibraryAddParams", "file"),
    ("docs", "LibraryLookParams", "path"),
    ("docs", "LibraryPutBackParams", "path"),
    ("inbox", "CaptureParams", "file"),
    ("parcel", "ExportParams", "to"),
    ("parcel", "FileParams", "file"),
    ("parcel", "HalfParams", "folder"),
    ("schedule", "ImportParams", "file"),
    ("toolkit", "Given", "outside"),
    ("toolkit", "VerifyParams", "zip"),
]


def test_the_list_names_each_params_class_by_its_module():
    listed = [(o, c, f) for o, classes in arch.OUTSIDE_FIELDS.items() for c, fs in classes.items()
              for f in fs]  # fmt: skip
    assert sorted(listed) == sorted(LISTED)


@pytest.mark.parametrize(("owner", "cls", "field"), LISTED)
def test_the_listed_params_classes_take_an_outside_path(tmp_path, owner, cls, field):
    _plugin(tmp_path, owner, "handlers.py", _outside_params(field, cls))
    _main(tmp_path, f"{owner}/handlers.py", _outside_params(field, cls))
    assert _find(tmp_path) == []


@pytest.mark.parametrize(
    ("owner", "cls", "field"),
    [("a", "CopyInParams", "source"), ("storage", "CopyInParams", "target"),
     ("storage", "MarkParams", "source"), ("files", "OtherParams", "outside")],
)  # fmt: skip
def test_no_other_params_class_takes_an_outside_path(tmp_path, owner, cls, field):
    """The review: listing fields by module let any params class in storage take a `source`."""
    _main(tmp_path, f"{owner}/handlers.py", _outside_params(field, cls))
    found = _find(tmp_path)
    assert _where(found) == [
        f"src/toft/{owner}/handlers.py:6: takes `{cls}.{field}` as an OutsidePath"
    ]
    assert found[0].rule is Rule.OUTSIDE_PATH and "storage.copy_in" in found[0].fix


def test_an_outside_path_param_is_used_as_one(tmp_path):
    text = _outside_params("outside") + (
        "class H:\n"
        "    def on_handle(self, request):\n"
        "        p = request.params\n"
        "        p.outside.read_bytes()\n"
        "        open(p.outside.os_path_to_read(), 'rb').close()\n"
        "        open(p.other).close()\n"
    )
    _plugin(tmp_path, "files", "handlers.py", text.replace("class P(", "class FileSource("))
    assert _where(_find(tmp_path)) == [
        "plugins/files/src/toft_files/handlers.py:12: opens a file or folder from a value it "
        "did not get as a ScopedPath (open)"
    ]


# -- paths: the two OS forms, what each call may be given, and the review's probes ----------

PROBE_HEAD = (
    "import os, io, shutil, builtins, functools, subprocess, sqlite3, gzip, tarfile, zipfile\n"
    "from pathlib import Path as P, PurePath\n"
    "from toft.core.scoped_paths import ScopedPath\n"
)  # 3 lines: a case's first line is line 4


def _probe(tmp_path: Path, body: str) -> list[str]:
    """`<line>: <what>` of each path finding in a plugin file holding PROBE_HEAD + `body`."""
    _plugin(tmp_path, "p", "handlers.py", PROBE_HEAD + body)
    found = [v for v in _find(tmp_path) if v.rule in (Rule.RAW_PATH, Rule.OUTSIDE_PATH)]
    return [f"{v.line}: {v.what}" for v in found]


OPENS = "opens a file or folder from a value it did not get as a ScopedPath"
TENANT_FOLDERS = "reads the tenant's own folders"
READ_FORM = "    q = ctx.dispatch('storage.path', scope='mine', relative='x').value\n"
CAUGHT = {
    # the review's probes (probe_checker.py, probe.py, ro.py): each passed unseen
    "open, a read form, mode w": (
        "def f(ctx):\n" + READ_FORM + "    open(q.os_path_to_read(), 'w').write('sneaked')\n",
        ["6: writes with open through a read form (os_path_to_read)"],
    ),
    "os.remove, a read form": (
        "def f(ctx):\n" + READ_FORM + "    os.remove(q.os_path_to_read())\n",
        ["6: writes with os.remove through a read form (os_path_to_read)"],
    ),
    "shutil.rmtree, a read form": (
        "def f(ctx):\n" + READ_FORM + "    shutil.rmtree(q.os_path_to_read())\n",
        ["6: writes with shutil.rmtree through a read form (os_path_to_read)"],
    ),
    "shutil.copy into a read form": (
        "def f(ctx):\n" + READ_FORM + "    shutil.copy(q.os_path_to_read(), q.os_path_to_read())\n",
        ["6: writes with shutil.copy through a read form (os_path_to_read)"],
    ),
    "os.makedirs below a read form": (
        "def f(ctx):\n" + READ_FORM + "    os.makedirs(q.os_path_to_read() / 'a', exist_ok=True)\n",
        [f"6: {OPENS} (os.makedirs)"],
    ),
    "a folder above a write form, by method": (
        "def f(ctx):\n" + READ_FORM + "    (q.os_path_to_write().parent / 'x').open('w')\n",
        [f"6: {OPENS} (.open)"],
    ),
    "a ScopedPath itself, given to a call": (
        "def f(src: ScopedPath):\n    os.remove(src)\n",
        ["5: gives os.remove a ScopedPath, not one of its OS forms"],
    ),
    "a read form, its mode given by keyword": (
        "def f(ctx):\n" + READ_FORM + "    open(file=q.os_path_to_read(), mode='a')\n",
        ["6: writes with open through a read form (os_path_to_read)"],
    ),
    "builtins.open": (
        "def f(root):\n    builtins.open(root + '/x', 'w').write('y')\n",
        [f"5: {OPENS} (builtins.open)"],
    ),
    "io.FileIO": (
        "def f(root):\n    io.FileIO(root + '/x', 'w').write(b'y')\n",
        [f"5: {OPENS} (io.FileIO)"],
    ),
    "os.utime": (
        "def f(root):\n    os.utime(root + '/x')\n",
        [f"5: {OPENS} (os.utime)"],
    ),
    "sqlite3.connect": (
        "def f(root):\n    sqlite3.connect(root + '/x.sqlite').execute('create table t(a)')\n",
        [f"5: {OPENS} (sqlite3.connect)"],
    ),
    "sqlite3.connect, a read form's read-only URI not taken as a URI": (
        "from toft.core.catalog import read_only_uri\n"
        "def f(ctx):\n"
        + READ_FORM.replace("    q", "    r")
        + "    sqlite3.connect(read_only_uri(r.os_path_to_read()))\n"
        "    sqlite3.connect(read_only_uri(r.os_path_to_read()), uri=False)\n"
        "    sqlite3.connect(read_only_uri(P('x.sqlite')), uri=True)\n",
        [
            "7: writes with sqlite3.connect through a read form (os_path_to_read)",
            "8: writes with sqlite3.connect through a read form (os_path_to_read)",
            "9: builds a path with Path(...)",
            f"9: {OPENS} (sqlite3.connect)",
        ],
    ),
    "shutil's archives": (
        "def f():\n    shutil.make_archive(P('a'), 'zip')\n    shutil.unpack_archive('a', 'b')\n",
        [
            "5: builds a path with Path(...)",
            f"5: {OPENS} (shutil.make_archive)",
            f"6: {OPENS} (shutil.unpack_archive)",
        ],
    ),
    "subprocess": (
        "def f(root):\n"
        "    subprocess.run(['cmd', '/c', 'del', root + '/x'])\n"
        "    os.system(f'del {root}')\n",
        [
            "5: runs a process with a value that is not a write form (subprocess.run)",
            "6: runs a process with a value that is not a write form (os.system)",
        ],
    ),
    "Path imported as P": (
        "def f(root):\n    P(root, 'x').open('w').write('y')\n",
        [
            "5: builds a path with Path(...)",
            f"5: {OPENS} (.open)",
        ],
    ),
    "pathlib imported as pl": (
        "import pathlib as pl\ndef f(s):\n    pl.Path(s).write_text('x')\n",
        [
            "6: builds a path with pathlib.Path(...)",
            f"6: {OPENS} (.write_text)",
        ],
    ),
    "a str | ScopedPath annotation": (
        "def helper(p: str | ScopedPath) -> None:\n    open(p, 'w').write('y')\n",
        [f"5: {OPENS} (open)"],
    ),
    "a ScopedPath | str annotation, as text": (
        "def helper(p: 'ScopedPath | str') -> None:\n    p.unlink()\n",
        [f"5: {OPENS} (.unlink)"],
    ),
    "a tenant bound to a name": (
        "def f(self):\n"
        "    t = self.context.tenant\n"
        "    (t.files_root / 'x').open('w').write('y')\n"
        "    t.files_root.rename('elsewhere')\n",
        [
            f"6: {OPENS} (.open)",
            f"6: {TENANT_FOLDERS} (files_root)",
            f"7: {OPENS} (.rename)",
            f"7: {TENANT_FOLDERS} (files_root)",
        ],
    ),
    "a tenant's folders, only read": (
        "def f(self, ctx: TenantContext):\n"
        "    return self.context.tenant.temp, self.context.tenant.catalog_path, ctx.root\n",
        [
            f"5: {TENANT_FOLDERS} (catalog_path)",
            f"5: {TENANT_FOLDERS} (root)",
            f"5: {TENANT_FOLDERS} (temp)",
        ],
    ),
    "what a tenant's folder lists": (
        "def f(self):\n"
        "    t = self.context.tenant\n"
        "    for x in t.files_root.glob('*'):\n"
        "        x.open('w')\n",
        [
            f"6: {OPENS} (.glob)",
            f"6: {TENANT_FOLDERS} (files_root)",
            f"7: {OPENS} (.open)",
        ],
    ),
    "functools.partial(open)": (
        "def f(root):\n    functools.partial(open, root + '/x', 'w')().write('y')\n",
        [
            "5: gives functools.partial a path written as text",
            "5: passes open on as a value, which opens what it is later given",
        ],
    ),
    "map(os.remove) and shutil.copyfileobj(open)": (
        "def f(paths, d):\n    list(map(os.remove, paths))\n    shutil.copyfileobj(open, d)\n",
        [
            "5: passes os.remove on as a value, which opens what it is later given",
            "6: passes open on as a value, which opens what it is later given",
        ],
    ),
    "getattr(os, 'remove')": (
        "def f(root):\n    getattr(os, 'remove')(root + '/x')\n",
        ["5: reaches os.remove through getattr"],
    ),
    "exec": (
        "def f(root):\n    exec(\"open(root + '/x', 'w').write('y')\")\n",
        ["5: runs code from text (exec), which the checker can't read"],
    ),
    "a library given a path as text": (
        "import pyarrow.parquet as pq\n"
        "from pandas import read_csv\n"
        "def f(root, table):\n"
        "    pq.read_table('/etc/x')\n"
        "    pq.write_table(table, f'{root}/x.parquet')\n"
        "    pq.write_table(table, where=root + '\\\\x.parquet')\n"
        "    read_csv('C:/Users/x.csv')\n"
        "    os.path.exists(root + '/' + 'x')\n",
        [
            "7: gives pyarrow.parquet.read_table a path written as text",
            "8: gives pyarrow.parquet.write_table a path written as text",
            "9: gives pyarrow.parquet.write_table a path written as text",
            "10: gives pandas.read_csv a path written as text",
            "11: gives os.path.exists a path written as text",
        ],
    ),
    "a catalog at a path": (
        "from toft.core.catalog import Catalog\n"
        "def f(self, src: ScopedPath):\n"
        "    Catalog(self.context.tenant.catalog_path('other')).open()\n"
        "    NotesCatalog(path=P('x.sqlite'))\n"
        "    NotesCatalog(src)\n",
        [
            "6: opens a catalog at a path it did not get as a ScopedPath (Catalog)",
            f"6: {TENANT_FOLDERS} (catalog_path)",
            "7: builds a path with Path(...)",
            "7: opens a catalog at a path it did not get as a ScopedPath (NotesCatalog)",
            "8: opens a catalog at a path it did not get as a ScopedPath (NotesCatalog)",
        ],
    ),
    "the core's own move, whatever it is called here": (
        "from toft.core import scoped_paths\n"
        "from toft.core.scoped_paths import move_new_file\n"
        "from toft.core.scoped_paths import move_new_file as moved\n"
        "def f(src: ScopedPath, root: str):\n"
        "    move_new_file(root, src.os_path_to_write())\n"
        "    scoped_paths.move_new_file(source=src.os_path_to_read(), to=src)\n"
        "    moved(src.os_path_to_write(), src.os_path_to_write())\n",
        [
            f"8: {OPENS} (toft.core.scoped_paths.move_new_file)",
            "9: gives toft.core.scoped_paths.move_new_file a ScopedPath, not one of its OS forms",
            "9: writes with toft.core.scoped_paths.move_new_file through a read form "
            "(os_path_to_read)",
        ],
    ),
    "an unannotated helper with no caller here": (
        "def tidy(target):\n    target.unlink()\n    open(target, 'w')\n",
        [
            f"5: {OPENS} (.unlink); annotate `target` as a ScopedPath if it is one",
            f"6: {OPENS} (open); annotate `target` as a ScopedPath if it is one",
        ],
    ),
    "an unannotated helper given a raw path": (
        "def tidy(target):\n"
        "    target.unlink()\n"
        "def f(src: ScopedPath, root):\n"
        "    tidy(src)\n"
        "    tidy(P(root))\n",
        [
            f"5: {OPENS} (.unlink); annotate `target` as a ScopedPath if it is one",
            "8: builds a path with Path(...)",
        ],
    ),
    "a raw path given by keyword": (
        "def f(root):\n    open(file=root + 'x')\n    tarfile.open(name=root + 'x', mode='w')\n",
        [
            f"5: {OPENS} (open)",
            f"6: {OPENS} (tarfile.open)",
        ],
    ),
}


@pytest.mark.parametrize(("body", "expected"), CAUGHT.values(), ids=CAUGHT.keys())
def test_each_way_around_a_scoped_path_is_a_violation(tmp_path, body, expected):
    found = _probe(tmp_path, body)
    assert found == expected
    assert all("storage.path" in v.fix for v in _find(tmp_path))


PASSES = {
    "each form where it may go": (
        "def f(ctx):\n"
        "    r = ctx.dispatch('storage.path', scope='notes', relative='a.csv').value\n"
        "    w = ctx.dispatch('storage.path', scope='mine', relative='b', write=True).value\n"
        "    open(r.os_path_to_read()).read()\n"
        "    open(r.os_path_to_read(), 'rb').close()\n"
        "    os.listdir(r.parent.os_path_to_read())\n"
        "    zipfile.ZipFile(r.os_path_to_read()).close()\n"
        "    tarfile.open(r.os_path_to_read(), 'r:gz')\n"
        "    r.os_path_to_read().read_text()\n"
        "    open(w.os_path_to_write(), 'w').write('x')\n"
        "    os.remove(w.os_path_to_write())\n"
        "    shutil.copy(r.os_path_to_read(), w.os_path_to_write())\n"
        "    w.os_path_to_write().write_text('x')\n"
        "    target = w.os_path_to_write()\n"
        "    with open(target, 'wb') as fh:\n"
        "        fh.write(b'x')\n"
    ),
    "the forms, given to the calls the review added": (
        "def f(ctx):\n"
        "    r = ctx.dispatch('storage.path', scope='notes', relative='a.zip').value\n"
        "    w = ctx.dispatch('storage.path', scope='mine', relative='b', write=True).value\n"
        "    builtins.open(w.os_path_to_write(), 'w').close()\n"
        "    io.FileIO(r.os_path_to_read()).close()\n"
        "    os.utime(w.os_path_to_write())\n"
        "    sqlite3.connect(w.os_path_to_write())\n"
        "    shutil.make_archive(w.os_path_to_write(), 'zip', root_dir=r.os_path_to_read())\n"
        "    shutil.unpack_archive(r.os_path_to_read(), w.os_path_to_write())\n"
        "    subprocess.run(['tool', '--out', w.os_path_to_write()], check=True)\n"
    ),
    "a ScopedPath in each kind of annotation": (
        "def f(a: ScopedPath | None, b: 'ScopedPath', c: Optional[ScopedPath],\n"
        "      d: list[ScopedPath], e: Annotated[ScopedPath, 'x'], g: 'Union[None, ScopedPath]'):\n"
        "    a.unlink(), b.unlink(), c.unlink(), e.unlink(), g.unlink()\n"
        "    for x in d:\n"
        "        x.unlink()\n"
    ),
    "a tenant's name and level, and its catalog through the class": (
        "def f(self):\n"
        "    t = self.context.tenant\n"
        "    t.name, t.read_only, self.context.tenant.environment\n"
        "    NotesCatalog.for_tenant(t)\n"
    ),
    "a catalog of its own, a catalog in a scope, and text that is no path": (
        "import re, logging, requests\n"
        "from toft.core.catalog import Catalog\n"
        "def f(self, w: ScopedPath, host, n, name):\n"
        "    NotesCatalog.for_tenant(self.context.tenant)\n"
        "    Catalog(w.os_path_to_write())\n"
        "    Catalog(path=w.os_path_to_read())\n"
        "    requests.get(f'https://{host}/api/x')\n"
        "    requests.get('/api/x')\n"
        "    re.compile('/api/(\\\\d+)')\n"
        "    logging.info(f'{n}/{n} rows')\n"
        "    'a/b'.replace('/', '_'), name.split('/')\n"
        "    str(PurePath(name))\n"
    ),
    "an unannotated helper every caller here gives a scoped path": (
        "def tidy(target, keep=None):\n"
        "    target.unlink()\n"
        "class H:\n"
        "    def clean(self, folder):\n"
        "        for child in folder.iterdir():\n"
        "            tidy(child)\n"
        "    def on_handle(self, src: ScopedPath):\n"
        "        tidy(src / 'a', keep=1)\n"
        "        tidy(target=src)\n"
        "        self.clean(src.parent)\n"
    ),
    # the review's probe2.py: each was a finding
    "a read form given by keyword": (
        "def f(p: ScopedPath) -> None:\n"
        "    tarfile.open(name=p.os_path_to_read())\n"
        "    open(file=p.os_path_to_read(), mode='rb').close()\n"
        "    zipfile.ZipFile(file=p.os_path_to_read()).close()\n"
    ),
    "an SQLite file read through its read form, opened read-only (mode=ro)": (
        "from toft.core.catalog import read_only_uri\n"
        "def f(src: ScopedPath) -> None:\n"
        "    sqlite3.connect(read_only_uri(src.os_path_to_read()), uri=True).close()\n"
        "    sqlite3.connect(database=read_only_uri(src.os_path_to_read()), uri=True)\n"
    ),
    "a file the files plugin's reading.opened opened, given to a library": (
        "from toft_files.reading import opened\n"
        "def f(item) -> None:\n"
        "    with opened(item, 'X') as fh:\n"
        "        zipfile.ZipFile(fh).namelist()\n"
        "    with contextlib.ExitStack() as stack:\n"
        "        raw = stack.enter_context(opened(item, 'X'))\n"
        "        zipfile.ZipFile(raw).namelist()\n"
    ),
    "an open file a function is given, and one in memory": (
        "from typing import IO, BinaryIO\n"
        "class Writer:\n"
        "    def __init__(self, sink: IO[bytes], other: BinaryIO | None) -> None:\n"
        "        self.z = zipfile.ZipFile(sink, 'w')\n"
        "        tarfile.open(fileobj=other)\n"
        "def f() -> None:\n"
        "    made = io.BytesIO()\n"
        "    zipfile.ZipFile(made, 'w').close()\n"
        "    bounded: IO[bytes] = Bounded(made)\n"
        "    zipfile.ZipFile(bounded).close()\n"
        "    gzip.GzipFile(fileobj=bounded).read()\n"
    ),
    "a library's open file named in an annotation": (
        "def f(z: zipfile.ZipFile, t: tarfile.TarFile | None = None) -> zipfile.ZipFile:\n"
        "    kept: list[tarfile.TarFile] = [t]\n"
        "    return z\n"
    ),
    "a file a ScopedPath opened, given to a library": (
        "def f(src: ScopedPath) -> None:\n"
        "    with src.open('rb') as fh:\n"
        "        gzip.open(fh).read()\n"
        "        zipfile.ZipFile(fh).namelist()\n"
        "        tarfile.open(fileobj=fh)\n"
        "    out = src.open('wb')\n"
        "    zipfile.ZipFile(out, 'w').close()\n"
        "    with open(src.os_path_to_write(), 'wb') as raw, gzip.open(raw, 'wb') as packed:\n"
        "        packed.write(b'x')\n"
    ),
}


@pytest.mark.parametrize("body", PASSES.values(), ids=PASSES.keys())
def test_a_handler_using_the_forms_as_they_are_meant_passes(tmp_path, body):
    assert _probe(tmp_path, body) == []


def test_a_path_finding_is_reported_under_its_own_rule(tmp_path):
    """The review: main() counted every finding as an import-boundary violation."""
    _main(tmp_path, "a/handlers.py", "def f(root):\n    open(root + '/x')\n")
    _main(tmp_path, "b/handlers.py", "from toft.a import x\n")
    result = _run(str(tmp_path))
    assert result.returncode == 1
    assert "import-boundary" not in result.stderr
    assert (
        "2 violations: 1 raw path, 1 cross-module import; the rules: AGENTS.md, Import "
        "boundary; src/toft/core/README.md, Paths"
    ) in result.stderr


LIMITS = {
    # the review's cases the checker can't see; the core README, Paths, lists each
    "an annotation that lies": "def f(root):\n    x: ScopedPath = root + 'x'\n    x.unlink()\n",
    "a `str` param handed to a library": (
        "import pyarrow.parquet as pq\n"
        "def on_handle(self, request):\n"
        "    pq.write_table(None, request.params.target)\n"
    ),
    "an attribute named like a path field": (
        "from dataclasses import dataclass\n"
        "@dataclass\n"
        "class Q:\n"
        "    target: ScopedPath\n"
        "class Other:\n"
        "    target = None\n"
        "def f():\n"
        "    Other.target.unlink()\n"
    ),
    "a method of an object a library made": (
        "import pandas as pd\ndef f(frame, root):\n    frame.to_csv(root + '/x.csv')\n"
    ),
}


@pytest.mark.parametrize("limit", LIMITS)
def test_what_the_checker_can_t_see_is_written_down(tmp_path, limit):
    """Each passes unseen, and the core README says so. If the checker learns to see one,
    move it to CAUGHT and take it out of the README's list."""
    assert _probe(tmp_path, LIMITS[limit]) == []
    readme = (ROOT / "src/toft/core/README.md").read_text(encoding="utf-8")
    assert limit in readme
