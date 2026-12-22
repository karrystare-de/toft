"""Copy to use: from a tenant, `lookups.copy personal:NAME` takes a copy of one of personal's
lookups (its value, tags and description), recorded `derived_from` it, so the tenant's runs
use their own. Copying it again refreshes the copy; a lookup of that name that is not a copy
of it is never overwritten."""

from __future__ import annotations

import json

from .conftest import CURRENCY, ok, put, refused


def got(s, name: str) -> dict:
    return ok(s.dispatch("lookups.get", name=name)).report


def test_a_copy_holds_personal_s_value_tags_and_description_and_where_it_came_from(s, personal):
    put(personal, "rates", CURRENCY, tags=("fx",), description="ISO codes")
    report = ok(s.dispatch("lookups.copy", name="personal:rates")).report
    assert (report["name"], report["derived_from"], report["changed"]) == (
        "rates",
        "personal:rates",
        True,
    )
    mine = got(s, "rates")
    assert (mine["value"], mine["tags"], mine["description"]) == (CURRENCY, ["fx"], "ISO codes")
    assert mine["derived_from"] == "personal:rates"
    put(personal, "rates", {"978": "EUR"})  # changing personal leaves the copy as it was
    assert got(s, "rates")["value"] == CURRENCY
    assert got(s, "personal:rates")["derived_from"] is None


def test_copying_again_refreshes_the_copy_and_a_new_name_takes_another(s, personal):
    put(personal, "rates", CURRENCY)
    ok(s.dispatch("lookups.copy", name="personal:rates"))
    again = ok(s.dispatch("lookups.copy", name="personal:rates")).report
    assert again["changed"] is False
    put(personal, "rates", {"978": "EUR"})
    assert ok(s.dispatch("lookups.copy", name="personal:rates")).report["changed"] is True
    assert got(s, "rates")["value"] == {"978": "EUR"}
    ok(s.dispatch("lookups.copy", name="personal:rates", to="fx.rates"))
    assert got(s, "fx.rates")["derived_from"] == "personal:rates"
    put(s, "rates", 1)  # a change of its own keeps where it came from
    assert got(s, "rates")["derived_from"] == "personal:rates"


def test_a_lookup_of_that_name_that_is_no_copy_of_it_is_never_overwritten(s, personal):
    put(personal, "rates", CURRENCY)
    put(s, "rates", {"own": True})
    out = refused(s.dispatch("lookups.copy", name="personal:rates"), "LOOKUP_EXISTS")
    assert "--to" in out.errors[0].hint
    assert got(s, "rates")["value"] == {"own": True}


def test_only_one_of_personal_s_lookups_is_copied_and_only_from_a_tenant(s, personal):
    put(personal, "rates", CURRENCY)
    put(s, "mine", 1)
    error = refused(s.dispatch("lookups.copy", name="mine"), "INVALID_PARAMS").errors[0]
    assert "personal:NAME" in error.message
    refused(s.dispatch("lookups.copy", name="personal:rats"), "LOOKUP_NOT_FOUND")
    refused(s.dispatch("lookups.copy", name="personal:rates", to="personal:x"), "INVALID_NAME")
    refused(personal.dispatch("lookups.copy", name="personal:rates"), "INVALID_PARAMS")


def test_copy_from_the_cli(s, personal, capsys):
    from toft.testing import run_cli

    put(personal, "rates", CURRENCY, tags=("fx",))
    code, out, err = run_cli(
        ["--tenant", "t", "--json", "lookups", "copy", "personal:rates", "--to", "fx"],
        capsys,
        None,
    )
    assert code == 0, err
    assert json.loads(out)["report"]["derived_from"] == "personal:rates"
    assert got(s, "fx")["tags"] == ["fx"]
