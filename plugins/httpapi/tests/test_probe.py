"""httpapi.probe, what `toft vault test NAME` reaches for a profile on http: one GET to its
base_url, no redirect followed, and what each answer says."""

from __future__ import annotations

import pytest

from toft.dispatch.http import Failure
from toft.testing import failed, ok, plan_of
from toft.testing import http_answer as answer
from toft.testing import http_broken as broken

from .conftest import SECRET, add_http


def test_vault_test_reaches_the_probe(s, server, crm):
    server.on("/base", answer({"hello": "hunter2"}, server="nginx"))
    for res in (s.dispatch("vault.test", name=crm), s.dispatch("httpapi.probe", profile=crm)):
        report = ok(res).report
        assert {k: report[k] for k in ("platform", "ok", "server", "tls", "login", "status")} == {
            "platform": "http", "ok": True, "server": "api.test", "tls": True, "login": "bearer",
            "status": 200,
        }  # fmt: skip
        assert res.warnings == () and "hunter2" not in str(res)
    assert [(r.method, r.target) for r in server.sent] == [("GET", "/base")] * 2
    assert server.headers()["authorization"] == f"Bearer {SECRET}"


def test_the_probe_is_a_job_of_the_profile_s_feature(s, crm):
    plan = plan_of(s, "httpapi.probe", profile=crm)
    assert plan.features == ("httpapi", "httpapi[http]")


@pytest.mark.parametrize("status", [401, 403])
def test_a_login_refused_is_no_working_profile(s, server, crm, status):
    server.on("/base", answer({"error": "hunter2"}, status))
    error = failed(s.dispatch("vault.test", name=crm), "ACCESS_DENIED")
    assert "toft vault edit crm --secret -" in error.hint and "hunter2" not in str(error)


@pytest.mark.parametrize("status", [404, 302, 405, 500])
def test_an_answer_that_is_no_success_reaches_the_api_and_proves_no_login(s, server, crm, status):
    server.on("/base", answer(b"", status, location="https://evil.test/login"))
    res = ok(s.dispatch("httpapi.probe", profile=crm))
    (warning,) = res.warnings
    assert warning.code == "LOGIN_NOT_TESTED" and str(status) in warning.message
    assert "toft httpapi fetch-one crm" in warning.hint
    assert res.report["status"] == status and server.hosts == {"https://api.test"}


def test_an_open_api_has_no_login_to_test(s, server):
    add_http(s, "open")
    server.on("/base", answer(b"", 404))
    assert ok(s.dispatch("httpapi.probe", profile="open")).warnings == ()
    server.on("/base", answer(b"", 401))
    error = failed(s.dispatch("httpapi.probe", profile="open"), "ACCESS_DENIED")
    assert "login=bearer" in error.hint


def test_an_api_that_is_not_there_fails_the_probe(s, server, crm):
    server.on("/base", broken(Failure.UNREACHABLE, "gaierror"))
    error = failed(s.dispatch("vault.test", name=crm), "HTTP_UNREACHABLE")
    assert "gaierror" in error.message and len(server.sent) == 1  # a person waits for it
