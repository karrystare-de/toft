"""A parcel's operations as the console's own form for any operation starts them (ticket 161). Their
screen is ticket 169's."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from toft.dispatch import sealing

from .conftest import Browser
from .test_backups_screen import begin
from .test_commands import until

PASSWORD = "pass-WORD-marker-7c1e"


@pytest.fixture(autouse=True)
def _fast_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sealing, "LOG2_N", min(sealing.LOG2_N_ACCEPTED))


def call(browser: Browser, operation: str, level: str = "acme", **params: Any) -> dict[str, Any]:
    at = f"/api/levels/{level}/started/{begin(browser, operation, params, level)['started']}"
    said = until(lambda: one if (one := browser.get(at).json())["ended"] else None)
    assert said["status"] == "success", said["errors"]
    return said


def test_one_of_another_tenant_warns_in_the_form(real: Browser, tmp_path: Path):
    (out := tmp_path / "sent").mkdir()  # beside toft's own folder
    doc = call(real, "docs.new", title="Kafka naming", text="x")["report"]["id"]
    export = {"things": [doc], "for_whom": "me", "password": PASSWORD, "to": str(out)}
    path = call(real, "parcel.export", **export)["report"]["file"]
    take = {"file": path, "password": PASSWORD}
    for more in ({"dry_run": True}, {}):
        (told,) = call(real, "parcel.take", "beta", **take, **more)["warnings"]
        assert told["code"] == "PARCEL_FROM_ANOTHER_TENANT"
        assert "the parcel was made in the tenant acme, and this is beta" in told["message"]
