"""The source checkout main runs from, and how a runtime's features are named: a plugin's name
with its extras in brackets (`db[oracle]`), which storage builds runtimes from and the
runtimes module reads."""

from __future__ import annotations

import pytest

from toft.core.checkout import checkout, feature_text, split_feature
from toft.core.errors import HandlerError


def test_checkout_is_the_repository_main_runs_from(tmp_path):
    root = checkout()
    assert root is not None and (root / "src" / "toft" / "core" / "checkout.py").is_file()
    fake = tmp_path / "site-packages" / "toft" / "core" / "checkout.py"
    fake.parent.mkdir(parents=True)
    assert checkout(fake) is None


@pytest.mark.parametrize(
    ("text", "plugin", "extras"),
    [
        ("echo", "echo", frozenset()),
        ("db[oracle]", "db", frozenset({"oracle"})),
        ("db[oracle,mssql]", "db", frozenset({"oracle", "mssql"})),
        (" DB[Oracle] ", "db", frozenset({"oracle"})),
        ("echo[run]", "echo", frozenset()),  # run is always installed when a plugin has it
        ("toolkit[fixed-width]", "toolkit", frozenset({"fixed-width"})),
    ],
)
def test_split_feature(text, plugin, extras):
    assert split_feature(text) == (plugin, extras)


@pytest.mark.parametrize("text", ["", "db[", "db[]", "../x", "db[oracle]x", "-e", "a b"])
def test_split_feature_refuses_what_is_no_feature(text):
    with pytest.raises(HandlerError) as caught:
        split_feature(text)
    assert caught.value.code == "INVALID_PARAMS"
    assert "db[oracle]" in caught.value.hint


def test_feature_text_sorts_the_extras():
    assert feature_text("db", {"oracle", "mssql"}) == "db[mssql,oracle]"
    assert feature_text("echo", ()) == "echo"
