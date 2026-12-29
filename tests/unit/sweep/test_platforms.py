"""The platforms that toft comes with, each by its own form: which of the settings that it needs a
new profile lacks, what may stand for one of them, and which are numbers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from toft.core.config import ProfileForm
from toft.modules import MODULES
from toft.testing import inline_session, ok

FORMS: dict[str, ProfileForm] = {
    platform: config.profile_form()
    for module in MODULES
    for platform, config in module.connector_configs.items()
}
# a platform, the settings given, and those it still needs: the page's own test reads the same
# table (`console/tests/vault.test.ts`)
LACKS = json.loads(
    (Path(__file__).parents[3] / "console" / "tests" / "lacks.json").read_text(encoding="utf-8")
)


@pytest.fixture
def s():
    with inline_session() as opened:
        yield opened


@pytest.mark.parametrize(("platform", "given", "lacks"), LACKS)
def test_what_a_profile_lacks_is_said_by_the_add_the_overview_and_a_terminal(
    s, platform, given, lacks
):
    asks = ok(s.dispatch("vault.asks", platform=platform, settings=given)).report["asks"]
    assert [one["name"] for one in asks["settings"] if one["required"]] == lacks
    assert len(asks["settings"]) == len(lacks) or not given  # what is optional only of a new one
    added = ok(s.dispatch("vault.add", name="new", platform=platform, settings=given)).report
    assert added.get("lacks", []) == lacks
    (line,) = ok(s.dispatch("vault.overview")).report["profiles"]
    assert line["lacks"] == lacks


def test_a_port_is_a_number_and_what_names_someone_is_text():
    named = {
        (platform, one.name): one.number
        for platform, form in FORMS.items()
        for one in (*form.settings, *form.more)
    }
    ports = {at: is_one for at, is_one in named.items() if at[1] == "port"}
    assert len(ports) >= 3 and all(ports.values())
    who = [is_one for (_, name), is_one in named.items() if name in ("user", "database", "path")]
    assert len(who) >= 6 and not any(who) and None not in who


@pytest.mark.parametrize("platform", sorted(FORMS))
def test_what_stands_for_a_setting_names_one_that_the_platform_needs(platform):
    form = FORMS[platform]
    needed = {one.name for one in form.settings if one.required}
    assert not any(one.stands_for for one in form.settings)
    assert all(set(one.stands_for) <= needed for one in form.more)
