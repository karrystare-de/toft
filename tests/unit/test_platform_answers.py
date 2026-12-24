"""Python's `platform` asks Windows' WMI, and in Python 3.12 that can take the process down
(`toft/__init__.py`): with toft in the process it never does, whoever imported it first, and its
answers stay what they were, as a runtime is built for the system they name.

Each test asks in a new process: `platform` keeps its first answers."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="only Windows has WMI")

# every question to WMI is counted, and gets no answer
COUNTED = """
import _wmi, json, sys
asked = []
def exec_query(query):
    asked.append(query)
    raise OSError(258, "it gave up waiting")
_wmi.exec_query = exec_query
"""
# who asks: a backup, a runtime's definition, the vault's keyring, and any package that likes to
CALLERS = """
import pathlib, platform
from toft.core import level_backup
from toft.storage import envdef
level_backup._origin(pathlib.Path("D:/acme"))
envdef.this_system()
import keyring
from keyring.util import platform_
platform_.data_root()
platform.uname().processor, platform.win32_ver(), platform.platform()
"""
ANSWERS = """
import json, platform
said = [*platform.uname(), platform.uname().processor, *platform.win32_ver(), platform.platform()]
print(json.dumps(said))
"""


def in_new_process(code: str) -> Any:
    """What `code`, run by itself, printed last."""
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


@pytest.mark.parametrize(
    "first",
    [
        pytest.param("import toft", id="toft"),
        pytest.param("import platform; import toft", id="platform"),
        pytest.param("import ipykernel.kernelapp; import toft", id="a kernel"),
        pytest.param("import pyarrow; import toft.console.server", id="a console"),
    ],
)
def test_no_caller_asks_wmi_whoever_was_imported_first(first: str):
    said = in_new_process(f"{COUNTED}\n{first}\n{CALLERS}\nprint(json.dumps(asked))")
    assert said == []


@pytest.mark.parametrize(
    "starts",
    [
        pytest.param('runpy.run_module("toft.worker", run_name="__main__")', id="a worker"),
        pytest.param("import toft.cli; toft.cli.main()", id="a command"),
    ],
)
def test_a_program_of_toft_asks_no_wmi(starts: str):
    code = f"""{COUNTED}
import platform, runpy
sys.argv = ["toft", "--help"]
try:
    {starts}
except SystemExit as ended:
    assert not ended.code
platform.uname().processor
print()
print(json.dumps(asked))
"""
    assert in_new_process(code) == []


def test_the_system_is_the_one_that_wmi_names():
    """Else every runtime there is would be another system's."""
    system = "from toft.storage import envdef\nprint(json.dumps(envdef.this_system()))"
    assert in_new_process(f"import toft\n{ANSWERS}") == asked_of_wmi(ANSWERS)
    with_wmi = "import platform\nask = platform._wmi_query\nimport toft\nplatform._wmi_query = ask"
    assert in_new_process(f"import json\n{system}") == asked_of_wmi(
        f"import json\n{with_wmi}\n{system}"
    )


def asked_of_wmi(code: str) -> Any:
    """What `code` prints with `platform` as Python has it. The process that asks may end by the
    very fault this is about: then another one does."""
    for _ in range(4):
        try:
            return in_new_process(code)
        except AssertionError:
            pass
    return in_new_process(code)
