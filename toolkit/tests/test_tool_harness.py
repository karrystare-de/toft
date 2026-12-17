"""The shared test harness: the fakes in tool_harness.py, and the shared checks a kit's own
tests import (tool_checks.py, sql_checks.py)."""

from __future__ import annotations

import textwrap
import types
from pathlib import Path

from kit_samples import write_sample_toolkit
from tool_harness import FakeConnection, Recorder

TESTS_DIR = Path(__file__).resolve().parent

SAMPLE_TEST = '''\
"""The sample tool's tests: the shared DB-API checks."""

from __future__ import annotations

from sql_checks import (  # noqa: F401 (pytest collects the shared checks here)
    driver_kwargs,
    test_denied_probe_is_not_visible,
    test_missing_and_placeholder_settings_exit_2,
    test_missing_driver_exit_4,
    test_ok_with_all_probes,
    test_rules,
    test_secret_scrubbed_from_driver_errors,
    tool_fixtures,
)
from tool_checks import SECRET, steps
from tool_harness import load_script, run_json

SPEC = {
    "env": {"DEMO_HOST": "db", "DEMO_USER": "u", "DEMO_PASSWORD": SECRET},
    "module": "demodb",
    "rules": [
        ('password authentication failed for user "u"', "AUTH_FAILED", 3),
        ("database app does not exist", "UNKNOWN_DATABASE", 2),
    ],
    "probe": ("demo_grants", "permission denied for table demo_grants"),
}
tool, rule = tool_fixtures("demo", SPEC)


def test_connect_gets_the_settings(tool):
    _, module, spec = tool
    (_, kwargs) = driver_kwargs(module, spec["env"])
    assert kwargs == {"host": "db", "port": 5432, "user": "u", "password": SECRET}


def test_steps_name_the_user(tool):
    _, module, spec = tool
    from tool_harness import Recorder

    _, data = run_json(module, spec["env"], Recorder())
    assert steps(data)["settings"] == "u @ db"
'''


def test_fake_connection_closes():
    conn = FakeConnection()
    conn.close()
    assert conn.closed


def test_recorder_is_a_namespace_not_a_module():
    assert isinstance(Recorder(), types.SimpleNamespace)


def test_a_kits_own_tests_run_the_shared_sql_checks(pytester):
    """What a DB-API tool's tests/test_<name>.py does: import the shared checks and give them
    its spec. Runs in its own process, so pointing the harness at the sample changes nothing
    here."""
    toolkit = write_sample_toolkit(pytester.path / "toolkit")
    tests = toolkit / "tools" / "demo" / "tests"
    (tests / "test_demo.py").write_text(SAMPLE_TEST, encoding="utf-8", newline="\n")
    pytester.makeconftest(
        f"""
        import tool_harness
        tool_harness.TOOLS_DIR = tool_harness.Path({str(toolkit / "tools")!r})
        """
    )
    pytester.makeini(
        textwrap.dedent(
            f"""
            [pytest]
            pythonpath = {TESTS_DIR.as_posix()}
            addopts = --import-mode=importlib -p no:cacheprovider
            """
        )
    )
    result = pytester.runpytest_subprocess(str(tests), "-q", "-n0")
    result.assert_outcomes(passed=9)
