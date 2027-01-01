"""How the test suite is set up: its markers, the `TOFT_HOME` every test gets, and the local
servers that look no name up."""

from __future__ import annotations

import os
import socket
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
MARKERS = ("integration", "e2e", "oracle", "postgres", "sftp", "uv")


@pytest.fixture
def suite(pytester: pytest.Pytester) -> pytest.Pytester:
    """An empty suite that uses toft's own pytest settings."""
    pytester.makepyprojecttoml((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return pytester


def test_the_declared_markers_are_accepted(suite):
    marked = "\n".join(f"@pytest.mark.{m}\ndef test_{m}():\n    pass\n" for m in MARKERS)
    suite.makepyfile(test_marked=f"import pytest\n\n{marked}")

    result = suite.runpytest_inprocess("-p", "no:xdist", "test_marked.py")

    result.assert_outcomes(passed=len(MARKERS))


def test_an_unknown_marker_fails_the_run(suite):
    suite.makepyfile(
        test_typo="import pytest\n\n@pytest.mark.intgration\ndef test_x():\n    pass\n"
    )

    result = suite.runpytest_inprocess("-p", "no:xdist", "test_typo.py")

    assert result.ret == pytest.ExitCode.INTERRUPTED
    result.stdout.fnmatch_lines(["*'intgration' not found in `markers` configuration option*"])


def test_a_test_gets_a_toft_home_under_its_own_tmp_path(tmp_path):
    assert Path(os.environ["TOFT_HOME"]).is_relative_to(tmp_path)


def test_a_test_s_own_http_server_looks_no_name_up(monkeypatch):
    """Looking 127.0.0.1's name up takes 35 seconds on CI's macOS runners."""

    def refuse(name: str = "") -> str:
        raise AssertionError(f"looked up the name of {name}")

    monkeypatch.setattr(socket, "getfqdn", refuse)
    with HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as server:
        assert (server.server_name, server.server_port) == server.server_address
        assert server.server_port > 0


def test_two_tests_never_share_a_toft_home(suite, monkeypatch):
    suite.makeconftest((ROOT / "conftest.py").read_text(encoding="utf-8"))
    monkeypatch.setenv("TOFT_TENANT", "acme")
    report = (
        "import os\n\n"
        "def test_{n}(tmp_path):\n"
        "    print('|'.join(['HOME', os.environ['TOFT_HOME'], str(tmp_path),"
        " str(os.environ.get('TOFT_TENANT'))]))\n"
    )
    suite.makepyfile(test_homes=report.format(n="a") + "\n\n" + report.format(n="b"))

    result = suite.runpytest_inprocess("-p", "no:xdist", "-s", "test_homes.py")

    result.assert_outcomes(passed=2)
    # pytest's progress characters share the line, so the report starts mid-line
    seen = [line.partition("HOME|")[2].split("|") for line in result.outlines if "HOME|" in line]
    assert len(seen) == 2 and seen[0][0] != seen[1][0]
    for home, tmp, tenant in seen:
        assert Path(home).is_relative_to(Path(tmp))
        assert tenant == "None"


SESSIONS = """
import pytest

import toft
from toft.session import Session
from toft.testing import make_tenants


@pytest.fixture(autouse=True)
def acme():
    make_tenants("acme")


def test_closes_it():
    Session("acme").close()


def test_opens_the_process_s_current_one():
    toft.init(tenant="acme")  # which each test's setup closes after it


def test_leaves_two():
    test_leaves_two.kept = [Session("acme"), Session("acme")]


def test_after_it():
    pass
"""


def test_a_test_that_leaves_a_session_open_fails_itself(suite):
    """Another one failed in its place, where the two ran in one process."""
    suite.makeconftest((ROOT / "conftest.py").read_text(encoding="utf-8"))
    suite.makepyfile(test_open=SESSIONS)

    result = suite.runpytest_subprocess("-p", "no:xdist")  # else this test's own setup hears it

    result.assert_outcomes(passed=4, errors=1)
    result.stdout.fnmatch_lines(["*this test leaves 2 of its sessions open*"])


DOCTOR = """
import pytest

from toft.contracts import Issue
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome


@pytest.mark.parametrize("hint", {hints})
def test_a_doctor(hint):
    class Doctor(Handler):
        \"\"\"Look.\"\"\"

        name, params_cls, safety_tier, module = "mine.doctor", Params, "S0", "mine"
        needs_tenant = False

        def on_handle(self, request):
            return Outcome(warnings=(Issue("X", "it is wrong", hint),))

    dispatcher = Dispatcher(None, {{}}, NullRunStore())
    dispatcher.register(ModuleSpec("mine", ModuleConfig, (Doctor,)))
    assert dispatcher.dispatch("mine.doctor").ok
"""


def test_a_doctor_s_fix_that_the_console_can_t_open_fails_the_doctor_s_own_test(suite):
    good = [
        "Trash it: toft storage trash raw. Or run any toft command again, and toft makes it.",
        "Save it again: toft query save years --engine sqlite --file FILE",
    ]
    bad = [
        "Trash it: toft storage trush raw",  # no such operation
        "Trash it: toft storage trash raw --all",  # no such flag
        "See it (toft docs show). Then trash it: toft storage trash",  # of what?
    ]
    suite.makeconftest((ROOT / "conftest.py").read_text(encoding="utf-8"))
    suite.makepyfile(test_good=DOCTOR.format(hints=good), test_bad=DOCTOR.format(hints=bad))

    result = suite.runpytest_subprocess("-p", "no:xdist")  # else this test's own setup hears it

    result.assert_outcomes(passed=len(good + bad), errors=len(bad))
    result.stdout.fnmatch_lines(["*the console can't open these commands*trush raw*"])
