"""The planner with the real vault: a runtime call's profile field is resolved and its secret
answered while planning, under the environment rule (ticket 19, criteria 5 and 6), and the
secret reaches only the runtime, from its ticket."""

from __future__ import annotations

import json

import pytest

from toft.dispatch import _inline
from toft.testing import MemorySecrets, add_profile

from .conftest import SECRET, failed, ok, run_rows, session


def test_a_profile_field_is_planned_with_the_real_vaults_answers():
    with session() as s:
        add_profile(
            s, "erp", "echo", secret=SECRET, settings={"host": "db1"}, connector={"retries": 2}
        )
        # the runtime gets the secret from its ticket; the report and every run never
        res = s.dispatch("echo.secret", profile="erp")
        assert ok(res) == {"length": len(SECRET)}
        assert SECRET not in json.dumps(res.to_dict(), default=str) + repr(res)
        rows = run_rows(s)
        assert '"vault.resolve"' in rows and '"vault.secret"' in rows  # asked while planning
        assert SECRET not in rows


def test_a_profile_without_a_secret_is_planned_with_a_none_answer():
    with session() as s:
        add_profile(s, "plain", "echo")
        e = failed(s.dispatch("echo.secret", profile="plain"), "NO_SECRET")
        assert "toft vault edit plain --secret -" in e.hint  # the runtime got {"secret": None}


@pytest.mark.parametrize("environment", [None, "dev"])
def test_wrong_environment_refused_at_plan_time(environment, monkeypatch):
    started: list[object] = []
    monkeypatch.setattr(_inline, "TicketRun", lambda *a, **k: started.append(a))
    secrets = MemorySecrets()
    with session(secrets=secrets) as admin:
        add_profile(admin, "erp", "echo", secret=SECRET, environment="prod")
    with session(environment=environment, secrets=secrets) as s:
        res = s.dispatch("echo.secret", profile="erp")
        e = failed(res, "PROFILE_WRONG_ENVIRONMENT")
        assert "--environment prod" in e.hint
        assert started == []  # refused while planning: no runtime ran
        assert SECRET not in json.dumps(res.to_dict(), default=str) + run_rows(s)


def test_right_environment_runs_the_call():
    secrets = MemorySecrets()
    with session(secrets=secrets) as admin:
        add_profile(admin, "erp", "echo", secret=SECRET, environment="prod")
    with session(environment="prod", secrets=secrets) as s:
        assert ok(s.dispatch("echo.secret", profile="erp")) == {"length": len(SECRET)}
