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
