"""What an artifact keeps is persisted, so no secret may reach it, and nothing of one
tenant's artifacts reaches another tenant."""

from __future__ import annotations

import pytest

from toft.cli import main
from toft.session import Session

from .conftest import MARKER, as_, catalog_bytes, err, ok, reg

SECRETS = (
    f"password={MARKER}",
    f"postgres://app:{MARKER}@db.internal/prod",
    f"host=db.internal user=scott password={MARKER}",
    f"Authorization: Bearer {MARKER}",
)


@pytest.mark.parametrize("secret", SECRETS)
def test_secret_looking_text_is_refused_wherever_an_artifact_keeps_text(s, home, secret):
    a = reg(s, "a")
    tries = [
        as_(s, "maker", "artifacts.register", type="report", name=secret),
        as_(s, "maker", "artifacts.register", type="report", name="b", description=secret),
        as_(s, "maker", "artifacts.register", type="report", name="c", tags=[secret]),
        as_(s, "maker", "artifacts.rename", id=a, name=secret),
        s.dispatch("artifacts.describe", id=a, text=f"see {secret}"),
        s.dispatch("artifacts.tag", id=a, tags=[secret]),
        s.dispatch("artifacts.views", action="save", name=secret),
        s.dispatch("artifacts.views", action="save", name="v", filter={"text": secret}),
    ]
    for result in tries:
        e = err(result, "SECRET_IN_TEXT")
        assert MARKER not in e.message and MARKER not in (e.hint or "")
        assert "vault" in e.hint
    assert MARKER.encode() not in catalog_bytes(home)
    assert MARKER.encode() not in catalog_bytes(home, name="runs")  # the refused calls' params
    assert ok(s.dispatch("artifacts.get", id=a))["name"] == "a"


def test_a_tenant_s_artifacts_never_reach_another_tenant(home, capsys):
    with Session("acme") as s:
        a = reg(s, "acme plan", tags=["acme"])
        ok(s.dispatch("artifacts.views", action="pin", id=a))
    with Session("beta") as s:
        assert ok(s.dispatch("artifacts.find", status="all"))["artifacts"] == []
        err(s.dispatch("artifacts.get", id=a), "ARTIFACT_NOT_FOUND")
        err(s.dispatch("artifacts.get", id="acme plan"), "ARTIFACT_NOT_FOUND")
        b = reg(s, "beta plan")
        err(s.dispatch("artifacts.link", source=b, type="related_to", target=a),
            "ARTIFACT_NOT_FOUND")  # fmt: skip
        assert ok(s.dispatch("artifacts.views"))["pins"] == []
        assert ok(s.dispatch("artifacts.recent"))["artifacts"][0]["id"] == b
    assert main(["_complete", "--tenant", "beta", "artifacts", "get", ""]) == 0
    assert "acme plan" not in capsys.readouterr().out
    assert b"acme plan" not in catalog_bytes(home, "beta")


def test_an_archived_tenant_changes_no_artifact(home):
    with Session("acme") as s:
        a = reg(s, "a")
    assert main(["tenant", "archive", "acme"]) == 0
    with Session("acme") as s:
        assert ok(s.dispatch("artifacts.get", id=a))["name"] == "a"  # reads still work
        assert ok(s.dispatch("artifacts.views"))["pins"] == []
        err(s.dispatch("artifacts.tag", id=a, tags=["x"]), "TENANT_ARCHIVED")
        e = err(s.dispatch("artifacts.views", action="pin", id=a), "TENANT_ARCHIVED")
        assert "toft tenant unarchive acme" in e.hint


# -- from ticket 13's review -------------------------------------------------------------------

# Each token is put together from parts, so no secret scanner takes this file for a leak.
ENCODED_AND_BARE = (
    f"password%3D{MARKER}",  # URL-encoded
    f"postgresql%3A%2F%2Fuser%3A{MARKER}%40host",  # an encoded connection string
    f"see+password%3D{MARKER}+here",
    "gh" + "p_" + "a1B2" * 9,
    "github" + "_pat_" + "11ABCDEFG0" + "q1W2e3R4t5" * 7,
    "xo" + "xb-" + "1234567890-" + "AbCdEfGhIjKl",
    "AK" + "IA" + "IOSFODNN7" + "EXAMPLE",
    "eyJ" + "hbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxIn0." + "c2lnbmF0dXJlLXNpZ25hdHVyZQ",
    "s" + "k-" + "Ab1" * 12,
    f'{{"password": "{MARKER}"}}',
    f"pwd: {MARKER}",
    f"PASSWORD = {MARKER}",
)


@pytest.mark.parametrize("secret", ENCODED_AND_BARE)
def test_an_encoded_secret_or_a_bare_token_is_refused_too(s, home, secret):
    e = err(as_(s, "maker", "artifacts.register", type="report", name="n", description=secret),
            "SECRET_IN_TEXT")  # fmt: skip
    assert secret not in e.message and secret not in e.hint
    a = reg(s, "t")
    err(s.dispatch("artifacts.tag", id=a, tags=[secret]), "SECRET_IN_TEXT")


@pytest.mark.parametrize(
    "text",
    [
        "token=bucket rate limiter",
        "password: see vault",
        "Password reset flow design",
        "key=value parser",
        "the password policy document",
        "user:pass@host format docs",
        "postgresql://host/db",
        "https://example.com/path?page=2",
        "author=smith",
        "key: orders_id",
        "sha256 a3f5c9e8b7d6a1f2e3c4b5a6978877665544332211aabbccddeeff0011223344",
        "pass=yes in the rollout",
    ],
)
def test_text_that_only_talks_about_secrets_is_kept(s, text):
    """A description is refused only for what looks like a real secret: a value after a
    secret's name must have a secret's length and mix of characters."""
    aid = reg(s, "doc", description=text)
    assert ok(s.dispatch("artifacts.get", id=aid))["description"] == text


def test_run_history_keeps_an_artifacts_text_as_its_length_only(s, home):
    words = "plum-orchard-ledger"  # no secret: what the owner wrote, which history leaves out
    a = reg(s, "a", description=f"about {words}", tags=[f"{words}-tag"])
    ok(s.dispatch("artifacts.describe", id=a, text=f"now {words}"))
    ok(s.dispatch("artifacts.tag", id=a, tags=[f"{words}-two"]))
    ok(s.dispatch("artifacts.untag", id=a, tags=[f"{words}-two"]))
    ok(s.dispatch("artifacts.views", action="save", name="v", filter={"text": words}))
    assert words.encode() in catalog_bytes(home)  # the artifact keeps it
    assert words.encode() not in catalog_bytes(home, name="runs")  # its history does not
    (described,) = [
        r for r in ok(s.dispatch("runs.list", limit=50))["runs"]
        if r["operation"] == "artifacts.describe"
    ]  # fmt: skip
    shown = ok(s.dispatch("runs.show", run_id=described["run_id"]))
    assert shown["params"]["text"] == f"<{len('now ' + words)} not recorded>"
