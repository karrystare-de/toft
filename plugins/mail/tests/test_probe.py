"""`mail.probe`, which `toft vault test NAME` runs: each way of signing in, and what a sign-in
that fails says to do (criteria 1 and 2)."""

from __future__ import annotations

import pytest

from toft.testing import failed, http_answer, http_broken, ok

from .conftest import SECRET, add_owa
from .graph_server import GRAPH, TOKEN, TOKEN_PATH, refused
from .world import MAILBOX


def test_vault_test_signs_in_and_opens_the_inbox(s, server, ann):
    report = ok(s.dispatch("vault.test", name=ann)).report
    assert "graph.microsoft.com" in str(report) and MAILBOX in str(report)
    assert server.asked == ["mailFolders/inbox"], "nothing but the Inbox itself was asked for"
    assert server.form() == {
        "grant_type": "client_credentials",
        "client_id": "app-1",
        "client_secret": SECRET,
        "scope": f"{GRAPH}/.default",
    }
    assert server.headers(-1)["authorization"] == f"Bearer {TOKEN}"


def test_a_person_s_sign_in_is_used_again_with_nobody_there(s, server):
    add_owa(s, "me", login="oauth_device")
    ok(s.dispatch("mail.probe", profile="me"))
    form = server.form()
    assert form["grant_type"] == "refresh_token" and form["refresh_token"] == SECRET
    assert "client_secret" not in form


def test_a_profile_nobody_signed_in_for_is_refused_before_a_job_starts(s, server):
    add_owa(s, "me", login="oauth_device", secret=None)
    for call in ({"operation": "vault.test", "name": "me"},
                 {"operation": "mail.list", "profile": "me"}):  # fmt: skip
        error = failed(s.dispatch(call.pop("operation"), **call), "SIGN_IN_REQUIRED")
        assert "a call never asks" in error.message
        assert "toft vault edit me --secret -" in error.hint and "README" in error.hint
    assert server.sent == []


def test_an_app_without_its_secret_is_refused_before_a_job_starts(s, server):
    add_owa(s, "app", secret=None)
    error = failed(s.dispatch("mail.probe", profile="app"), "NO_SECRET")
    assert "client secret" in error.message and server.sent == []


@pytest.mark.parametrize(
    ("login", "reply", "code", "fix"),
    [
        ("oauth_client", refused("invalid_client", 401), "AUTH_FAILED", "wrong or has run out"),
        ("oauth_client", refused("unauthorized_client"), "AUTH_FAILED", "`client_id`"),
        ("oauth_client", refused("invalid_request"), "AUTH_FAILED", "`tenant_id`"),
        ("oauth_client", refused("our_own_error"), "AUTH_FAILED", "toft vault edit x --secret -"),
        ("oauth_client", http_answer(b"<html>", 404), "AUTH_FAILED", "toft vault show x"),
        ("oauth_client", http_answer({"token": 1}), "AUTH_FAILED", "toft vault show x"),
        ("oauth_device", refused("invalid_grant"), "SIGN_IN_EXPIRED", "Sign in again"),
        ("oauth_device", refused("interaction_required"), "SIGN_IN_EXPIRED", "Sign in again"),
        ("oauth_device", refused("invalid_client", 401), "AUTH_FAILED", "client secret"),
        ("oauth_client", http_answer(b"", 503), "HTTP_ERROR", "in a few minutes"),
        ("oauth_client", http_broken(), "HTTP_UNREACHABLE", "login_url"),
    ],
)
def test_a_sign_in_that_fails_says_what_to_do(s, server, login, reply, code, fix):
    add_owa(s, "x", login=login, connector={"retries": 0})
    server.on(TOKEN_PATH, reply)
    error = failed(s.dispatch("vault.test", name="x"), code)
    assert fix in error.hint
    assert "AADSTS" not in error.message + error.hint, "the server's own words"
    assert server.asked == [], "nothing was asked for without a token"


@pytest.mark.parametrize("status", [401, 403])
def test_what_the_organisation_must_allow_is_said_exactly(s, server, status):
    server.on(server.path("mailFolders", "inbox"), http_answer({"error": {}}, status))
    add_owa(s, "app")
    error = failed(s.dispatch("vault.test", name="app"), "ACCESS_DENIED")
    assert "RBAC for Applications" in error.hint and "`Application Mail.Read`" in error.hint
    assert "scope that holds this mailbox" in error.hint and "2 hours" in error.hint
    # Entra ID's own grant adds up with the scoped one, and would open every mailbox
    assert "no Mail.Read in Entra ID" in error.hint and "consent" not in error.hint
    add_owa(s, "me", login="oauth_device")
    error = failed(s.dispatch("vault.test", name="me"), "ACCESS_DENIED")
    assert "delegated permission Mail.Read" in error.hint and "Mail.Read.Shared" in error.hint


def test_a_mailbox_that_is_not_there_is_told_apart_from_a_folder(s, server):
    add_owa(s, "bob", mailbox="bob@example.com")
    error = failed(s.dispatch("vault.test", name="bob"), "MAILBOX_NOT_FOUND")
    assert "toft vault show bob" in error.hint and "ews" in error.hint
    failed(s.dispatch("mail.list", profile="bob", folder="Kunden"), "MAILBOX_NOT_FOUND")
